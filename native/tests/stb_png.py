"""Run an unmodified third-party PNG writer and substitute its filter score."""
from hashlib import sha256
from pathlib import Path
from subprocess import PIPE, Popen, run
from tempfile import TemporaryDirectory
import argparse
import json
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from link_kernels import validate_elf, verify_linux
from coff import windows_artifacts, validate_pe

root = Path(__file__).resolve().parents[1]
win = sys.platform == 'win32'
suffix = '.exe' if win else ''
compiler = root / 'build' / ('gyeol.exe' if win else 'gyeol-linux-x64')
# nothings/stb 21866938dc8288aec83f31bb02e655a0d3847cd7, stb_image_write.h
digest = '5d89edc8bffd848f3e138b2a1dbec67aadbed591894bde16ade7c83dc233af9b'
original = """            est = 0;
            for (i = 0; i < x*n; ++i) {
               est += abs((signed char) line_buffer[i]);
            }"""

def connect(writer, worker, directory, expected):
    # The two children exchange actual candidate rows and scores directly.
    with Popen([worker], cwd=directory, stdin=PIPE, stdout=PIPE) as gy:
        try:
            with Popen([writer], cwd=directory, stdin=gy.stdout, stdout=gy.stdin) as c:
                gy.stdin.close()
                gy.stdout.close()
                try:
                    status = c.wait(timeout=40)
                    if status != expected:
                        raise RuntimeError(('writer', status, expected))
                finally:
                    if c.poll() is None:
                        c.kill()
            if gy.wait(timeout=10):
                raise RuntimeError(('worker', gy.returncode))
        finally:
            if gy.poll() is None:
                gy.kill()

def main():
    if not __debug__:
        raise RuntimeError('verification requires assertions')
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('header', type=Path)
    p.add_argument('--cc', default='cc')
    p.add_argument('--zig', type=Path, required=win)
    args = p.parse_args()
    cc = [args.zig.resolve(), 'cc'] if args.zig else [args.cc]
    data = args.header.read_bytes()
    if sha256(data).hexdigest() != digest:
        p.error('expected the pinned upstream header')
    text = data.decode('ascii')
    assert text.count(original) == 1
    score = root / 'tests/stb_score.gy'
    with TemporaryDirectory(dir=root / 'build') as tmp:
        work = Path(tmp)
        run([compiler, 'check', score, '--json'], check=True, timeout=30, capture_output=True)
        for verb, ext in [('object','o'), ('header','h'), ('proof','json')]:
            run([compiler, verb, score, '-o', work / ('residual.'+ext)],
                check=True, timeout=30, capture_output=True)
        obj = work / 'residual.o'
        report = json.loads((work / 'residual.json').read_bytes())
        validate_elf(obj.read_bytes(), report, lanes={'residual_magnitudes': ('u8',8)})
        exports = report['exports']
        assert [x['symbol'] for x in exports] == ['residual_magnitudes']
        if win:
            source = work / 'residual.gy'
            source.write_bytes(score.read_bytes())
            obj, entries = windows_artifacts(compiler, source, work/'coff', report)
        def build(label, header, objects=()):
            d = work / label
            d.mkdir()
            (d / 'stb_image_write.h').write_bytes(header.encode('ascii'))
            exe = d / ('writer' + suffix)
            flags = ['-DGYEOL_SCORE'] if label != 'reference' else []
            if objects:
                flags.extend(['-DGYEOL_NATIVE','-I',work/'coff' if win else work])
            run([*cc, '-std=c11', '-O2', *flags, '-I', d,
                 root / 'tests/stb_png.c', *objects, '-o', exe, '-lm'], check=True, timeout=90)
            return exe
        ref = build('reference', text)
        hook = '            est = request_score(line_buffer, x*n, filt + (x*n+1)*j + 1);'
        patched = text.replace(original, hook).replace('best_filter_val = 0x7fffffff, est, i;',
                                                        'best_filter_val = 0x7fffffff, est;')
        writer = build('candidate', patched)
        direct = build('direct', patched, [obj])
        if win:
            validate_pe(direct, entries)
        else:
            verify_linux(direct, exports)
        run([direct], cwd=direct.parent, check=True, timeout=20)
        run([ref], cwd=ref.parent, check=True, timeout=20)
        files = sorted(ref.parent.glob('*.png'))
        assert len(files) == 24
        bad = work / 'wrong.gy'
        bad.write_text(score.read_text('utf8').replace('print(actual)','print(actual+1)'), 'utf8')
        for src, expected in [(bad, 3), (score, 0)]:
            worker = work / (src.stem + suffix)
            run([compiler, 'build', src, '-o', worker], check=True, timeout=30, capture_output=True)
            connect(writer, worker, writer.parent, expected)
            if expected:
                assert not list(writer.parent.glob('*.png'))
        # The checked .gy application embeds the exact kernel exported to C.
        assert bytes.fromhex(exports[0]['hex']) in worker.read_bytes()
        calls = int((writer.parent / 'scores.txt').read_text('ascii'))
        assert calls == 5 * 9 * len(files)
        assert int((direct.parent / 'scores.txt').read_text('ascii')) == calls
        combined = sha256()
        for f in files:
            other = (writer.parent / f.name).read_bytes()
            assert f.read_bytes() == other == (direct.parent / f.name).read_bytes(), f.name
            combined.update(other)
        info = json.loads(run([compiler, 'inspect', score, '--symbols'], check=True, capture_output=True).stdout)
        loops = {f['name']:f['machine']['ir'] for f in info['functions'] if f['name'].startswith('score')}
        for name in ('score', 'score_owned'):
            assert loops[name]['flags'] & 4 and loops[name]['scheduledLoops'] == 1, loops[name]
        print(json.dumps({'stbPng':dict(matched=len(files), scores=calls, scoreIR=loops, header=digest,
                                        wrongScoreRejected=True, pngSHA256=combined.hexdigest(),
                                        linkedScores=calls, linkedKernel=exports[0]['symbol'],
                                        linkedBytes=exports[0]['proof']['bytes'],
                                        objectSHA256=sha256(obj.read_bytes()).hexdigest(),
                                        linkedAs='COFF' if win else 'ELF64')}))

if __name__ == '__main__':
    main()
