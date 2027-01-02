"""Check binary64 search lanes, ordered reductions and actual CLI output."""
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix, win


def bits(value):
    return struct.unpack('<q', struct.pack('<d', value))[0]


def number(raw):
    return struct.unpack('<d', struct.pack('<q', raw))[0]


def sequential(values):
    total = 0.0
    for value in values:
        total += value
    return bits(total)


lengths = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 15, 16, 17, 127, 128, 129, 2047, 2048)
passed = 0
observations = 0
with TemporaryDirectory(dir=root / 'build', prefix='f64-scans-') as folder:
    work = Path(folder)
    src = work / 'scans.gy'

    def exercise(name, code, expected, direct=False):
        global passed, observations
        src.write_bytes(code.encode())
        assert json.loads(invoke([cc, 'dev', 'check', src, '--json'], work).stdout)['ok']
        exe = work / (name + suffix)
        invoke([cc, 'dev', 'build', src, '-o', exe], work)
        lines = [str(v).lower() for v in expected]
        commands = [[exe]]
        if direct and win:
            commands.append([cc, 'dev', 'run', src])
        for cmd in commands:
            got = invoke(cmd, work).stdout.decode().splitlines()
            assert len(got) == len(lines), (name, len(got), len(lines))
            for i, (a, b) in enumerate(zip(got, lines)):
                assert a == b, (name, i, a, b)
            observations += len(got)
            passed += 1
        return exe

    for n in lengths:
        # Every lane can be the first match. Zero must miss even in the
        # high (unused) lane of the final scalar load on odd lengths.
        code = f'''fn main()->unit{{
            var xs=[-0.0;{n}];
            print(f64_bits(array_sum(xs)));
            for i in 0..{n} {{xs[i]=to_f64(i)+0.5;}}
            for j in 0..{n+1} {{
                let key=to_f64(j)+0.5;
                print(array_find(xs,key)); print(array_contains(xs,key));
            }}
            print(array_find(xs,0.0)); print(array_contains(xs,-0.0));
            print(f64_bits(array_sum(xs)));
        }}'''
        want = [0]
        for j in range(n+1):
            want.extend((j if j < n else -1, j < n))
        want.extend((-1, False, sequential(i+0.5 for i in range(n))))
        exe = exercise('n'+str(n), code, want, n in (0, 3, 11, 2048))
        if n in (1, 10, 11):
            meta = json.loads(invoke([cc, 'inspect', src, '--symbols'], work).stdout)
            body = meta['functions'][0]['machine']['body']
            native = exe.read_bytes()[body['start']:body['end']]
            pair = bytes.fromhex('660f104008 660fc2c100 660f50c8')
            tail = bytes.fromhex('f20f104008 f20fc2c100 660f50c8')
            ordered = b''.join(bytes.fromhex('f20f5840')+bytes([d]) for d in (8, 16, 24, 32))
            assert (pair in native) == (n >= 2), n
            assert (tail in native) == (n == 11), n
            assert (ordered in native) == (n >= 8), n
            other = 'linux-x64' if host == 'windows-x64' else 'windows-x64'
            cross = work / ('cross'+str(n))
            invoke([cc, 'dev', 'build', src, '-o', cross, '--target', other], work)
            image = cross.read_bytes()
            assert image.startswith(b'\x7fELF' if win else b'MZ'), other
            assert native in image, (n, other)
            passed += 1

    # Include distinct NaN payloads, a signaling NaN, subnormals, duplicate
    # matches in one pair and across pairs, infinities and both zero signs.
    raw = [0x7ff8000000000001, 0x7ff0000000000001, -(1 << 63), 0, 1, 1,
           bits(float('inf')), bits(float('-inf')), 1, -((1 << 63)-1), bits(9.5)]
    probes = raw + [0x7ff8000000000042, bits(-2.25)]
    literals = ','.join(f'f64_from_bits({v})' for v in raw)
    tests = []
    want = []
    for key in probes:
        tests.append(f'print(array_find(xs,f64_from_bits({key})));')
        tests.append(f'print(array_contains(xs,f64_from_bits({key})));')
        pos = next((i for i, v in enumerate(raw) if number(v) == number(key)), -1)
        want.extend((pos, pos >= 0))
    exercise('special', 'fn main()->unit{let xs=['+literals+'];'+''.join(tests)+'}', want, True)

    # Two independent partial sums or a tree reduction change these bits.
    values = [1e30, 1.0, -1e30, 7.0, -7.0, 5e-324, -0.0, 1.0, 1e30, -1e30, 0.25]
    sums = []
    for n in range(1, len(values)+1):
        data = ','.join(repr(v) for v in values[:n])
        sums.append('print(f64_bits(array_sum(['+data+'])));')
    exercise('order', 'fn main()->unit{'+''.join(sums)+'}',
             [sequential(values[:n]) for n in range(1, len(values)+1)], True)

    exercise('effects', '''fn list()->[f64;5]{print(11);return [1.0,2.0,2.0,3.0,4.0];}
        fn key()->f64{print(22);return 2.0;}
        fn main()->unit{print(array_find(list(),key()));print(array_contains(list(),key()));}''',
        [11, 22, 1, 11, 22, True], True)
    src.write_text('fn main()->i64{return array_find([0.0;8],1);}', encoding='ascii')
    out = work / ('bad'+suffix)
    for args in (['check', src, '--json'], ['build', src, '-o', out]):
        diag = json.loads(invoke([cc, 'dev', *args], work, 1).stdout)
        assert diag['code'] == 'S305' and not out.exists(), diag
        passed += 1

print(json.dumps(dict(host=host, passed=passed, lengths=len(lengths), observations=observations)))
