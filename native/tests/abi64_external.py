"""Compare native C11 and C++17 oracles with a generated header and byte-layout application.
From native: python -I -B -S tests/abi64_external.py --out build/abi64 [--msvc | --zig PATH]
Pass --expanded to cross the former 128-type and 16-field boundaries.
"""
import argparse
import json
import sys
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from link_header_pairs import compile_unit, link
from variants import cc, host, invoke, root, win


def inputs(work, expanded):
    source = root/'tests/abi64_external.gy'
    caller = (root/'tests/check_abi64_external.c').read_bytes()
    if not expanded:
        return source, caller
    # Make the adjacent wide members straddle the old field boundary. Both
    # the C compiler and Gyeol compute padding from their own declarations.
    kinds = [('u8', 'uint8_t'), ('u16', 'uint16_t'), ('u32', 'uint32_t'), ('i64', 'int64_t')]
    fields = [(f'gap{i}', *kinds[i % len(kinds)]) for i in range(14)]
    gy = ''.join(f'{name}:{ty}, ' for name,ty,_ in fields)
    c = ''.join(f'    {ty} {name};\n' for name,_,ty in fields).encode('ascii')
    prefix = ''.join(f'struct Prior{i} @layout {{slot:i64}}\n' for i in range(128))
    code = source.read_text('ascii')
    assert code.count('tag:u8, ') == caller.count(b'    uint8_t tag;\n') == 1
    code = prefix + code.replace('tag:u8, ', 'tag:u8, '+gy)
    caller = caller.replace(b'    uint8_t tag;\n', b'    uint8_t tag;\n'+c)
    source = work/'expanded.gy'
    source.write_bytes(code.encode('ascii'))
    return source, caller


def emit(compiler, work, target, source):
    flags = ['--target', target]
    windows = target == 'windows-x64'
    obj = work/('wire.obj' if windows else 'wire.o')
    app = work/('wire.exe' if windows else 'wire.elf')
    header, proof = work/'wire.h', work/'wire.json'
    invoke([compiler, 'check', '--export', source, '--json', *flags], work)
    info = invoke([compiler, 'inspect', source, '--json', *flags], work).stdout
    (work/'inspect.json').write_bytes(info)
    records = {r['name']: r for r in json.loads(info)['structs']}
    far = records['FarPair']
    assert [f['offsetBytes'] for f in far['fields']] == [2**31, 3*2**31, 2**63-16], far
    assert (far['payloadBytes'], far['alignmentBytes']) == (2**63-8, 8), far
    for verb, file in [('object', obj), ('header', header), ('proof', proof), ('build', app)]:
        invoke([compiler, verb, source, '-o', file, *flags], work)
    raw, executable, declarations = obj.read_bytes(), app.read_bytes(), header.read_bytes()
    report = json.loads(proof.read_bytes())
    assert report['objectBytes'] == len(raw)
    assert report['abi'] == ('ms-x64' if windows else 'sysv-amd64')
    exports = report['exports']
    assert sorted(f['symbol'] for f in exports) == ['abi_mix', 'abi_sparse', 'app_labs']
    for f in exports:
        leaf = bytes.fromhex(f['hex'])
        offset, symbol = f['offset'], f['linkSymbol'].encode('ascii')
        assert symbol + b'\0' in raw and symbol in declarations
        assert leaf and raw[offset:offset+len(leaf)] == leaf and leaf in executable
    return obj, app, records['WirePair']


def observe(app, layout, output):
    meta, *pairs = output.splitlines()
    measured = list(map(int, meta.split()))
    fields = {f['name']: f['offsetBytes'] for f in layout['fields']}
    offsets = [fields[name] for name in ('tag','first','second','flags','index','end')]
    assert measured == [layout['payloadBytes'], layout['alignmentBytes'], *offsets], (measured, layout)
    size = measured[0]
    first, second = set(), set()
    for pair in pairs:
        data, after = (bytes.fromhex(value.decode('ascii')) for value in pair.split())
        assert len(data) == len(after) == 3*size
        for values, offset in zip((first, second), offsets[1:3]):
            values.add(int.from_bytes(data[size+offset:size+offset+8], 'little'))
        result = invoke([app], app.parent, raw=data).stdout
        assert result == after, (data.hex(), result.hex(), after.hex())
    required = {0, 2**64-1} | {2**bits+d for bits in (31, 32, 63) for d in (-1, 0, 1)}
    assert required <= first and required <= second, (first, second)
    bad = bytearray(data)
    bad[size+offsets[0]] = 11
    for value in (data[:-1], data+b'\0', bad):
        assert not invoke([app], app.parent, raw=value).stdout
    return dict(layout=measured, pairs=len(pairs), rejectedInputs=3)


def run(opts):
    work = opts.out
    work.mkdir(parents=True)
    program, source = inputs(work, opts.expanded)
    obj, app, layout = emit(opts.compiler.resolve(), work, opts.target, program)
    if opts.expanded:
        assert layout['index'] == 128
        assert [f['name'] for f in layout['fields'][15:17]] == ['first', 'second']
    reports, baseline = {}, None
    for cpp in (False, True):
        for debug in (False, True):
            tag = ('cpp17' if cpp else 'c11') + ('-debug' if debug else '-release')
            src = work/(tag+('.cpp' if cpp else '.c'))
            src.write_bytes(source)
            unit = src.with_suffix(obj.suffix)
            exe = work/(tag+('.exe' if win else ''))
            assert compile_unit(opts, src, unit, debug)
            assert link(opts, cpp, unit, obj, exe, 'abi_mix')
            output = invoke([exe], work).stdout.replace(b'\r\n', b'\n')
            (work/(tag+'.oracle')).write_bytes(output)
            reports[tag] = observe(app, layout, output)
            if baseline is None:
                baseline = output
            assert output == baseline, tag
    return dict(target=opts.target, callers=reports, oracleSHA256=sha256(baseline).hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True, help='new, empty output location')
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--expanded', action='store_true')
    drivers = parser.add_mutually_exclusive_group()
    drivers.add_argument('--msvc', action='store_true')
    drivers.add_argument('--zig', type=Path)
    args = parser.parse_args()
    if not __debug__ or (args.msvc and not win):
        parser.error('enable Python assertions and use --msvc only on Windows')
    args.target, args.out = host, args.out.resolve()
    print(json.dumps(run(args)))
