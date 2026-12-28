"""Run a strict native-to-native bootstrap. Python only stages inputs and checks results.

From native/ run with -I -B -S, --issuers PATH/TO/native/build and --out NEW.
Add --matching when the source and both trusted issuers are from the same release.
A failed run keeps its commands and outputs. Use a fresh directory for the next one.
"""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path, PurePosixPath
from shutil import copy
from time import monotonic_ns
import json
import os
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
WIN = sys.platform == 'win32'
HOST, OTHER = ('windows-x64', 'linux-x64') if WIN else ('linux-x64', 'windows-x64')
FULL, SEED = ('gyeol.exe', 'gyeol-seed.exe') if WIN else ('gyeol-linux-x64', 'gyeol-seed-linux-x64')
ENV = {'PATH': ''}
if WIN:
    ENV.update({key: os.environ[key] for key in ('SystemRoot', 'windir')})
TIMEOUT = 240


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def identical(first, second):
    # Compare all bytes, including the host workspace and metadata fields.
    a, b = first.read_bytes(), second.read_bytes()
    if a != b:
        pos = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
        raise ValueError(f'{first.name} differs from {second.name} at byte {pos}, lengths {len(a)}, {len(b)}')
    require(a, f'empty artifact {first}')


def object_fields(items):
    result = {}
    for key, value in items:
        require(key not in result, f'duplicate JSON field {key}')
        result[key] = value
    return result


def reply(raw):
    def invalid(number):
        raise ValueError(f'non-JSON number {number}')
    record = json.loads(raw, object_pairs_hook=object_fields, parse_constant=invalid)
    require(isinstance(record, dict) and type(record.get('ok')) is bool, record)
    return record


def inputs(source):
    names = ['platform/sources.txt', 'seed/sources.txt', 'platform/inputs.txt', 'host/history.gya']
    for name in names[:3]:
        names.extend((source / name).read_text('ascii').splitlines())
    content = {}
    for name in dict.fromkeys(names):
        part = PurePosixPath(name)
        require(part.as_posix() == name and not part.is_absolute() and '..' not in part.parts
                and '\\' not in name and ':' not in name and part.suffix in ('.gy', '.gya', '.txt'), name)
        file = source / name
        require(file.resolve().is_relative_to(source), name)
        raw = file.read_bytes()
        require('\0' not in raw.decode('utf-8'), name)
        content[name] = raw
    return content


def record_json(path, data):
    with path.open('x', encoding='utf8', newline='\n') as fp:
        json.dump(data, fp, indent=2, sort_keys=True)
        fp.write('\n')


class Audit:
    def __init__(self, args):
        self.source = args.source.resolve(strict=True)
        self.issuers = args.issuers.resolve(strict=True)
        self.out = args.out.resolve()
        self.out.mkdir(parents=True, exist_ok=False)
        self.tree = self.out / 'tree'
        self.cache = self.out / 'cache'
        self.samples = self.out / 'samples'
        self.samples.mkdir()
        self.peer = args.peer.resolve(strict=True) if args.peer else None
        self.images = self.out / 'images'
        self.images.mkdir()
        self.cache.mkdir()
        self.log = self.out / 'calls.jsonl'
        self.summary = dict(host=HOST, path=ENV['PATH'], source=str(self.source),
                            issuers=str(self.issuers), matching=args.matching, calls=0)
        self.matching = args.matching
        self.summary['peer'] = str(self.peer) if self.peer else None

    def prepare(self):
        require(WIN or sys.platform == 'linux', 'a native Windows or Linux host is required')
        self.version = json.loads((self.source / 'docs/language.json').read_bytes())['version'].encode('ascii')
        raw = inputs(self.source)
        self.original = {k: sha256(v).hexdigest() for k, v in raw.items()}
        for name, data in raw.items():
            dest = self.tree / name
            dest.parent.mkdir(exist_ok=True, parents=True)
            with dest.open('xb') as fp:
                fp.write(data)
        # No tools archive, Python, shell, precompiled object or existing cache in the input tree.
        self.check_inputs()
        self.issuer = self.out / 'full' / FULL
        self.small = self.out / 'seed' / SEED
        for file in (self.issuer, self.small):
            file.parent.mkdir()
            copy(self.issuers / file.name, file)
            identical(self.issuers / file.name, file)
        require(self.issuer.read_bytes() != self.small.read_bytes(), 'issuer roles have identical inputs')
        self.summary.update(inputs=len(raw), fullIssuer=digest(self.issuer), seedIssuer=digest(self.small))
        record_json(self.out / 'inputs.json', self.original)

    def check_inputs(self):
        current = {p.relative_to(self.tree).as_posix(): digest(p)
                   for p in self.tree.rglob('*') if p.is_file()}
        require(current == self.original, 'native input tree changed')

    def call(self, tool, args, *, output=None, failure=False, observe=None):
        command = [str(tool.resolve(strict=True)), *map(str, args)]
        row = dict(argv=command, cwd=str(self.tree), path=ENV['PATH'], issuer=digest(tool))
        start = monotonic_ns()
        self.summary['calls'] += 1
        try:
            if observe is None:
                process = subprocess.run(command, cwd=self.tree, env=ENV, input=b'', capture_output=True,
                                         timeout=TIMEOUT, creationflags=subprocess.CREATE_NO_WINDOW if WIN else 0)
            else:
                process, row['children'] = observe(command, self.tree, ENV, TIMEOUT)
            row.update(exit=process.returncode, stdout=process.stdout.decode('utf8', 'replace'),
                       stderr=process.stderr.decode('utf8', 'replace'))
            if output is not None:
                row['emitted'] = os.path.lexists(output)
                if output.is_file():
                    row.update(bytes=output.stat().st_size, sha256=digest(output))
                if failure:
                    require(not row['emitted'], f'failed command left {output}')
                else:
                    require(output.is_file() and not output.is_symlink() and row['bytes'] > 0, row)
            require(process.returncode == int(failure) and not process.stderr, row)
            return process.stdout, row.get('children')
        finally:
            row['elapsedNs'] = monotonic_ns() - start
            with self.log.open('a', encoding='utf8', newline='\n') as fp:
                fp.write(json.dumps(row, sort_keys=True) + '\n')

    def emit(self, issuer, label, verb='rebuild', *, names=(), target=None, jobs=None,
             cache=None, reject=None, observe=None):
        kind = target or HOST
        if verb == 'rebuild-history':
            kind = 'windows-x64'
        out = self.images / (label + ('.exe' if kind == 'windows-x64' else '.elf'))
        require(out.parent == self.images and not os.path.lexists(out), out)
        args = [verb]
        if jobs is not None:
            args.extend(['--jobs', str(jobs)])
        if verb == 'build':
            require(len(names) == 1, names)
            args.extend([*names, '-o', out])
        else:
            require((verb == 'build-many') == bool(names), (verb, names))
            args.extend(['-o', out, *names])
        if target:
            args.extend(['--target', target])
        if cache is not None:
            args.extend(['--incremental', cache])
        raw, children = self.call(issuer, args, output=out, failure=reject is not None, observe=observe)
        result = reply(raw)
        if reject is not None:
            require(not result['ok'] and result.get('code') == reject, result)
        else:
            require(result['ok'] and (cache is not None or result == {'ok': True}), result)
            with out.open('rb') as fp:
                magic = fp.read(4)
            require(magic.startswith(b'MZ') if kind == 'windows-x64' else magic == b'\x7fELF', out)
        return out, result, children

    def version_is(self, compiler, expected):
        data, _ = self.call(compiler, ['--version'])
        require(data.rstrip(b'\r\n') == expected, (compiler, data, expected))

    def execute(self, binary, args, expected):
        data, _ = self.call(binary, args)
        require(data.replace(b'\r\n', b'\n') == (str(expected) + '\n').encode('ascii'), (binary, args, data))


def bootstrap(a):
    a.prepare()
    products = {}
    for role, start, verb in [('full', a.issuer, 'rebuild'), ('seed', a.small, 'rebuild-seed')]:
        issuer = start
        for generation in range(1, 5):
            out, _, _ = a.emit(issuer, role + str(generation), verb, target=HOST if generation == 2 else None)
            if generation == 1:
                products[role] = out
                if a.matching:
                    identical(start, out)
            else:
                identical(products[role], out)
            issuer = out
        a.version_is(issuer, a.version)
        foreign, _, _ = a.emit(issuer, role + '-cross', verb, target=OTHER)
        again, _, _ = a.emit(products[role], role + '-repeat', verb, target=OTHER)
        identical(foreign, again)
        if a.peer:
            peer = {'full': 'gyeol', 'seed': 'gyeol-seed'}[role] + ('-linux-x64' if WIN else '.exe')
            identical(foreign, a.peer / peer)
        products[role + 'Cross'] = foreign

    # Compare each optimized-to-seed route after the native seed has emitted itself.
    for name, issuer in [('previous', a.issuer), ('new', products['full'])]:
        initial, _, _ = a.emit(issuer, 'from-' + name, 'rebuild-seed')
        normalized, _, _ = a.emit(initial, 'normalized-' + name, 'rebuild-seed')
        identical(products['seed'], normalized)
    stack, _, _ = a.emit(products['seed'], 'stack')
    optimized, _, _ = a.emit(stack, 'optimized')
    identical(products['full'], optimized)
    again, _, _ = a.emit(optimized, 'optimized-repeat')
    identical(products['full'], again)
    history, _, _ = a.emit(again, 'history', 'rebuild-history')
    second, _, _ = a.emit(products['full'], 'history-repeat', 'rebuild-history')
    identical(history, second)
    products.update(stack=stack, optimized=optimized, history=history)
    require(not list(a.cache.iterdir()), 'ordinary bootstrap wrote to the test cache')
    a.check_inputs()
    a.summary.update(generations=4, products={k: digest(v) for k, v in products.items()})

    # Run the new compiler on a real application. The seed must refuse it.
    sample = a.samples / 'smoke.gy'
    sample.write_bytes(b'fn main(n:i64)->i64{return n*7-3;}\n')
    app, _, _ = a.emit(optimized, 'smoke', 'build', names=[sample])
    a.execute(app, ['-5'], -38)
    a.execute(app, ['9'], 60)
    a.emit(products['seed'], 'seed-application', 'build', names=[sample], reject='S507')
    return products


def main(extra=None, configure=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, default=ROOT, help='native source directory')
    parser.add_argument('--issuers', type=Path, required=True, help='trusted native/build directory')
    parser.add_argument('--out', type=Path, required=True, help='new private evidence directory')
    parser.add_argument('--peer', type=Path, help='independently issued opposite-host build directory')
    parser.add_argument('--matching', action='store_true', help='require the two release images to reproduce themselves')
    if configure:
        configure(parser)
    args = parser.parse_args()
    a = Audit(args)
    try:
        products = bootstrap(a)
        if extra:
            extra(a, products, args)
        a.check_inputs()
        a.summary['ok'] = True
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as exc:
        a.summary.update(ok=False, error=str(exc))
    record_json(a.out / 'report.json', a.summary)
    print(json.dumps(a.summary, sort_keys=True))
    return int(not a.summary['ok'])


if __name__ == '__main__':
    raise SystemExit(main())
