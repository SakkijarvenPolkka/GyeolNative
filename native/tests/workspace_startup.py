"""Separate ELF loader reservations from compiler scratch and resident memory."""
import argparse
import json
from pathlib import Path
from struct import unpack_from
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, invoke, root

MiB = 1 << 20
START = 48 * MiB


def geometry(raw):
    assert raw[:7] == b'\x7fELF\x02\x01\x01'
    at, = unpack_from('<Q', raw, 32)
    width, count = unpack_from('<HH', raw, 54)
    assert width == 56 and at + count * width <= len(raw)
    rows = [unpack_from('<IIQQQQQQ', raw, at + i * width) for i in range(count)]
    loads = [r for r in rows if r[0] == 1]
    writable, = [r for r in loads if r[1] == 6]
    end = max(r[3] + r[6] for r in loads)
    assert 0 < writable[6] and writable[5] <= writable[6]
    assert all(r[2]+r[5] <= len(raw) and r[5] <= r[6] for r in loads)
    assert end < START, ('loader needs the scratch windows before entry', end)
    return dict(loadEnd=end, writableBytes=writable[6])


def constrained(exe, folder, mib, *args):
    import resource

    def cap():
        resource.setrlimit(resource.RLIMIT_AS, (mib * MiB, mib * MiB))

    result = subprocess.run([exe, *args], cwd=folder, input=b'', env={'PATH': ''},
                            preexec_fn=cap, capture_output=True, timeout=30)
    assert result.returncode >= 0 and not result.stderr, (mib, args, result)
    return result


def validate(compiler, folder):
    results = {}
    passed = 0
    for name, command in [('gyeol-linux-x64','rebuild'), ('gyeol-seed-linux-x64','rebuild-seed')]:
        path = compiler.parent/name
        if not path.is_file():
            path = folder/name
            invoke([compiler, command, '-o', path, '--target', 'linux-x64'], root)
        results[name] = geometry(path.read_bytes())
        passed += 1
        if sys.platform == 'linux':
            version = invoke([path, '--version'], folder).stdout
            for mib in (48, 72, 76):
                result = constrained(path, folder, mib, '--version')
                assert result.returncode == 0 and result.stdout == version and version.strip(), result
                passed += 1
    if sys.platform == 'linux':
        src = folder/'small.gy'
        src.write_text('fn main(x:i64)->i64 { return 2*x+2; }\n', encoding='ascii')
        reference = folder/'control'
        invoke([compiler,'build',src,'-o',reference], folder)
        for mib in (48,72,76):
            dest = folder/f'limited-{mib}'
            result = constrained(compiler, folder, mib, 'build', src, '-o', dest)
            if mib * MiB == START:
                assert result.returncode == 1 and not dest.exists(), result
                assert json.loads(result.stdout)['code'] == 'S501', result
            else:
                assert result.returncode == 0 and json.loads(result.stdout)['ok'] is True, result
                assert reference.read_bytes() == dest.read_bytes()
                assert invoke([dest,'20'], folder).stdout == b'42\n'
            passed += 1
    return dict(passed=passed, images=results, constrainedLinuxExecution=sys.platform=='linux')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--compiler', type=Path, default=cc)
    opts = cli.parse_args()
    with TemporaryDirectory(prefix='startup-', dir=root/'build') as tmp:
        print(json.dumps(validate(opts.compiler.resolve(),Path(tmp))))
