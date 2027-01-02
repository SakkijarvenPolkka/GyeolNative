"""Check dense and sparse layouts through ordinary hosted byte views.

Unsigned input is deliberately reduced in the source when comparing with C.
The boundary suite also tests the checked store directly, without masking.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from os_layout import Layout
from os_layout_probe import compare, widths
from struct_layout import decl
from variants import cc, host, invoke, root, suffix, dev_success

# Same names in two different orders. Sparse leaves an explicit gap, a
# displacement past 127, implicit alignment padding and final tail bytes.
kinds = dict(tag='u8', flags='u16', length='u32', next='i64')
declarations = {
    'Header': decl,
    'Sparse': 'struct Sparse @layout {next:i64,tag:u8 @offset(129),length:u32,flags:u16}\n',
}

# tag, flags, length, next, independent runtime store operand. The low
# word at Header+8 is a plausible wrong answer for the length at +4.
vectors = [
    (1, 2, 42, 99, -1),
    (0x80, 0x8000, 0x80000000, -(1 << 63), 0x123456789abcdef),
    (0xff, 0xffff, 0xffffffff, -1, 0),
    (0x7f, 0x7fff, 0x7fffffff, (1 << 63)-1, -(1 << 63)),
    (0xe3, 0xfedc, 0x89abcdef, -0x123456789abcdef, (1 << 63)-1),
    (0, 0, 0, 0, -0x123456789abcdef),
]


def layout(order, **explicit):
    """Compute each half-open byte interval independently of inspect and C."""
    fields = {}
    end, align = 0, 1
    for key in order:
        width = widths[kinds[key]]
        offset = explicit.get(key, end + (-end % width))
        assert offset >= end and offset % width == 0
        fields[key] = (offset, width)
        end = offset + width
        align = max(align, width)
    return Layout(end + (-end % align), align, fields)


rows = dict(Header=layout(kinds), Sparse=layout(('next', 'tag', 'length', 'flags'), tag=129))


def put(row, data, key, value):
    width = row.fields[key][1]
    row.put(data, key, value % (1 << (8*width)), base=row.size)


def cases(row):
    for i, (*values, operand) in enumerate(vectors):
        # Vary the surrounding bytes. An over-wide store followed by a
        # repair of the adjacent member must not escape a single-store test.
        data = bytearray((0xa5 + 37*j + i) % 256 for j in range(3*row.size))
        loads = dict(zip(kinds, values))
        for key, value in loads.items():
            put(row, data, key, value)
        yield data, loads, operand


def check_store(row, key, before, operand, actual, counts):
    expected = before.copy()
    put(row, expected, key, operand)
    n = row.size
    assert len(actual) == len(expected), (key, len(actual), len(expected))
    for name, (off, width) in row.fields.items():
        span = slice(n+off, n+off+width)
        assert actual[span] == expected[span], (key, operand, name, actual[span], expected[span])
    counts['stores'] += 1
    occupied = {j for off, w in row.fields.values() for j in range(off, off+w)}
    for j in range(n):
        if j not in occupied:
            assert actual[n+j] == before[n+j], ('padding', key, operand, j, actual[n+j], before[n+j])
    counts['padding'] += 1
    assert actual[:n] == before[:n] and actual[2*n:] == before[2*n:], ('sentinels', key, operand)
    counts['sentinels'] += 1


def check_load(key, value, expected, counts):
    assert value == expected, (key, value, expected)
    if kinds[key] == 'i64':
        counts['signedI64Loads'] += 1
    else:
        counts['unsignedLoads'] += 1
        if value >= 1 << (8*widths[kinds[key]]-1):
            counts['highBitUnsigned'] += 1


def check_c(work, driver):
    source = Path(__file__).with_name('typed_layout_oracle.c')
    exe = work/('oracle'+suffix)
    subprocess.run([driver, '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', source, '-o', exe],
                   cwd=work, check=True, timeout=60)
    counts = Counter()
    for name, row in rows.items():
        inputs = list(cases(row))
        raw = ''.join(f'{x} {data.hex()}\n' for data, _, x in inputs).encode('ascii')
        for key, (offset, width) in row.fields.items():
            output = invoke([exe, name, key], work, raw=raw).stdout.decode('ascii').splitlines()
            assert len(output) == 1+len(inputs), (name, key, output)
            assert list(map(int, output[0].split())) == [row.size, row.align, offset, width], output[0]
            counts['fieldLayouts'] += 1
            for line, (data, loads, operand) in zip(output[1:], inputs):
                loaded, stored = line.split()
                check_load(key, int(loaded), loads[key], counts)
                check_store(row, key, data, operand, bytes.fromhex(stored), counts)
    return counts


def operand(width):
    return 'value' if width == 8 else f'(value & {(1 << (8*width))-1})'


def source(name, store):
    params = 'field:i64,value:i64' if store else ''
    body = [f'fn main({params})->unit {{', 'let data=stdin_bytes();',
            f'if array_len(data)!=3*sizeof({name}) {{ return; }}',
            f'let view=byte_slice(data,sizeof({name}),2*sizeof({name}));']
    for i, (key, kind) in enumerate(kinds.items()):
        if store:
            body.append(f'if field=={i} {{ store_field({name},{key},view,{operand(widths[kind])}); }}')
        else:
            body.append(f'print(layout({name},view).{key});')
    return '\n'.join(body+['write_bytes(data);', '}'])+'\n'


def compile_many(work, compiler, label, name, main, reject=False):
    entry, types = work/'entry.gy', work/'types.gy'
    entry.write_bytes(main.encode())
    types.write_bytes(declarations[name].encode())
    exe = work/(label+suffix)
    assert not exe.exists()
    errors = []
    for args in (['check-many', entry, types, '--json'], ['build-many', '-o', exe, entry, types]):
        result = json.loads(invoke([compiler, 'dev', *args], work, int(reject)).stdout)
        if reject:
            assert result['ok'] is False and result['code'] and not exe.exists(), (label, result)
            errors.append(result['code'])
        else:
            assert result == dev_success(), (label, result)
    if reject:
        assert errors[0] == errors[1], (label, errors)
        return errors[0]
    report = json.loads(invoke([compiler, 'inspect', entry, types, '--json'], work).stdout)
    record, = report['structs']
    assert record['name'] == name
    compare(record, *rows[name])
    return exe


def run_gyeol(work, compiler):
    counts = Counter()
    for name, row in rows.items():
        loader = compile_many(work, compiler, name+'-load', name, source(name, False))
        stores = source(name, True)
        writer = compile_many(work, compiler, name+'-store', name, stores)
        counts['inspectedModules'] += 2
        for data, loads, operand in cases(row):
            output = invoke([loader], work, raw=data).stdout
            assert output.endswith(data), (name, 'load changed input')
            values = output[:-len(data)].splitlines()
            assert len(values) == len(kinds), (name, values)
            for i, key in enumerate(kinds):
                check_load(key, int(values[i]), loads[key], counts)
                result = invoke([writer, str(i), str(operand)], work, raw=data).stdout
                check_store(row, key, data, operand, result, counts)
        short = bytes(3*row.size-1)
        for cmd in ([loader], [writer, '0', '1']):
            assert not invoke(cmd, work, raw=short).stdout, (name, 'short buffer')
            counts['shortInputs'] += 1
        readonly = stores.replace('let data=stdin_bytes();', 'let data:[]u8=stdin_bytes();')
        code = compile_many(work, compiler, name+'-readonly', name, readonly, reject=True)
        assert code == 'S305', (name, code)
        counts['readOnlyRejections'] += 1
    return counts


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cc', help='optional C11 compiler')
    parser.add_argument('--candidate', type=Path, default=cc)
    args = parser.parse_args()
    with TemporaryDirectory(dir=root/'build', prefix='view-fields-') as tmp:
        work = Path(tmp)
        facts = run_gyeol(work, args.candidate.resolve(strict=True))
        assert facts['stores'] == len(kinds)*len(vectors)*len(rows)
        result = dict(passed=facts['stores']+facts['shortInputs']+facts['readOnlyRejections'],
                      host=host, observed=facts)
        if args.cc:
            result['c11'] = check_c(work, args.cc)
        print(json.dumps(result))
