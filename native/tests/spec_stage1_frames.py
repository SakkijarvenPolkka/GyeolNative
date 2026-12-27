"""Check @spec callers on each side of the P38 whole-function limits.

Use a separate P37 reference to derive instruction sizes. The emitted PE
exception directory and the matching ELF code are the independent witnesses.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from struct import unpack_from
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, prologue, epilogue
from spec_stage1_compat import cli, targets


def runtime_functions(data):
    """Translate every IMAGE_RUNTIME_FUNCTION_ENTRY into a raw file interval."""
    pe, = unpack_from('<I', data, 60)
    header = pe + 24
    assert data[pe:pe+4] == b'PE\0\0' and data[header:header+2] == b'\x0b\x02'
    rva, size = unpack_from('<II', data, header + 112 + 3*8)
    table = header + unpack_from('<H', data, pe + 20)[0]
    count, = unpack_from('<H', data, pe + 6)

    def offset(address):
        for i in range(count):
            first, length, base = unpack_from('<III', data, table + 40*i + 12)
            if first <= address < first + length:
                return address - first + base
        raise AssertionError(address)

    start = offset(rva)
    assert rva and size and size % 12 == 0 and start + size <= len(data)
    for row in range(start, start + size, 12):
        left, right, unwind = unpack_from('<III', data, row)
        assert unwind and left < right and offset(right-1) - offset(left) + 1 == right-left
        yield offset(left), offset(right-1) + 1


def source(steps, adds, triples):
    # The loaded argument -1 is a fixed point of 3*v+2. Avoid even
    # intermediate signed overflow in both the function and its oracle.
    prefix = ('@spec {range0:0 63 result:add(x0,1)}\n'
              'fn checked(x:i64)->i64{return x+1;}\n'
              'fn work(x:i64)->i64{var v:i64=x;\n')
    body = 'v=v*3+2;\n'*steps + 'v=v+1;\n'*adds + 'v=v*3;\n'*triples
    suffix = 'return v;}\nfn main(n:i64)->i64{return checked(41)+work(n);}\n'
    return (prefix + body + suffix).encode('ascii'), 42 + (adds - 1)*3**triples


def program(compiler, work, path, target, answer):
    work.mkdir()
    dest = work / ('frame.exe' if target == 'windows-x64' else 'frame.elf')
    cli(compiler, ['build', path, '-o', dest, '--target', target], work)
    data = dest.read_bytes()
    report = cli(compiler, ['inspect', path, '--symbols', '--json', '--target', target], work)
    (work / 'inspect.json').write_bytes(report)
    symbols = {s['name']: s['machine'] for s in json.loads(report)['functions']}
    assert symbols['checked']['proof']['arithmetic'] == 'exhaustive'
    assert symbols['checked']['proof']['casesPerPath'] == 64
    span = symbols['work']['body']
    low, high = span['start'] - len(prologue), span['end'] + len(epilogue)
    if target == 'windows-x64':
        entry, = [pair for pair in runtime_functions(data) if pair[0] <= span['start'] < pair[1]]
        assert entry == (low, high), (entry, span)
    frame = data[low:high]
    assert frame.startswith(prologue) and frame.endswith(epilogue)
    if target == host:
        stdout = invoke([dest, '-1'], work).stdout
        assert stdout.strip() == str(answer).encode('ascii'), (answer, stdout)
        (work / 'run.txt').write_bytes(stdout)
    return data, frame

def measure(reference, out):
    # Calibrate on long bodies. Very short bodies can use a different
    # lowering path. Never infer the final frame length from this fit.
    def size(n, a, b):
        name = f'probe{n}-{a}-{b}'
        text, value = source(n, a, b)
        path = out / (name + '.gy')
        path.write_bytes(text)
        _, frame = program(reference, out / name, path, 'windows-x64', value)
        return len(frame)

    n = 1900
    baseline = size(n, 0, 0)
    step = size(n + 1, 0, 0) - baseline
    add = size(n, 1, 0) - baseline
    triple = size(n, 0, 1) - baseline
    assert min(step, add, triple) > 0
    return baseline - n*step, step, add, triple


def fixture(goal, lengths):
    fixed, step, add, triple = lengths
    n, extra = divmod(goal - fixed, step)
    while n > 0:
        for b in range(extra // triple, -1, -1):
            a, rem = divmod(extra - b * triple, add)
            if not rem:
                return source(n, a, b)
        n -= 1
        extra += step
    raise AssertionError((goal, lengths))


def verify(reference, compiler, out):
    out.mkdir()
    hashes = [sha256(p.read_bytes()).hexdigest() for p in (reference, compiler)]
    lengths = measure(reference, out)
    rows = []
    step = 64*1024
    for limit in (step, 2*step):
        for delta in (-1, 0, 1):
            goal = limit + delta
            text, answer = fixture(goal, lengths)
            folder = out / str(goal)
            folder.mkdir()
            path = folder / 'case.gy'
            path.write_bytes(text)
            first = None
            for target in targets:
                dest = folder / target
                row = dict(target=target, requested=goal, source=sha256(text).hexdigest())
                if goal > 2*step:
                    dest.mkdir()
                    exe = dest / ('frame.exe' if target == 'windows-x64' else 'frame.elf')
                    for name, args in [('build', ['-o', exe]), ('check', ['--json'])]:
                        raw = cli(compiler, [name, path, *args, '--target', target], dest, 1)
                        info = json.loads(raw)
                        assert info['code'] == 'S405' and not exe.exists(), info
                        assert '128 KiB' in info['message'] or '131072' in info['message'], info
                        (dest / (name + '-error.json')).write_bytes(raw)
                    row.update(rejected='S405', outputAbsent=True)
                else:
                    data, frame = program(compiler, dest, path, target, answer)
                    assert len(frame) == goal, (goal, len(frame))
                    if first is None:
                        first = frame
                    assert frame == first, (goal, target)
                    row.update(actual=len(frame), image=sha256(data).hexdigest(),
                               machine=sha256(frame).hexdigest(), body=len(frame)-len(prologue)-len(epilogue))
                    if target == host:
                        row['run'] = answer
                    if goal <= step:
                        previous, _ = program(reference, folder / ('p37-' + target), path, target, answer)
                        assert data == previous, (goal, target)
                        row['p37Image'] = sha256(previous).hexdigest()
                rows.append(row)
    assert hashes == [sha256(p.read_bytes()).hexdigest() for p in (reference, compiler)]
    report = dict(host=host, reference=hashes[0], compiler=hashes[1], lengths=lengths, results=rows)
    (out / 'report.json').write_bytes((json.dumps(report, indent=2) + '\n').encode())
    print(json.dumps(dict(passed=len(rows), lengths=lengths, host=host, report=str(out / 'report.json'))))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', required=True, type=Path)
    parser.add_argument('--compiler', default=cc, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    verify(args.reference.resolve(strict=True), args.compiler.resolve(strict=True), args.out.resolve())
