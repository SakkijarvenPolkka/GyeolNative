"""Read PE exception entries for temporary outgoing areas and scalar spill frames."""
import argparse
import json
from pathlib import Path
from struct import pack, unpack_from
from tempfile import TemporaryDirectory

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, epilogue, invoke, prologue


def kernel(n, terms, reuse):
    domain = ' '.join(f'range{i}:{i} {i}' for i in range(n))
    params = ','.join(f'a{i}:i64' for i in range(n))
    leaves = [(f'(a{i%n}*{i+2})', f'mul(x{i%n},{i+2})') for i in range(terms)]

    def tree(nodes):
        while len(nodes) > 1:
            nodes = [(f'({a}-{b})', f'sub({c},{d})')
                     for (a, c), (b, d) in zip(nodes[::2], nodes[1::2])]
        return nodes[0]

    body, result = tree(leaves)
    if reuse:
        right, other = tree(leaves[::-1])
        body = f'{body}+{right}'
        result = f'add({result},{other})'
    return (f'@spec {{{domain} proof:auto result:{result}}}\n'
            f'fn window{n}({params})->i64 {{return {body};}}\n')


def inspect(data, exports):
    def u32(at):
        return unpack_from('<I', data, at)[0]

    pe = u32(60)
    header = pe + 24
    first = header + unpack_from('<H', data, pe+20)[0]
    sections = [unpack_from('<8sIIII', data, first+40*i)
                for i in range(unpack_from('<H', data, pe+6)[0])]

    def raw(rva):
        for _, size, start, span, pos in sections:
            if start <= rva < start + min(size, span):
                return pos + rva - start
        raise AssertionError(('unmapped RVA', rva))

    directory, size = unpack_from('<II', data, header+136)
    assert size and size % 12 == 0
    table = raw(directory)
    previous = 0
    records = []
    for i in range(table, table+size, 12):
        left, right, info = unpack_from('<III', data, i)
        assert previous <= left < right and info % 4 == 0
        records.append((raw(left), raw(right-1)+1, raw(info)))
        previous = right

    # The measured prologue PCs and completed saves determine unwinding
    # at a mid-body exception, including the return PC of each leaf call.
    def recipe(pos, span, expected, pushes):
        version, length, codes, frame = data[pos:pos+4]
        assert version == 1 and frame == 0 and length == span
        cursor = pos+4
        at, op = data[cursor:cursor+2]
        assert at == span
        cursor += 2
        if op == 1:
            stack = unpack_from('<H', data, cursor)[0]*8
            cursor += 2
        elif op == 17:
            stack = u32(cursor)
            cursor += 4
        else:
            assert op & 15 == 2
            stack = (1+(op >> 4))*8
        assert stack == expected
        for reg in pushes:
            assert data[cursor:cursor+2] == bytes([0, reg << 4])
            cursor += 2
        assert cursor == pos+4+2*codes

    mutations = []
    for row in exports:
        machine = bytes.fromhex(row['hex'])
        frame = row['proof']['stackBytes']
        assert frame > 0
        leaf = data.index(machine)
        matches = [i for i, (a, b, _) in enumerate(records) if a == leaf and b == leaf+len(machine)]
        assert len(matches) == 1
        index = matches[0]
        info = records[index][2]
        size = pack('<I', frame)
        allocation = machine.index(b'\x48\x81\xec'+size)
        assert machine.endswith(b'\x48\x81\xc4'+size+b'\xc3')
        recipe(info, allocation+7, frame, ())
        mutations.extend([info+1, info+5, table+12*index+4])
        arity = len(row['inputRanges'])
        if arity <= 6:
            continue
        prefix, active, restored = records[index-3:index]
        assert prefix[1] == active[0] < active[1] == restored[0]
        assert restored[1] == leaf and data[restored[0]:leaf] == epilogue
        assert data[prefix[0]:prefix[0]+len(prologue)] == prologue
        # Recover the temporary extent independently from both instructions.
        def adjustment(end, op):
            if data[end-4:end-1] == bytes([72, 131, op]):
                return data[end-1]
            assert data[end-7:end-4] == bytes([72, 129, op])
            return u32(end-4)
        extra = adjustment(active[0], 236)
        assert extra > 0 and extra == adjustment(active[1], 196)
        base = unpack_from('<I', prologue, prologue.index(b'\x48\x81\xec')+3)[0]
        saves = (5, 14, 13, 12, 7, 6, 3)
        recipe(active[2], 0, base+extra, saves)
        recipe(restored[2], 0, base, saves)
        mutations.extend([active[2]+6, restored[2]+9, table+12*(index-2)])
    return mutations


def run(compiler, work):
    src = work/'frames.gy'
    src.write_text(kernel(6, 256, False) + kernel(133, 128, True) +
                   kernel(661, 512, True) + 'fn main()->unit {}\n', encoding='ascii')
    def build(command, name, *options):
        dest = work/name
        invoke([compiler, 'dev', command, src, '--target', 'windows-x64', '-o', dest, *options], work)
        return dest.read_bytes()

    exports = json.loads(build('proof', 'proof.json'))['exports']
    data = build('build', 'serial.exe')
    assert data == build('build', 'parallel.exe', '--jobs', '2')
    stacks = [e['proof']['stackBytes'] for e in exports]
    assert min(stacks) <= 128 and max(stacks) >= 4096
    mutations = inspect(data, exports)
    for index in mutations:
        corrupted = bytearray(data)
        corrupted[index] ^= 1
        try:
            inspect(corrupted, exports)
        except AssertionError:
            continue
        raise AssertionError(('accepted altered exception metadata', index))
    return dict(passed=len(mutations)+len(stacks)+1, spillBytes=stacks, rejected=len(mutations))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', default=cc, type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as folder:
        print(json.dumps(run(args.compiler.resolve(), Path(folder))))
