"""Exercise GIC2 offsets with a real executable and a variable-length file overlay.

The default run stays small. Pass --bits 31 32 on a disk that can hold two
complete snapshots and the producer to exercise both large-file boundaries.
Only the executable's trailing data grows. All artifacts are ordinary builds.
"""
import argparse
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

HEADER = struct.Struct('<26Q')
SOURCE = (b'@spec {range0:0 99 proof:exhaustive result:add(x0,1)}\n'
          b'fn checked(x:i64)->i64{return x+1;}\n'
          b'fn other(y:i64)->i64{return y*2;}\n'
          b'fn main()->i64{return checked(3)+other(4)+1;}\n')
SUFFIX = '.exe' if sys.platform == 'win32' else ''


def execute(cmd, cwd):
    p = subprocess.run(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert p.returncode == 0 and not p.stderr, (cmd, p.returncode, p.stdout, p.stderr)
    return p.stdout


def run(compiler, bits, folder):
    boundary = 1 << bits
    assert compiler.stat().st_size < boundary, 'choose a boundary above the compiler size'
    producer = folder / ('producer'+SUFFIX)
    cache = folder / 'state.gic'
    source = folder / 'main.gy'
    shutil.copy(compiler, producer)
    marker = b'checked overlay'
    with producer.open('r+b') as f:
        f.seek(boundary)
        f.write(marker)
    producer_size = producer.stat().st_size
    source.write_bytes(SOURCE)
    rows = {}

    def build(label, state, answer):
        start = time.monotonic()
        out = folder / (label+SUFFIX)
        cmd = [producer, 'dev', 'build', source.name, '-o', out.name]
        if state:
            cmd.extend(['--incremental', cache.name])
        result = json.loads(execute(cmd, folder))
        assert result['ok'], result
        if state:
            assert result['incremental']['cache'] == state, (label, result)
        rows[label] = round(time.monotonic()-start, 3)
        assert int(execute([out], folder)) == answer
        return out.read_bytes(), result.get('incremental')

    def validate(image):
        with cache.open('rb') as f:
            fields = HEADER.unpack(f.read(HEADER.size))
            assert fields[1] == cache.stat().st_size > boundary
            assert fields[6] == producer_size
            f.seek(HEADER.size+boundary)
            assert f.read(len(marker)) == marker
            prefix = HEADER.size+sum(fields[i] for i in (6, 8, 9))+fields[10]*16
            assert prefix > boundary and fields[11] == source.stat().st_size
            f.seek(prefix)
            assert f.read(fields[11]) == source.read_bytes()
            assert fields[14] == 3 and fields[15] >= fields[14]*144
            artifact = prefix+fields[11]+fields[15]
            assert fields[16] == len(image) and artifact+len(image) == fields[1]
            f.seek(artifact)
            assert f.read(len(image)) == image
        return artifact

    clean, _ = build('first', None, 13)
    cold, _ = build('cold', 'written', 13)
    assert cold == clean
    validate(clean)
    serial = cache.stat()
    hit, _ = build('hit', 'hit', 13)
    assert hit == clean and cache.stat().st_mtime_ns == serial.st_mtime_ns
    source.write_bytes(SOURCE.replace(b'other(4)+1', b'other(4)+2'))
    expected, _ = build('changed', None, 14)
    edited, stats = build('edit', 'written', 14)
    assert edited == expected != clean and stats['invalidated'] == 1
    assert stats['reusedBodies'] > 0 and stats['reusedProofs'] == 1, stats
    artifact = validate(edited)
    # A changed byte outside the low file window must invalidate the
    # complete snapshot. Leave it untouched and emit the fresh result.
    with cache.open('r+b') as f:
        f.seek(artifact)
        f.write(bytes([edited[0] ^ 1]))
    bad, _ = build('corrupt', 'bypass', 14)
    assert bad == expected
    with cache.open('rb') as f:
        f.seek(artifact)
        assert f.read(1) == bytes([edited[0] ^ 1])
    size = cache.stat().st_size
    # Valid magic and recorded size alone must never request a payload.
    with cache.open('r+b') as f:
        f.seek(10*8)
        f.write(struct.pack('<Q', 1 << 60))
    malformed, _ = build('overflow', 'bypass', 14)
    assert malformed == expected and cache.stat().st_size == size
    return dict(bits=bits, producerBytes=producer_size, cacheBytes=size,
                artifactOffset=artifact, edit=stats, seconds=rows)


def seams(compiler, folder):
    # Vary the source length to force each alignment of the artifact
    # within its snapshot. The reader streams slices with arbitrary byte alignment.
    source = folder / 'seams.gy'
    residues = set()
    for extra in range(8):
        source.write_bytes(SOURCE + b' ' * extra)
        cache = folder / 'seams.gic'
        out = folder / ('program'+SUFFIX)
        cmd = [compiler, 'dev', 'build', source.name, '-o', out.name, '--incremental', cache.name]
        for mode in ('written','hit'):
            result = json.loads(execute(cmd, folder))
            assert result['incremental']['cache'] == mode, result
            image = out.read_bytes()
            if mode == 'written':
                written = image
                snapshot = cache.read_bytes()
                word = HEADER.unpack_from(snapshot)
                assert word[1] == len(snapshot) and word[16] == len(image)
                assert snapshot[-len(image):] == image
                residues.add((len(snapshot)-len(image)) % 8)
            else:
                assert image == written and cache.read_bytes() == snapshot
            out.unlink()
    assert residues == set(range(8))
    count = len(residues)
    if sys.platform == 'linux':
        import resource
        # Required outputs return an I/O error. A limited optional cache
        # may bypass publication. Neither should leave a partial sibling.
        def limited(args, cap):
            def limit():
                resource.setrlimit(resource.RLIMIT_FSIZE, (cap, cap))
            result = subprocess.run(args, cwd=folder, capture_output=True, preexec_fn=limit)
            assert result.returncode in (0,1) and not result.stderr, result
            return json.loads(result.stdout)
        for cap in (0, len(image)-1):
            result = limited(cmd, cap)
            assert result['code'] == 'S501' and not out.exists()
            assert cache.read_bytes() == snapshot
            count += 1
        cache.unlink()
        result = limited(cmd, len(image))
        assert result['incremental']['cache'] == 'bypass' and out.read_bytes() == image
        assert not cache.exists() and set(folder.iterdir()) == {source, out}
        count += 1
    return count


def main():
    root = Path(__file__).resolve().parents[1]
    default = root/'build'/('gyeol.exe' if SUFFIX else 'gyeol-linux-x64')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=default)
    parser.add_argument('--bits', type=int, nargs='+')
    parser.add_argument('--work', type=Path, default=root/'build')
    args = parser.parse_args()
    compiler = args.compiler.resolve()
    with TemporaryDirectory(prefix='gic-seams-', dir=args.work.resolve()) as name:
        passed = seams(compiler, Path(name))
    for bits in args.bits or [compiler.stat().st_size.bit_length()]:
        with TemporaryDirectory(prefix='gic-', dir=args.work.resolve()) as name:
            result = run(compiler, bits, Path(name))
        print(json.dumps(dict(result, passed=passed+1)), flush=True)


if __name__ == '__main__':
    main()
