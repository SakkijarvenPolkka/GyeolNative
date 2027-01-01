"""Compile hosted index proofs and validate with an independent signed-word oracle.

Run in the native directory with python3 -IBS tests/fixed_index.py.
Pass --baseline path/to/compiler for exact exit status, stdout and stderr comparisons.
"""
from pathlib import Path
import argparse
import json
import re
import shutil
import subprocess as sp
import sys
import tempfile

MASK = (1 << 64) - 1
MIN = -(1 << 63)
MAX = (1 << 63) - 1
VALUES = (MIN, MIN + 1, -65, -64, -17, -1, 0, 1, 3, 4, 7, 15, 16, 17, 32, 255, 256, 257, MAX)


def execute(exe, value):
    p = sp.run([exe, str(value)], capture_output=True, timeout=5)
    return p.returncode, p.stdout, p.stderr


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--compiler', type=Path, default=Path('build') / (
        'gyeol.exe' if sys.platform == 'win32' else 'gyeol-linux-x64'))
    parser.add_argument('--baseline', type=Path)
    args = parser.parse_args()
    counts = dict(programs=0, executions=0, traps=0, structural=0)
    cases = []

    def case(name, body, oracle, guards=None, helpers=''):
        cases.append((name, helpers + 'fn main(x:i64)->unit{' + body + '}', oracle, guards))

    def access(i, n=16):
        return ([i], None) if 0 <= i < n else ([], 'R007')

    for amount in (MIN, -129, -64, -63, -4, -1, 0, 1, 59, 60, 63, 64, 65, 124, 127, MAX):
        case(f'shr{amount}', f'var a=[0;16];let i=x>>>({amount});a[i]=i;print(a[i]);',
             lambda x, k=amount: access((x & MASK) >> (k & 63)), 0 if (amount & 63) >= 60 else None)
    for n, mask in ((4, 3), (19, 13), (31, 31), (37, 0), (256, 255), (255, 255), (2, -1)):
        case(f'mask{n}', f'var a=[0;{n}];let k=({mask})&x;let i=k;a[i]=i;print(a[x&({mask})]);',
             lambda x, n=n, m=mask: access(x & m, n), 0 if 0 <= mask < n else None)
    case('induction', 'var a=[0;23];var s=0;for i in 2..23{if i==x{continue;}a[i]=i;s=s+a[i];}print(s);',
         lambda x: ([sum(i for i in range(2, 23) if i != x)], None), 0)
    case('lower', 'let a=[7;16];for i in x..16{print(a[i]);break;}',
         lambda x: ([], 'R007') if x < 0 else ([7] if x < 16 else [], None))
    case('upper', 'let a=[7;16];for i in 0..x{print(a[i]);}',
         lambda x: ([7] * min(16, max(0, x)), 'R007' if x > 16 else None))
    case('mutable', 'var a=[0;16];var i=x&15;i=x;a[i]=x;print(a[i]);', access)
    case('scope', 'var a=[0;16];if x>=0{let i=x&15;a[i]=i;}let i=x;print(a[i]);', access)
    case('reuse', 'var a=[0;16];for i in 0..16{a[i]=i;}let m=x&7;let k=m;print(a[k]);let i=x;print(a[i]);',
         lambda x: ([x & 7] + access(x)[0], access(x)[1]))
    case('slice', 'let a=[7;16];let b=a[0..4];print(b[x&15]);',
         lambda x: ([7], None) if (x & 15) < 4 else ([], 'R007'))
    case('byte', 'var a=[0;257];let b=bytes(1);b[0]=x&255;let i=b[0];a[i]=i;print(a[b[0]]);',
         lambda x: ([x & 255], None))
    case('rhs', 'var a=[0;16];a[x]=side(x);print(a[x]);',
         lambda x: ([71] + access(x)[0], access(x)[1]),
         helpers='fn side(x:i64)->i64{print(71);return x;}')
    case('division', 'var a=[0;16];a[x]=1/(x-16);',
         lambda x: ([], 'R001' if x == 16 else None if 0 <= x < 16 else 'R007'))
    case('zero', 'var a=[0;16];a[side(x)&0]=side(19);print(a[0]);',
         lambda x: ([x, 19, 19], None), helpers='fn side(x:i64)->i64{print(x);return x;}')
    case('empty', 'let a=[9;0];print(a[x&0]);', lambda x: ([], 'R007'))
    case('truncated', 'var a=[0;16];let k=x&15;a[k]=k;var t=x;' + 't=t+1;' * 1200 + 'print(a[x]);', access)

    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        source = tmp/'proof.gy'
        for name, unit, oracle, guards in cases:
            source.write_text(unit, encoding='utf-8')
            builds = []
            for label, cc in (('proof', args.compiler), ('baseline', args.baseline)):
                if cc is None:
                    continue
                exe = tmp/(label + '.exe')
                exe.unlink(missing_ok=True)
                out = sp.run([cc, 'build', source, '-o', exe], capture_output=True, timeout=30)
                assert out.returncode == 0, (name, out)
                builds.append(exe)
            counts['programs'] += 1
            for x in VALUES:
                actual = execute(builds[0], x)
                if len(builds) > 1:
                    old = execute(builds[1], x)
                    assert actual == old, (name, x, actual, old)
                expected, trap = oracle(x)
                rc, stdout, stderr = actual
                assert rc == (2 if trap else 0), (name, x, actual)
                assert list(map(int, stdout.splitlines())) == expected, (name, x, expected, actual)
                assert stderr.startswith((trap+' ').encode()) if trap else not stderr, (name, x, actual)
                counts['executions'] += 1
                counts['traps'] += int(bool(trap))
            if guards is not None and shutil.which('objdump'):
                meta = json.loads(sp.check_output([args.compiler, 'inspect', source, '--json']))
                body = next(f['machine']['body'] for f in meta['functions'] if f['name'] == 'main')
                dis = sp.check_output(['objdump', '-D', '-b', 'binary', '-m', 'i386:x86-64',
                                       '--no-show-raw-insn', '--start-address='+str(body['start']),
                                       '--stop-address='+str(body['end']), builds[0]], text=True)
                assert len(re.findall(r'\bjb\s+', dis)) == guards, (name, dis)
                counts['structural'] += 1
    print(json.dumps(counts))


if __name__ == '__main__':
    main()
