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


def growth(compiler, folder, control_mib):
    """A fresh build has space for one final arena plus the working set."""
    from incremental_stream import PAGE, answer, digest, gap_compiler, program, run_build

    # Reading a second large unit must preserve already populated pages.
    # Derive both sizes from the successful small-build quota below.
    left, right, out = [folder/p for p in ('left.gy','right.gy','out')]
    piece = control_mib // 3
    padding = b' ' * (piece*MiB)
    left.write_bytes(b'fn main(x:i64)->i64{return other(x)+1;}\n'+padding)
    right.write_bytes(padding+b'fn other(x:i64)->i64{return x*2-1;}\n')
    cmd = ('build-many', '-o', out, left, right)
    invoke([compiler, *cmd], folder)
    expected = digest(out)
    out.unlink()
    allowed = control_mib + 2*piece
    result = constrained(compiler, folder, allowed, *cmd)
    assert result.returncode == 0 and digest(out) == expected, result
    assert invoke([out, '21'], folder).stdout == b'42\n'
    out.unlink()
    result = constrained(compiler, folder, allowed-piece, *cmd)
    assert result.returncode == 1 and json.loads(result.stdout)['code'] == 'S501'
    assert not out.exists()

    # The probe changes placement only. Its final text is larger than
    # half the child's address quota. A second full image cannot fit.
    half = (control_mib + piece)*MiB
    probe = gap_compiler(compiler, folder, half+PAGE)
    steps = PAGE // 8
    (folder/'unit.gy').write_bytes(program(steps))
    assert run_build(probe, folder, cache=False)['ok']
    size = out.stat().st_size
    assert size > half
    expected = digest(out)
    out.unlink()
    result = run_build(probe, folder, cache=False, limit=half*2)
    assert result['ok'] and digest(out) == expected, result
    for x in (0, 7, 91):
        assert int(invoke([out, str(x)], folder).stdout) == answer(x, steps)
    out.unlink()
    result = run_build(probe, folder, cache=False, limit=half)
    assert result['ok'] and digest(out) == expected and size > half, result
    assert int(invoke([out,'91'],folder).stdout) == answer(91,steps)
    out.unlink()
    return dict(sourceBytes=left.stat().st_size + right.stat().st_size,
                sourceQuota=allowed*MiB, imageBytes=size, imageQuota=half,
                imageSHA256=expected, passed=4)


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
        working = (72, 76)
        for mib in (START//MiB, *working):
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
        fresh = growth(compiler, folder, min(working))
        passed += fresh['passed']
    else:
        fresh = None
    return dict(passed=passed, images=results, fresh=fresh, constrainedLinuxExecution=sys.platform=='linux')


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--compiler', type=Path, default=cc)
    opts = cli.parse_args()
    with TemporaryDirectory(prefix='startup-', dir=root/'build') as tmp:
        print(json.dumps(validate(opts.compiler.resolve(),Path(tmp))))
