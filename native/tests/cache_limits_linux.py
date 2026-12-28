"""Linux snapshot replacement under the existing workspace address limits."""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, invoke, root
from workspace_startup import constrained, geometry, START, MiB


def run(compiler, work):
    geometry(compiler.read_bytes())
    checks = 0
    src = work/'small.gy'
    for limit in (72, 76, 384):
        cache = work/f'cache-{limit}'
        original = None
        for edit, k in enumerate((7, 11, 7)):
            body = f'fn step(x:i64)->i64{{return x*{k};}}'
            src.write_bytes((body+'fn main(x:i64)->i64{return step(x)+2;}').encode())
            ref = work/f'clean-{limit}-{edit}'
            invoke([compiler, 'build', src, '-o', ref], work)
            for jobs, state in ((1, 'written'), (4, 'hit')):
                out = work/f'app-{limit}-{edit}-{jobs}'
                result = constrained(compiler, work, limit, 'build', '--jobs', str(jobs),
                                     src, '-o', out, '--incremental', cache)
                response = json.loads(result.stdout)
                assert result.returncode == 0 and response['ok'], (limit, result)
                assert response['incremental']['cache'] == state, (limit, edit, state, response)
                assert out.read_bytes() == ref.read_bytes() and cache.is_file()
                assert invoke([out, '6'], work).stdout == f'{6*k+2}\n'.encode()
                data = cache.read_bytes()
                if state == 'hit':
                    assert original == data
                else:
                    assert original != data
                    original = data
                checks += 1
            # The existing 48 MiB control cannot start code generation.
            # An early failure must leave the previous generation untouched.
            dest = work/'absent'
            src.write_bytes(src.read_bytes()+b'\n')
            denied = constrained(compiler, work, START//MiB, 'build', src, '-o', dest,
                                 '--incremental', cache)
            assert denied.returncode == 1 and json.loads(denied.stdout)['code'] == 'S501'
            assert not dest.exists() and cache.read_bytes() == original
            checks += 1
    print(json.dumps(dict(passed=checks)))


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--compiler', type=Path, default=cc)
    args = cli.parse_args()
    if not __debug__ or sys.platform != 'linux':
        cli.error('Linux with assertions required')
    with TemporaryDirectory(dir=root/'build', prefix='snapshot-limits-') as path:
        run(args.compiler.resolve(strict=True), Path(path))
