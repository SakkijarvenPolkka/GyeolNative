"""P43-03. Run the native CLI with reordered option groups and malformed inputs."""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import chain, permutations
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
WIN = sys.platform == 'win32'
HOST = 'windows-x64' if WIN else 'linux-x64'
COMPILER = ROOT / 'build' / ('gyeol.exe' if WIN else 'gyeol-linux-x64')
TARGET = ('--target', HOST)
JSON = ('--json',)
FIX = ('--fix-suggestions',)
SYMBOLS = ('--symbols',)
EXPORT = ('--export',)
OUTPUT = ('-o', 'answer.exe')
JOBS = ('--jobs', '1')
TIMED = ('--timed',)
STATE = ('--incremental', 'state.gic')
APP = ('main.gy',)
LIB = ('결 lib.gy',)
SINGLE = ('file.gy',)
BAD = ('bad.gy',)
SCALAR = ('increment.gy',)
FUNCTION = ('--function', 'twice')
GIR = 'gir1\nfn 0 i64\nbb 0 0\nimm i64 1 42\nret i64 1\nend\n'


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def sha(data):
    return sha256(data).hexdigest()


def orders(parts, first=(), second=()):
    for perm in permutations(parts):
        if not first or perm.index(first) < perm.index(second):
            yield perm


class Trial:
    def __init__(self, compiler, directory, full):
        self.cc = compiler
        self.cwd = directory
        self.full = full
        self.log = []
        self.runs = 0
        self.env = {'PATH': ''}
        if WIN:
            self.env.update({k: os.environ[k] for k in ('SystemRoot', 'windir') if k in os.environ})
        self.files = {
            SINGLE[0]: 'fn main()->i64 { return 42; }\n',
            APP[0]: 'fn main()->i64 { return twice(21); }\n',
            LIB[0]: 'fn twice(x:i64)->i64 { return x + x; }\n',
            BAD[0]: '// 결\nfn main()->i64 { return true; }\n',
            SCALAR[0]: '@spec { range0: 0 7 result: add(x0,1) }\nfn increment(x:i64)->i64 { return x + 1; }\n',
            '-data.gy': 'fn main()->i64 { return 42; }\n',
            'math.gir': GIR,
        }
        for name, value in self.files.items():
            (self.cwd / name).write_bytes(value.encode())

    def invoke(self, args):
        return subprocess.run(args, cwd=self.cwd, env=self.env, input=b'', capture_output=True, timeout=45)

    def command(self, verb, parts, code='ok', *, error='', artifact=False, execute=False):
        args = [verb, *chain.from_iterable(parts)]
        before = set(self.cwd.iterdir())
        out = self.cwd / OUTPUT[1]
        require(not out.exists(), 'output path must be fresh')
        p = self.invoke([self.cc, *args])
        require(p.returncode == int(code != 'ok') and not p.stderr, (args, p.returncode, p.stdout, p.stderr))
        row = dict(args=args, status=code, stdout_sha256=sha(p.stdout))
        if verb != 'extract' or code != 'ok':
            data = json.loads(p.stdout)
            require(data['ok'] is (code == 'ok') and data.get('code', 'ok') == code, (args, data))
            if code == 'S500':
                require(error.lower() in data['message'].lower() and data['usage'].strip(), (args, data))
                row['message'] = data['message']
            if 'incremental' in data:
                row['cache'] = data['incremental']['cache']
        if code != 'ok':
            require(set(self.cwd.iterdir()) == before, ('unexpected output', args))
        if artifact:
            raw = out.read_bytes()
            require(raw, ('empty output', args))
            row['artifact_sha256'] = sha(raw)
            if execute:
                launched = self.invoke([out])
                require(launched.returncode == 0 and not launched.stderr
                        and launched.stdout.replace(b'\r\n', b'\n') == b'42\n', ('wrong answer', args))
                self.runs += 1
            # This is the new temporary product of the preceding invocation.
            out.unlink()
        elif code == 'ok':
            require(set(self.cwd.iterdir()) == before, ('unexpected output', args))
        self.log.append(row)
        return p.stdout

    def equivalent(self, verb, parts, code='ok', *, first=(), second=(), writer=False):
        original = None
        for groups in orders(parts, first, second):
            out = self.command(verb, groups, code, artifact=writer)
            value = (out, self.log[-1].get('artifact_sha256'))
            if original is None:
                original = value
            require(value == original, ('order changed result', verb, parts, groups))
        return original[0]

    def readers(self):
        for target in ('bare-x64', 'linux-x64', 'windows-x64'):
            flags = ('--target', target)
            self.equivalent('check', (SINGLE, JSON, flags))
            self.equivalent('check', (BAD, JSON, flags), 'S305')
        self.equivalent('check', (SINGLE, JSON, FIX, TARGET))
        self.equivalent('check', (EXPORT, SCALAR, JSON, TARGET))
        self.equivalent('check-many', (APP, LIB, FIX, JSON, TARGET), first=APP, second=LIB)
        for left, right, index in ((LIB, BAD, 2), (BAD, LIB, 1)):
            answer = self.equivalent('check-many', (left, right, JSON, TARGET), 'S305',
                                     first=left, second=right)
            require(json.loads(answer)['fileIndex'] == index, 'input order changed')
        self.equivalent('inspect', (APP, LIB, SYMBOLS, JSON, TARGET), first=APP, second=LIB)
        self.equivalent('query', (APP, LIB, FUNCTION), first=APP, second=LIB)
        declaration = self.equivalent('extract', (APP, LIB, FUNCTION), first=APP, second=LIB)
        require(declaration.strip() == self.files[LIB[0]].encode().strip(), 'wrong function')
        self.command('check', (JSON, ('./-data.gy',)))
        self.command('check', (JSON, ('missing.gy',)), 'S501')

    def writers(self):
        for verb in ('object', 'header', 'proof'):
            for os_name in ('linux-x64', 'windows-x64'):
                self.equivalent(verb, (SCALAR, OUTPUT, ('--target', os_name)), writer=True)
        self.equivalent('ir-pack', (('math.gir',), OUTPUT), writer=True)
        packed = self.invoke([self.cc, 'ir-pack', 'math.gir', '-o', 'math.gib'])
        require(packed.returncode == 0 and not packed.stderr and json.loads(packed.stdout)['ok'], packed)
        self.log.append(dict(args=['ir-pack', 'math.gir', '-o', 'math.gib'], status='ok',
                             stdout_sha256=sha(packed.stdout), artifact_sha256=sha((self.cwd/'math.gib').read_bytes())))
        self.equivalent('ir-dump', (('math.gib',), OUTPUT), writer=True)
        for verb, files in [('build', (SINGLE,)), ('build-many', (APP, LIB))]:
            self.command(verb, files, 'S500', error='-o')
            self.command(verb, (OUTPUT, *files, ('--jobs', '2'), TARGET), artifact=True, execute=True)
            cache = ('--incremental', verb + '.gic')
            canonical = ((JOBS, SINGLE, OUTPUT, TIMED, TARGET, cache) if verb == 'build'
                         else (JOBS, TIMED, OUTPUT, APP, LIB, TARGET, cache))
            if self.full:
                matrix = orders(canonical, *(files if len(files) == 2 else ()))
            else:
                matrix = (canonical, (cache, TARGET, *files, OUTPUT, JOBS, TIMED),
                          (TARGET, files[0], cache, TIMED, *files[1:], JOBS, OUTPUT))
            first = None
            for groups in matrix:
                self.command(verb, groups, artifact=True)
                item = self.log[-1]
                require(item['cache'] == ('written' if first is None else 'hit'), ('cache', item))
                if first is None:
                    first = item['artifact_sha256']
                require(first == item['artifact_sha256'], ('output changed', item))
            self.command(verb, (cache, *files, OUTPUT, TARGET, TIMED, ('--jobs','2')), artifact=True)
            require(self.log[-1]['cache'] == 'hit' and self.log[-1]['artifact_sha256'] == first, verb)

    def reject(self):
        for verb, parts in (
            ('check', (JSON, SINGLE, JSON)), ('check', (SINGLE, TARGET, ('--target', 'other'))),
            ('check', (EXPORT, SCALAR, EXPORT)), ('check-many', (FIX, APP, JSON, LIB, FIX)),
            ('inspect', (SYMBOLS, SINGLE, SYMBOLS)), ('query', (FUNCTION, LIB, FUNCTION)),
            ('build', (JOBS, SINGLE, OUTPUT, JOBS)), ('build', (TIMED, SINGLE, OUTPUT, TIMED)),
            ('build-many', (OUTPUT, APP, ('-o', 'two.exe'), LIB)),
            ('build-many', (STATE, APP, OUTPUT, LIB, ('--incremental','two.gic')))):
            self.command(verb, parts, 'S500', error='duplicate')
        for verb, flag, valid in (('check', '--target', (SINGLE,)), ('build', '-o', (SINGLE,)),
                                  ('build', '--jobs', (SINGLE, OUTPUT)),
                                  ('build-many', '--incremental', (APP, LIB, OUTPUT)),
                                  ('extract', '--function', (LIB,))):
            for tail in [(), ('',), ('--json',)]:
                self.command(verb, (*valid, (flag,), tail), 'S500', error=flag)
        for value in ['0', '-1', '+1', '2.0', '3x', '9223372036854775808']:
            self.command('build', (SINGLE, ('--jobs', value), OUTPUT), 'S500', error='--jobs')
        for verb, parts, reason in [
            ('check', (SINGLE, FIX), '--json'), ('check-many', (FIX, APP, LIB), '--json'),
            ('check', (SCALAR, EXPORT, FIX, JSON), '--export'), ('check-many', (JSON,), 'file'),
            ('check', (APP, LIB), 'file'), ('check', (SINGLE, ('--target', 'unknown')), '--target'),
            ('check', (SINGLE, ('--no-such-flag',)), 'unknown'), ('build', (SINGLE, JSON, OUTPUT), 'unknown'),
            ('build-many', (APP, ('--bad',), LIB, OUTPUT), 'unknown'),
            ('rebuild', (JOBS, OUTPUT), 'unknown'), ('rebuild-seed', (STATE, OUTPUT), 'unknown'),
            ('rebuild-history', (TARGET, OUTPUT), 'unknown'), ('object', (SCALAR, TIMED, OUTPUT), 'unknown'),
            ('query', (LIB,), '--function'), ('extract', (LIB, FUNCTION, JSON), 'unknown')]:
            self.command(verb, parts, 'S500', error=reason)
        for name, text in self.files.items():
            require((self.cwd / name).read_bytes() == text.encode(), ('modified input', name))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=COMPILER)
    parser.add_argument('--all-orders', action='store_true', help='all file-order-preserving build permutations')
    parser.add_argument('--log', type=Path, help='optional fresh JSONL evidence file')
    opts = parser.parse_args()
    with TemporaryDirectory(prefix='gyeol-cli-') as tmp:
        trial = Trial(opts.compiler.resolve(strict=True), Path(tmp), opts.all_orders)
        trial.readers()
        trial.writers()
        trial.reject()
        if opts.log:
            with opts.log.open('x', encoding='utf-8') as f:
                for item in trial.log:
                    print(json.dumps(item, sort_keys=True), file=f)
        print(json.dumps(dict(passed=len(trial.log), host=HOST, executions=trial.runs,
                              outcomes=Counter(row['status'] for row in trial.log),
                              cache=Counter(row['cache'] for row in trial.log if 'cache' in row))))


if __name__ == '__main__':
    main()
