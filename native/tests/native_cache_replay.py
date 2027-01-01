"""Rebuild and execute the compiler from its own native GIC2 snapshot.

Run with the matching full compiler from a platform archive, or the output
of the native bootstrap. --require-windows refuses cross-host results.
--large-data exercises real file offsets above a DWORD. --large-overlay
requires a host which permits a >4 GiB trailing overlay on an executable.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from incremental_wide import HEADER, run as wide_cache, seams
from read_bytes_at import test as ranges
from variants import cc, host, invoke, root, suffix, win, release_executable


def digest(path):
    result = sha256()
    with path.open('rb') as fp:
        for block in iter(lambda: fp.read(1 << 20), b''):
            result.update(block)
    return result.hexdigest()


def verify(compiler, directory, large_data, large_overlay):
    identity = digest(compiler)
    snapshot = directory / 'self.gic'
    rebuilt = directory / ('replayed'+suffix)
    trace = []
    for mode in ('written', 'hit', 'bypass'):
        if mode == 'bypass':
            # Corrupt the final real image byte after a successful replay.
            # The stale file must neither run nor be overwritten.
            with snapshot.open('r+b') as fp:
                fp.seek(-1, 2)
                changed = fp.read(1)[0] ^ 1
                fp.seek(-1, 2)
                fp.write(bytes([changed]))
        if snapshot.exists():
            saved = (snapshot.stat().st_mtime_ns, digest(snapshot))
        result = invoke([compiler, 'rebuild', '-o', rebuilt, '--incremental', snapshot],
                        root, timeout=300)
        reply = json.loads(result.stdout)
        assert reply['ok'] and reply['incremental']['cache'] == mode, reply
        assert digest(rebuilt) == identity and digest(compiler) == identity
        if mode == 'written':
            with snapshot.open('rb') as fp:
                fields = HEADER.unpack(fp.read(HEADER.size))
                assert fields[1] == snapshot.stat().st_size
                assert fields[16] == rebuilt.stat().st_size
                fp.seek(-fields[16], 2)
                assert fp.read() == rebuilt.read_bytes()
        else:
            assert saved == (snapshot.stat().st_mtime_ns, digest(snapshot))
        trace.append(reply['incremental'])
        if mode == 'hit':
            # Use the actual cache-produced executable to build and run
            # programs. Requiring a matching hash alone is insufficient.
            with TemporaryDirectory(dir=directory) as d:
                data = ranges(rebuilt, Path(d), (31, 32) if large_data else ())
            with TemporaryDirectory(dir=directory) as d:
                alignments = seams(rebuilt, Path(d))
            overlays = []
            for bit in ((31, 32) if large_overlay else (rebuilt.stat().st_size.bit_length(),)):
                with TemporaryDirectory(dir=directory) as d:
                    overlays.append(wide_cache(rebuilt, bit, Path(d)))
        release_executable(rebuilt)
    return dict(ok=True, host=host, system=platform.system(), osVersion=platform.version(),
                compiler=identity, rebuild=trace, cacheBytes=snapshot.stat().st_size,
                fileRanges=data, alignmentsAndQuota=alignments, overlays=overlays)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--work', type=Path, default=root/'build')
    parser.add_argument('--report', type=Path)
    parser.add_argument('--require-windows', action='store_true')
    parser.add_argument('--large-data', action='store_true')
    parser.add_argument('--large-overlay', action='store_true')
    args = parser.parse_args()
    if not __debug__:
        parser.error('run with assertions enabled')
    if sys.platform not in ('win32', 'linux') or (args.require_windows and not win):
        parser.error('use Python on the requested native host')
    if args.report and args.report.exists():
        parser.error('choose a new report name')
    with TemporaryDirectory(prefix='native-replay-', dir=args.work.resolve()) as d:
        report = verify(args.compiler.resolve(strict=True), Path(d),
                        args.large_data, args.large_overlay)
    raw = json.dumps(report, sort_keys=True)
    if args.report:
        with args.report.open('x', encoding='ascii') as fp:
            fp.write(raw+'\n')
    print(raw)


if __name__ == '__main__':
    main()
