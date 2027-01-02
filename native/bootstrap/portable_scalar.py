"""Build or verify a linked portable scalar executable from trusted source."""
import argparse
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == 'nt'
HOST = 'windows-x64' if WINDOWS else 'linux-x64'
BIN = ROOT / 'build'
CC = BIN / ('gyeol.exe' if WINDOWS else 'gyeol-linux-x64')
CHECKER = BIN / ('gyeol-verify.exe' if WINDOWS else 'gyeol-verify')
UNITS = ('portable_math.gy', 'src/scalar_round.gy', 'src/scalar_fma.gy')
SIDECARS = ('module.gy', 'plan.json', 'replay.json', 'program.gy', 'symbols.json')


def run(work, *cmd):
    p = subprocess.run(cmd, cwd=work, capture_output=True)
    if p.returncode or p.stderr:
        raise ValueError((p.stdout+p.stderr).decode('utf-8', 'replace').strip())
    return p.stdout


def record(value):
    return (json.dumps(value)+'\n').encode('ascii')


def linked_units(work, cc, target, src, name):
    options = ['--target', target]
    if not json.loads(run(work, *cc, 'build', src, '-o', name, *options))['ok']:
        raise ValueError('Failed to link a portable image.')
    info = json.loads(run(work, cc[0], 'inspect', src, '--symbols', '--json', *options))
    if not info['ok'] or info['target'] != target:
        raise ValueError('Failed to locate linked functions.')
    return [dict(name=f['name'], **f['machine']['body']) for f in info['functions']]


def arithmetic_units(work, cc, target, generated, units, name):
    # Isolate the trusted arithmetic units from the entire application.
    # The compiler encodes source positions at checked arithmetic and
    # vector operations. Preserve their byte and line coordinates.
    scratch = work / 'isolated'
    scratch.mkdir()
    try:
        stub = b'fn main()->unit {}'
        # Count standalone CR and LF as well as CRLF. A final CR joins
        # the first newline inserted before the arithmetic units.
        lines = len(re.findall(rb'\r\n|[\r\n]', generated))
        if generated.endswith(b'\r'):
            lines -= 1
        prefix = (stub + b'\n'*lines).ljust(len(generated))
        if len(prefix) != len(generated):
            raise ValueError('No room for the isolated arithmetic entry.')
        (scratch/'units.gy').write_bytes(b'\n'.join([prefix, *units]))
        functions = linked_units(scratch, cc, target, 'units.gy', name)
        return dict(functions=functions, image=(scratch/name).read_bytes().hex())
    finally:
        shutil.rmtree(scratch)


def compile_program(work, source, units, cc, checker, target, name, quota):
    # Only trusted input snapshots are passed to the compiler or emitter.
    work.mkdir()
    (work / 'module.gy').write_bytes(source)
    options = ['--target', target]
    result = run(work, *cc, 'proof', 'module.gy', '-o', 'plan.json', *options)
    if not json.loads(result)['ok']:
        raise ValueError('No plan was produced.')
    check = [checker, '--portable', 'plan.json']
    replay = json.loads(run(work, *check, *quota))
    if not replay['ok'] or replay['scope'] != 'portable-plan':
        raise ValueError('The portable plan was not independently verified.')
    (work / 'replay.json').write_bytes(record(replay))
    generated = run(work, *check, '--emit', 'module.gy', *quota)
    (work / 'program.gy').write_bytes(b'\n'.join([generated, *units]))
    functions = linked_units(work, cc, target, 'program.gy', name)
    isolated = arithmetic_units(work, cc, target, generated, units, name)
    # The software library owns these values and can freely permute them.
    # Bind the helper calls to its actual enum declarations by name.
    constants = dict(re.findall(rb'(?m)^\s*const\s+(PM_\w+)\s*=\s*(-?\d+)\s*;', units[0]))
    tags = {key.decode('ascii'): int(constants[key])
            for key in (b'PM_SIN', b'PM_COS', b'PM_EXP', b'PM_LOG')}
    symbols = dict(target=target, imageSha256=sha256((work / name).read_bytes()).hexdigest(),
                   mathTags=tags, functions=functions, isolated=isolated)
    (work / 'symbols.json').write_bytes(record(symbols))


def read_bundle(folder, files):
    if folder.is_symlink() or set(p.name for p in folder.iterdir()) != set(files):
        raise ValueError('Unexpected portable bundle contents.')
    for path in (folder / item for item in files):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f'Expected a regular bundle file for {path.name}.')


def stage(args):
    dest = args.output.absolute() if args.output else None
    if dest and (dest.exists() or dest.is_symlink()):
        raise ValueError('Choose a new output path.')
    if not dest and args.bundle:
        raise ValueError('--bundle requires --output.')
    name = 'program.exe' if args.target == 'windows-x64' else 'program'
    files = (*SIDECARS, name, 'image.json')
    cc = [args.compiler.resolve(strict=True)]
    if args.dev:
        cc.append('dev')
    checker = args.checker.resolve(strict=True)
    quota = [] if args.work is None else ['--work', str(args.work)]
    if args.max_bytes is not None:
        quota.extend(['--max-bytes', args.max_bytes])
    source = args.source.read_bytes()
    units = [(ROOT / path).read_bytes() for path in UNITS]
    inputs = (source, units, cc, checker, args.target, name, quota)
    with tempfile.TemporaryDirectory(dir=dest.parent if dest else None) as tmp:
        work = Path(tmp)
        reference = work / 'reference'
        candidate = work / 'candidate'
        if dest:
            compile_program(candidate, *inputs)
        else:
            candidate.mkdir()
            if args.verify_bundle:
                read_bundle(args.verify_bundle, files)
                for item in files:
                    shutil.copyfile(args.verify_bundle / item, candidate / item)
            else:
                if not args.image.is_file():
                    raise ValueError('Expected a regular executable file.')
                shutil.copyfile(args.image, candidate / name)
        # Never use a supplied plan, map, report, executable or runtime as
        # the reference. Rebuild in a second, initially empty directory.
        compile_program(reference, *inputs)
        if not args.image:
            for item in SIDECARS:
                if (candidate / item).read_bytes() != (reference / item).read_bytes():
                    raise ValueError(f'Portable bundle file differs from fresh build ({item}).')
        checked = json.loads(run(work, checker, '--portable', 'reference/plan.json',
                                 '--image', 'candidate/'+name, '--reference', 'reference/'+name,
                                 '--source', 'reference/module.gy',
                                 '--symbols', 'reference/symbols.json', *quota))
        if not (checked['ok'] and checked['scope'] == 'portable-image' and
                checked['imageCompared'] and checked['referenceCompared'] and
                checked['arithmeticCompared'] and checked['arithmetic']['functions'] > 0 and
                checked['arithmetic']['semanticProbes'] > 0 and
                checked['target'] == args.target and
                checked['sourceSha256'] == sha256(source).hexdigest() and
                checked['planSha256'] == sha256((reference / 'plan.json').read_bytes()).hexdigest() and
                checked['imageSha256'] == sha256((candidate / name).read_bytes()).hexdigest()):
            raise ValueError('The linked image was not independently checked.')
        if args.verify_bundle:
            if (candidate / 'image.json').read_bytes() != record(checked):
                raise ValueError('Bundle image verdict differs from fresh verification.')
        elif args.bundle:
            (candidate / 'image.json').write_bytes(record(checked))
            read_bundle(candidate, files)
            dest.mkdir()
            try:
                for item in files:
                    os.replace(candidate / item, dest / item)
            except BaseException:
                shutil.rmtree(dest)
                raise
        elif dest:
            os.link(candidate / name, dest)
        return dict(checked, output=str(args.output or args.image or args.verify_bundle),
                    bundleCompared=bool(args.verify_bundle), freshBuild=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path, help='Trusted original .gy file')
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('-o', '--output', type=Path)
    action.add_argument('--image', type=Path, help='Check an existing image without running it')
    action.add_argument('--verify-bundle', type=Path, help='Check the image and all bundle files')
    parser.add_argument('--target', choices=('linux-x64', 'windows-x64'), default=HOST)
    parser.add_argument('--work', type=int, help='Independent checker work units')
    parser.add_argument('--max-bytes', help='Local checker per-file byte limit')
    parser.add_argument('--bundle', action='store_true',
                        help='Write a new directory with sources, plan, executable and evidence')
    parser.add_argument('--dev', action='store_true', help='use the explicit uncertified development compiler')
    parser.add_argument('--compiler', type=Path, default=CC)
    parser.add_argument('--checker', type=Path, default=CHECKER)
    try:
        args = parser.parse_args()
        result = stage(args)
        if args.dev:
            result.update(certified=False, mode='development')
        print(json.dumps(result))
    except (OSError, KeyError, TypeError, ValueError) as e:
        print(json.dumps(dict(ok=False, scope='portable-image', error=str(e))))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
