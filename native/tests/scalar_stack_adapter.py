"""Exercise the private caller, System V overflow area and checked COFF adapter."""
import argparse
import json
from pathlib import Path
from struct import unpack_from
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_auto import Suite, TARGETS
from variants import cc, host, invoke


def program():
    declarations, calls, c_calls, expected = [], [], [], []
    # Interleave compact and extended unwind records. Cross both the
    # private caller's fixed outgoing area and an OS stack page.
    for n in (7, 3, 133, 661):
        domain = ' '.join(f'range{i}:{i+1} {i+1}' for i in reversed(range(n)))
        params = ','.join(f'a{i}:i64' for i in range(n))
        args = ','.join(str(i+1) for i in range(n))
        j, k = n//2, n-1
        declarations.append(
            f'@spec {{{domain} result:add(sub(x0,x{j}),x{k})}}\n'
            f'fn window{n}({params})->i64 {{return a0-a{j}+a{k};}}\n')
        value = n-j
        expected.append(value)
        calls.append(f'print(window{n}({args}));\n')
        c_calls.append(f'if (window{n}({args})!={value}) return 1;\n')
    source = ''.join(declarations)+'fn main()->unit {\n'+''.join(calls)+'}\n'
    c = '#include "exports.h"\nint main(void) {\n'+''.join(c_calls)+'return 0;\n}\n'
    return source, c, expected


def mutations(raw, rows):
    def u32(offset):
        return unpack_from('<I', raw, offset)[0]

    xdata, pdata = u32(80), u32(120)
    yield xdata+4
    for i, row in enumerate(rows):
        begin = row['entryOffset']
        end = begin+row['adapterBytes']
        runtime = pdata+i*12
        record = u32(runtime+8)
        yield runtime+8
        yield begin
        yield end-1
        if not record:
            assert len(row['inputRanges']) <= 6
            continue
        # Check saved nonvolatile registers, stack displacement, argument
        # forwarding, CALL displacement and unwind instructions separately.
        info = xdata+record
        yield info+1
        yield info+5
        yield info+46
        yield info+51
        yield begin+raw[info+1]-1
        yield begin+raw[info+1]+2
        call = end-10-(8*10+2*9)-5
        assert raw[call] == 0xe8
        yield call-4
        yield call-12
        yield call+1
        yield call+8
        if row['symbol'] == 'window661':
            assert raw[begin+2:begin+5] == bytes.fromhex('f68424')
            yield begin+6


def check_coff(suite, files):
    raw = files['object'].read_bytes()
    report = json.loads(files['proof'].read_bytes())
    rows = report['exports']
    modified = suite.work/'altered.obj'
    for offset in mutations(raw, rows):
        sample = bytearray(raw)
        sample[offset] ^= 1
        modified.write_bytes(sample)
        result = suite.cmd([suite.checker, files['proof'].name, '--object', modified.name], 1)
        assert result['reason'] == 'object_mismatch', (offset, result)
        suite.counts['alteredObjectsRejected'] += 1
    rows[-1]['adapterBytes'] -= 1
    (suite.work/'altered.json').write_text(json.dumps(report), encoding='ascii')
    result = suite.cmd([suite.checker, 'altered.json'], 1)
    assert result['reason'] == 'object_mismatch'


def native_calls(suite, target, files, c):
    work = suite.work
    (work/'exports.h').write_bytes(files['header'].read_bytes())
    (work/'caller.c').write_text(c, encoding='ascii')
    obj = files['object']
    flags = []
    if target == 'windows-x64':
        subprocess.run(['objcopy', '-O', 'elf64-x86-64', '-j', '.text', obj, 'coff.o'],
                       check=True, cwd=work)
        obj = work/'coff.o'
        flags = ['-mabi=ms', '-D_WIN64', '-Wl,-z,noexecstack']
    for debug in ([], ['-DGYEOL_DEBUG']):
        subprocess.run(['gcc', '-O2', '-Wall', '-Wextra', '-Werror', *flags, *debug,
                        'caller.c', obj, '-o', 'caller'], capture_output=True, check=True, cwd=work)
        invoke([work/'caller'], work)
        suite.counts['nativeCalls'] += 1


def paged_formals(suite):
    # Only the public ABI is used. No private call needs to reserve
    # thousands of ordinary stack homes to declare or replay this leaf.
    n = 5000
    domain = ' '.join(f'range{i}:0 0' for i in range(n))
    params = ','.join(f'a{i}:i64' for i in range(n))
    source = (f'@spec {{{domain} result:x{n-1}}}\n'
              f'fn last({params})->i64 {{return a{n-1};}}\nfn main()->unit {{}}\n')
    for target in TARGETS:
        files = suite.compile(source, target, ('proof', 'object'))
        suite.replay(files)
        if target == 'windows-x64':
            row, = json.loads(files['proof'].read_bytes())['exports']
            raw = bytearray(files['object'].read_bytes())
            start = row['entryOffset']
            assert raw[start+2:start+5] == bytes.fromhex('4889e0')
            # Corrupt the counted page probe without touching the leaf.
            raw[start+7] ^= 1
            path = suite.work/'probe.obj'
            path.write_bytes(raw)
            result = suite.cmd([suite.checker, files['proof'].name, '--object', path.name], 1)
            assert result['reason'] == 'object_mismatch'
            suite.counts['alteredObjectsRejected'] += 1
    dup = suite.work/'duplicate.gy'
    dup.write_text(source.replace(f'a{n-1}:i64', 'a0:i64'), encoding='ascii')
    result = suite.cmd([cc, 'dev', 'check', dup, '--json', '--export'], 1)
    assert result['code'] == 'S302'


def run(suite, gcc):
    source, c, expected = program()
    for target in TARGETS:
        files = suite.compile(source, target, ('proof', 'object', 'header', 'build'))
        suite.replay(files)
        if target == host:
            result = invoke([files['build']], suite.work)
            assert list(map(int, result.stdout.split())) == expected
            suite.counts['hostedCalls'] += len(expected)
        else:
            suite.cmd([suite.checker, files['proof'].name])
        if target == 'windows-x64':
            check_coff(suite, files)
        if gcc:
            native_calls(suite, target, files, c)
    paged_formals(suite)
    return dict(suite.counts)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions.')
    parser = argparse.ArgumentParser()
    parser.add_argument('--gcc', action='store_true', help='exercise both C ABIs on x86-64 Linux')
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        counts = run(Suite(Path(tmp)), args.gcc)
        print(json.dumps(dict(passed=sum(counts.values()), **counts)))
