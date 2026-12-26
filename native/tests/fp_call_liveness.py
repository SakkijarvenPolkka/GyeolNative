"""Optional x86-64 liveness checks. Run with a native C compiler or --zig.

Use --compiler PATH to check another Gyeol build. --out NEW retains the
inputs, binaries, inspect data and exact output words for comparison.
"""
from ctypes import CDLL, POINTER, c_int, c_longlong, c_ulonglong
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import os
import platform
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, win

SOURCE = Path(__file__).resolve()
FIELDS = ('join', 'nested', 'caller', *(f'pressure[{i}]' for i in range(18)),
          'across', 'mixed', 'bits', *(f'pulse[{i}]' for i in range(8)),
          'callbackDamage', 'controlDamage')
# Distinguish skipped loops, both branches, continue/break and narrow
# argument bugs. Raw words must survive exactly, including NaN payloads.
CASES = (
    (-1, 1, 0x7ff8000000000135), (0, 0, -(1 << 63)), (1, 0, 0), (-13, 7, 1),
    (2, 2, 0x7ff0000000000001), (5, 3, (1 << 52)-1), (-8, 4, -(1 << 63)+1),
    (7, 6, 0x7fefffffffffffff), (16, 9, -1), (-27, 12, 0x7ff0000000000000),
    (2**32+23, 8, -0x10000000000000), (-2**33+11, 17, 0x400921fb54442d18),
)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def oracle(library):
    # Load the compiled C reference in a different process from the actual
    # Gyeol program. Exiting also releases the DLL before temporary cleanup.
    dll = CDLL(str(library))
    ref = dll.g5_reference
    ref.argtypes = [c_longlong, c_longlong, c_longlong, POINTER(c_ulonglong), c_int]
    ref.restype = c_int
    rows = []
    for case in CASES:
        values = (c_ulonglong * (len(FIELDS)-2))()
        if ref(*case, values, len(values)) != 1:
            raise ValueError('C and Python disagree on the number of result words')
        rows.append([c_longlong(v).value for v in values])
    return rows


def reference(library):
    result = subprocess.run([sys.executable, '-I', '-B', '-S', SOURCE,
                             '--reference', library], check=True,
                            capture_output=True, timeout=30)
    return json.loads(result.stdout)


def build_library(work, target, zig):
    windows = target == 'windows-x64'
    path = work/('g5fp.dll' if windows else 'libg5fp.so')
    if zig:
        triple = 'x86_64-windows-gnu' if windows else 'x86_64-linux-gnu'
        driver = [zig, 'cc', '-target', triple]
    else:
        if target != host:
            raise ValueError('cross-build requires --zig')
        driver = ['cc']
    flags = ['-std=c11', '-O2', '-fno-fast-math', '-ffp-contract=off',
             '-ffreestanding', '-fno-stack-protector', '-nostdlib', '-shared',
             '-Wall', '-Wextra', '-Werror']
    if not windows:
        flags += ['-fPIC']
    subprocess.run([*driver, *flags, SOURCE.with_suffix('.c'),
                    SOURCE.with_suffix('.S'), '-o', path],
                   cwd=work, check=True, timeout=300)
    return path


def compile_case(work, compiler, target, stem, source):
    unit = work/(stem+'.gy')
    unit.write_bytes(source.encode())
    out = work/(stem+('.exe' if target == 'windows-x64' else ''))
    for verb, args in [('check', ['--json']), ('inspect', ['--json']), ('build', ['-o',out])]:
        run = invoke([compiler, verb, unit, *args, '--target', target], work)
        item = json.loads(run.stdout)
        assert item['ok'], (verb, item)
        if verb == 'inspect':
            assert item['target'] == target
            (work/(stem+'.inspect.json')).write_bytes(run.stdout)
            functions = {f['name']: f for f in item['functions']}
            assert functions['back']['form'] == 'callback'
            for name in ('pair', 'mix', 'blast', 'watch'):
                assert functions[name]['form'] == 'extern', name
    assert out.is_file()
    return out


def reject_unsupported(work, compiler, target):
    # A private hosted f64 function is not an externally callable f64 callback.
    for code, decl in (
        ('S363','@callback fn cb(x:f64)->i64{return 0;}'),
        ('S362','@callback fn cb(x:i64)->i64{return f64_bits(to_f64(x));}'),
    ):
        unit, out = work/(code+'.gy'), work/(code+'.exe')
        unit.write_bytes((decl+'fn main()->unit{}').encode())
        for verb, args in [('check', ['--json']), ('build', ['-o',out])]:
            p = invoke([compiler, verb, unit, *args, '--target',target], work, 1)
            err = json.loads(p.stdout)
            assert not err['ok'] and err['code'] == code and not out.exists(), (verb,err)


def prepare(work, compiler, target, zig):
    library = build_library(work, target, zig)
    text = SOURCE.with_suffix('.gy').read_text('utf8').replace('g5fp.dll', library.name)
    app = compile_case(work, compiler, target, 'live', text)
    # Change the program under test, never the reference. Demand that the
    # driver detects wrong loop dependencies, argument order and callback.
    for old, new in [('v17*0.875-v16*', 'v17*0.875-v15*'),
                     ('mix(x,k,y,n,', 'mix(y,k,x,n,'),
                     ('h*0.75+old+', 'h*0.75-old+'),
                     ('keep+result', 'keep-result')]:
        assert text.count(old) == 1
        text = text.replace(old, new)
    wrong = compile_case(work, compiler, target, 'wrong', text)
    reject_unsupported(work, compiler, target)
    return library, app, wrong


def verify(target, rows, actual, wrong):
    # Only SysV GPR bits 0..5 are nonvolatile. Win64 additionally owns
    # RDI, RSI and the full low 128 bits of XMM6..15, bits 6..17 here.
    mask = (1 << 18) | ((1 << (18 if target == 'windows-x64' else 6))-1)
    assert len(actual) == len(rows) == len(CASES)
    for case, row, got in zip(CASES, rows, actual):
        expected = row + [0, mask]
        assert len(expected) == len(got) == len(FIELDS), (target,case,got)
        for name, a, b in zip(FIELDS, expected, got):
            if a != b:
                raise AssertionError((target,case,name,'expected',a,'observed',b))
    assert len(wrong) == len(FIELDS)
    changed = [key for key, a, b in zip(FIELDS, actual[0], wrong) if a != b]
    assert changed == ['pressure[17]','mixed','pulse[7]','callbackDamage'], (changed,wrong)
    assert wrong[-2] == 1 << 18, wrong
    return dict(target=target, cases=len(CASES), fields=FIELDS, controlMask=mask,
                programFaultsDetected=changed, callbackDamage=0)


def run(work, compiler, zig):
    library, app, wrong = prepare(work, compiler, host, zig)
    rows = reference(library)
    env = {'PATH': ''}
    if win:
        env.update({k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ})
    else:
        env['LD_LIBRARY_PATH'] = str(work)

    def execute(exe, args):
        p = subprocess.run([exe,*map(str,args)], cwd=work, env=env,
                           capture_output=True, timeout=30)
        assert p.returncode == 0 and not p.stderr, (exe,args,p)
        return list(map(int,p.stdout.splitlines()))

    observed = [execute(app, case) for case in CASES]
    control = execute(wrong, CASES[0])
    (work/'words.json').write_text(json.dumps(dict(inputs=CASES, fields=FIELDS,
        reference=rows, actual=observed, wrong=control), indent=2), encoding='utf8')
    result = verify(host, rows, observed, control)
    result.update(compiler=digest(compiler), library=digest(library), image=digest(app))
    (work/'result.json').write_text(json.dumps(result,indent=2), encoding='utf8')
    print(json.dumps(result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--zig', type=Path, help='local Zig executable for C and assembly')
    parser.add_argument('--out', type=Path, help='retain evidence in a new directory')
    args = parser.parse_args()
    if (not __debug__ or sys.platform not in ('win32','linux')
            or platform.machine().lower() not in ('amd64','x86_64')):
        parser.error('requires assertions and Windows or Linux x86-64')
    compiler = args.compiler.resolve(strict=True)
    zig = args.zig.resolve(strict=True) if args.zig else None
    if args.out:
        work = args.out.resolve()
        work.mkdir(parents=True)
        run(work, compiler, zig)
    else:
        with TemporaryDirectory(prefix='g5-fp-',dir=root/'build') as d:
            run(Path(d),compiler,zig)


if __name__ == '__main__':
    if sys.argv[1:2] == ['--reference']:
        print(json.dumps(oracle(Path(sys.argv[2]))))
    else:
        main()
