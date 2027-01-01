"""Cross-check every field, window and diagnostic using bounded byte slices.

The fixtures compare explicit low-bit conversions with C11. For each operand
that would lose information we independently require R007 without a mask.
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
from os_layout_probe import check, compare
from typed_layout import check_store, operand
from variants import ModuleBuilder, cc, host, invoke, root, suffix

# Independent facts about the wire format. Do not derive positions from
# generated code, inspect output or C. Every width occurs multiple times.
row = Layout(160, 8, dict(
    tag=(0,1), kind=(1,1), flags=(2,2), mask=(4,2),
    length=(8,4), count=(12,4), next=(16,8), prev=(24,8),
    left=(127,1), right=(128,1), lo=(130,2), hi=(132,2),
    span=(136,4), total=(140,4), tail=(144,8), end=(152,1)))
decl = """// 결
struct Boundary @layout {
    tag:u8,kind:u8,flags:u16,mask:u16,length:u32,count:u32,next:i64,prev:i64,
    left:u8 @offset(127),right:u8,lo:u16,hi:u16,span:u32,total:u32,tail:i64,end:u8
}
"""
minimum, maximum = -(1 << 63), (1 << 63)-1
size = row.size
# A purely linear byte ramp repeats every 256 bytes. It would let a
# misread at base-128 stand in for the field at base+128.
initial = bytearray((0x95 + 37*j + j//256) % 256 for j in range(3*size))


def operands(width):
    if width == 8:
        return (minimum, minimum+1, -(1 << 32)-1, -1, 0, 1, (1 << 32)+1, maximum-1, maximum)
    m = 1 << (8*width)
    return (minimum, -m-1, -m, -m+1, -1, 0, 1, m//2-1, m//2, m//2+1, m-1, m, m+1, maximum)


xs = sorted({x for _, width in row.fields.values() for x in operands(width)})


def stored(x, width):
    return x if width == 8 else x % (1 << (8*width))


def check_c(work, driver):
    src = Path(__file__).with_suffix('.c')
    exe = work/('boundary-c'+suffix)
    subprocess.run([driver, '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2', src, '-o', exe],
                   cwd=work, check=True, timeout=60)
    lines = invoke([exe], work, raw=''.join(f'{x}\n' for x in xs).encode()).stdout.splitlines()
    assert len(lines) == 1+len(row.fields)*(1+len(xs))
    results = iter(lines)
    assert list(map(int, next(results).split())) == [row.size, row.align]
    for name, (off, width) in row.fields.items():
        assert next(results).decode() == f'{name} {off} {width}', (name, off, width)
    for x in xs:
        for name, (_, width) in row.fields.items():
            value, image = next(results).split()
            want = stored(x, width)
            assert int(value) == want, (name, x, value, want)
            assert bytes.fromhex(image.decode()) == want.to_bytes(width, 'little', signed=width==8), (name, x)
    return dict(fieldLayouts=len(row.fields), conversions=len(xs)*len(row.fields))


def program(wrong=False, checked=False):
    code = [decl, """fn main(start:i64,available:i64,field:i64,value:i64)->unit {
    let data=stdin_bytes();
    let view=byte_slice(data,start,start+available);
    let alias=byte_slice(data,start,start+available);"""]
    for i, (name, (_, width)) in enumerate(row.fields.items()):
        code.append(f'if field=={i} {{')
        member = 'right' if wrong and name == 'left' else name
        before = f'layout(Boundary,view).{member}'
        if wrong and name == 'right':
            before = 'data[start-128]'
        value = 'value' if checked else operand(width)
        code += [f'let old={before};', 'print(old);',
                 f'store_field(Boundary,{name},view,{value});']
        if wrong and name == 'length':
            code.append('store_field(Boundary,count,view,0);')
        if wrong and name == 'end':
            code.append('view[153]=0;')
        immediate = 'value' if wrong and name == 'count' else f'layout(Boundary,view).{name}'
        alias = 'old' if wrong and name == 'tail' else f'layout(Boundary,alias).{name}'
        code += [f'print({immediate});', f'print({alias});', '}']
    return '\n'.join(code+['write_bytes(data);', '}'])


def run_case(work, exe, name, value, counts):
    selector = list(row.fields).index(name)
    off, width = row.fields[name]
    old = int.from_bytes(initial[size+off:size+off+width], 'little', signed=width==8)
    want = stored(value, width)
    assert old != want, ('unchanged witness', name, value)
    cmd = [exe, str(size), str(size), str(selector), str(value)]
    output = invoke(cmd, work, raw=initial).stdout
    actual = output[-len(initial):]
    before, immediate, alias = map(int, output[:-len(initial)].splitlines())
    assert before == old, ('before', name, before, old)
    assert immediate == want, ('immediate', name, value, immediate, want)
    assert alias == want, ('alias', name, value, alias, want)
    check_store(row, name, initial, value, actual, counts)
    counts['signedI64' if width == 8 else 'unsigned'] += 1
    counts['truncated'] += int(value != want)
    counts['highBitUnsigned'] += int(width < 8 and want >= 1 << (8*width-1))


def windows(work, exe, counts):
    # start, available bytes, physical length. No explicit guards in the source.
    valid = [(0, size, size), (8, size, size+8), (2*size, size, 3*size),
             (size, size+1, 3*size), (size, 2*size, 3*size)]
    for start, available, length in valid:
        data = initial[:length]
        cmd = [exe, str(start), str(available), '15', '385']
        output = invoke(cmd, work, raw=data).stdout
        # The last member sits before seven bytes of final padding.
        pos = start+152
        numbers = list(map(int, output[:-length].splitlines()))
        assert numbers == [data[pos], 129, 129], (cmd, numbers)
        data[pos] = 129
        assert output[-length:] == data, (cmd, 'byte mismatch')
        counts['validWindows'] += 1

    invalid = [(0, size, 0), (0, size, size-1), (0, size-1, size),
               (size, size, 2*size-1), (3*size, size, 3*size)]
    invalid += [(start, size, 3*size) for start in (minimum, -1, 3*size+1, maximum)]
    invalid += [(size, n, 3*size) for n in (minimum, -1, 0, size-1, 2*size+1, maximum)]
    invalid += [(size+i, size, 3*size) for i in range(1, row.align)]
    for start, available, length in invalid:
        cmd = [exe, str(start), str(available), '15', '385']
        fail = invoke(cmd, work, 2, raw=initial[:length])
        assert not fail.stdout and fail.stderr.startswith(b'R007 '), (cmd, length, fail)
        counts['rejectedWindows'] += 1


def rejections(work, compiler, source, counts):
    assignment = 'layout(Boundary,view).end=value;'
    readonly = source.replace('store_field(Boundary,end,view,(value & 255));', assignment)
    missing = source.replace('layout(Boundary,view).length;', 'layout(Boundary,view).lenght;', 1)
    examples = [
        (readonly, 'S304', assignment),
        (missing, 'S329', 'lenght'),
        (source.replace('end:u8', 'end:u8,extra:u8,extra:u8'), 'S328', 'extra'),
        (source.replace('@offset(127)', '@offset(31)'), 'S330', '31'),
    ]
    unit = work/'bad.gy'
    for text, code, token in examples:
        raw = text.encode()
        unit.write_bytes(raw)
        dest = work/(code+suffix)
        left = raw.rindex(token.encode())
        right = left+len(token.encode())
        errors = []
        for args in (['check', unit, '--json'], ['build', unit, '-o', dest]):
            err = json.loads(invoke([compiler, *args], work, 1).stdout)
            assert err['ok'] is False and err['code'] and not dest.exists(), err
            assert err['code'] == code, err
            a, b = err['span']['start'], err['span']['end']
            assert left <= a < b <= right, (err, raw[a:b], token)
            if token != assignment:
                assert (a, b) == (left, right), err
            errors.append((err['code'], a, b))
        assert errors[0] == errors[1] and unit.read_bytes() == raw, errors
        counts['diagnosticPairs'] += 1


def counterexamples(work, build):
    bad = program(wrong=True)
    build(bad, 'check')
    exe = build(bad)
    caught = []
    faults = [
        ('left', 128, ('before', 'left', initial[size+128], initial[size+127])),
        ('right', 128, ('before', 'right', initial[size-128], initial[size+128])),
        ('count', (1 << 32)+1, ('immediate', 'count')),
        ('tail', -1, ('alias', 'tail')),
        ('length', 0x1234, ('length', 0x1234, 'count')),
        ('end', 255, ('padding', 'end', 255, 153)),
    ]
    for name, value, failure in faults:
        try:
            run_case(work, exe, name, value, Counter())
        except AssertionError as error:
            assert error.args[0][:len(failure)] == failure, error
            caught.append(name)
        else:
            raise AssertionError(('missed counterexample', name))
    return caught


def run(work, compiler):
    build = ModuleBuilder(work, check)
    source = program()
    build(source, 'check', compiler=compiler)
    exe = build(source, compiler=compiler)
    report = json.loads(invoke([compiler, 'inspect', work/'unit.gy', '--json'], work).stdout)
    record, = report['structs']
    assert record['name'] == 'Boundary'
    compare(record, *row)
    counts = Counter()
    strict = build(program(checked=True), compiler=compiler)
    for i, (name, (off, width)) in enumerate(row.fields.items()):
        for x in xs:
            run_case(work, exe, name, x, counts)
            if x != stored(x, width):
                cmd = [strict, str(size), str(size), str(i), str(x)]
                fail = invoke(cmd, work, 2, raw=initial)
                before = int.from_bytes(initial[size+off:size+off+width], 'little')
                assert [before] == list(map(int, fail.stdout.splitlines())), (name, x)
                assert fail.stderr.startswith(b'R007 '), (name, x, fail)
                counts['overflowTraps'] += 1
    windows(work, exe, counts)
    rejections(work, compiler, source, counts)
    assert counts['stores'] == 544 and counts['diagnosticPairs'] == 4
    assert counts['validWindows']+counts['rejectedWindows'] == 27
    assert counts['overflowTraps'] == counts['truncated'] > 0
    faults = counterexamples(work, lambda text, *args: build(text, *args, compiler=compiler))
    assert len(faults) == 6
    return dict(host=host, observed=counts, counterexamples=faults,
                passed=counts['stores']+counts['validWindows']+counts['rejectedWindows']+
                       counts['diagnosticPairs']+counts['overflowTraps']+len(faults))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cc', help='optional C11 compiler')
    parser.add_argument('--candidate', type=Path, default=cc)
    args = parser.parse_args()
    with TemporaryDirectory(dir=root/'build', prefix='view-boundary-') as tmp:
        work = Path(tmp)
        result = run(work, args.candidate.resolve(strict=True))
        if args.cc:
            result['c11'] = check_c(work, args.cc)
        print(json.dumps(result))
