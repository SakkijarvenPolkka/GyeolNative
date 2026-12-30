"""P43-03. Exercise the host's output option slot, including jobs and cache hits."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
WIN = sys.platform == 'win32'
HOST = 'windows-x64' if WIN else 'linux-x64'
COMPILER = ROOT / 'build' / ('gyeol.exe' if WIN else 'gyeol-linux-x64')
OPTIONS = ('--force', '--overwrite')
OLD = b'previous build\x00\n' * 37


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def snapshot(root):
    def identity(p):
        if p.is_dir():
            return 'directory'
        st = p.stat()
        return st.st_ino, st.st_mtime_ns, st.st_mode, sha256(p.read_bytes()).hexdigest()
    return {p.relative_to(root).as_posix(): identity(p) for p in root.rglob('*')}


def exercise(cc, root):
    events = []
    for name, text in {
        'file.gy': '@spec { range0: 0 9 result: add(x0,1) }\n'
                   'fn next(x:i64)->i64 {return x+1;} fn main()->i64 {return next(8);}\n',
        'unit.gy': 'fn twice(x:i64)->i64 {return x+x;}\n',
        'error.gy': 'fn main()->i64 {return true;}\n',
        'sample.gir': 'gir1\nfn 0 i64\nbb 0 0\nimm i64 1 42\nret i64 1\nend\n',
    }.items():
        (root / name).write_bytes(text.encode())

    def call(verb, args, code=None, *, option=None, cache=None, expected=None):
        before = snapshot(root)
        p = subprocess.run([cc, verb, *args], cwd=root, input=b'', capture_output=True, timeout=45)
        require(not p.stderr and p.returncode == int(code is not None), (verb, args, p))
        reply = json.loads(p.stdout)
        require(reply['ok'] is (code is None) and reply.get('code') == code, (verb, args, reply))
        if option:
            require(option in reply['message'] and reply['usage'].startswith('gyeol ' + verb + ' '),
                    (verb, args, reply))
        after = snapshot(root)
        changed = {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
        output = None
        if code:
            require(not changed, (verb, args, changed))
        else:
            name = args[args.index('-o') + 1]
            permitted = {name}
            if cache:
                require(reply['incremental']['cache'] == cache, (args, reply))
                if cache == 'written':
                    permitted.add(args[args.index('--incremental') + 1])
            require(changed == permitted, (verb, args, changed))
            output = (root / name).read_bytes()
            require(output and (expected is None or output == expected), (verb, args, 'wrong artifact'))
        events.append(dict(argv=[verb, *args], code=code or 'ok', cache=cache,
                           changed=sorted(changed), artifact=sha256(output).hexdigest() if output else None))
        return output

    for verb, files in [
        ('build', ['file.gy']), ('build-many', ['file.gy', 'unit.gy']),
        ('object', ['file.gy']), ('header', ['file.gy']), ('proof', ['file.gy']),
        ('ir-pack', ['sample.gir']), ('ir-dump', ['sample.gib'])
    ]:
        name = 'sample.gib' if verb == 'ir-pack' else verb + ' result.exe'
        path = root / name
        args = [*files, '-o', name]
        reference = call(verb, args)
        path.write_bytes(OLD)
        call(verb, args, 'S503')
        for first, second in product(OPTIONS, repeat=2):
            call(verb, [first, *args, second], 'S500', option=second)
        for switch in OPTIONS:
            path.write_bytes(OLD)
            call(verb, ['-o', name, switch, *files], expected=reference)
        call(verb, args, 'S503')

    for verb, files in [('build', ['file.gy']), ('build-many', ['file.gy', 'unit.gy'])]:
        name = verb + '-cached.exe'
        state = verb + '.gic'
        groups = [['--jobs', '1'], *[[f] for f in files], ['-o', name],
                  ['--timed'], ['--target', HOST], ['--incremental', state]]
        args = sum(groups, [])
        reference = call(verb, args, cache='written')
        for switch in OPTIONS:
            for index in range(len(groups) + 1):
                (root / name).write_bytes(OLD)
                trial = groups[:index] + [[switch]] + groups[index:]
                call(verb, sum(trial, []), cache='hit', expected=reference)
            bad = ['error.gy' if arg == files[0] else arg for arg in args]
            call(verb, [*bad, switch], 'S305')
            call(verb, args, 'S503')

    for verb, args in [
        ('check', ['file.gy']), ('check-many', ['file.gy', 'unit.gy']),
        ('inspect', ['file.gy']), ('query', ['file.gy', '--function', 'next']),
        ('extract', ['file.gy', '--function', 'next']),
        ('rebuild', ['-o', 'build result.exe']), ('rebuild-seed', ['-o', 'build result.exe']),
        ('rebuild-history', ['-o', 'build result.exe'])
    ]:
        for switch in OPTIONS:
            call(verb, [*args, switch], 'S500', option=switch)
    return events


def main():
    ap = ArgumentParser(description=__doc__)
    ap.add_argument('--compiler', type=Path, default=COMPILER)
    ap.add_argument('--log', type=Path, help='new JSONL evidence file')
    opts = ap.parse_args()
    with TemporaryDirectory(prefix='gyeol-cli-output-') as folder:
        rows = exercise(opts.compiler.resolve(strict=True), Path(folder))
    if opts.log:
        with opts.log.open('x', encoding='utf-8') as log:
            for row in rows:
                print(json.dumps(row, sort_keys=True), file=log)
    print(json.dumps(dict(check='P43-03', host=HOST, passed=len(rows),
                          outcomes=Counter(row['code'] for row in rows),
                          cache=Counter(row['cache'] for row in rows if row['cache']))))


if __name__ == '__main__':
    main()
