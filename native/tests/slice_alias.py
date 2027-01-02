"""Check overlapping sibling views, evaluation order and rejected edits."""
import argparse
from collections import Counter
from functools import partial
from hashlib import sha256
from itertools import combinations_with_replacement, product
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root, suffix, dev_success

SOURCE = Path(__file__).with_suffix('.gy').read_text('utf8')
TARGETS = ('linux-x64', 'windows-x64')
DST = 'byte_slice(parent,visit(1,a),visit(2,b))'
SRC = 'byte_slice(reader,visit(3,c),visit(4,d))'
PAYLOAD = bytes([10, 20, 30, 40, 50])
RIGHT = (1, 5, 0, 4)


def expected(data, bounds, bias=1):
    """Compute each final byte directly from the original immutable input."""
    a, b, c, d = bounds
    assert 0 <= a <= b <= len(data) and 0 <= c <= d <= len(data)
    width = min(b-a, d-c)
    gap = a-c
    changed = bytearray()
    for i in range(width):
        # For a right shift, the read can depend on an earlier write.
        # Sum the additions along that chain as an arithmetic progression.
        q, r = divmod(i, gap) if gap > 0 else (0, i)
        delta = (q+1)*(r+bias) + gap*q*(q+1)//2
        changed.append((data[c+r]+delta) % 256)
    return data[:a] + changed + data[a+width:]


def output(data):
    events = bytes([1, 2, 3, 4, 5])
    owner = bytes([161, 162]) + data + bytes([177, 178])
    fresh = bytes([37]) + bytes(len(data)+2) + bytes([48])
    return events + owner + data + fresh


def cases():
    # All four endpoints vary independently, including reversed and empty ranges.
    for n in range(4):
        for bounds in product(range(-1, n+2), repeat=4):
            yield PAYLOAD[:n], bounds
    for n in (4, 5):
        pairs = list(combinations_with_replacement(range(n+1), 2))
        for dst, src in product(pairs, repeat=2):
            yield PAYLOAD[:n], dst+src
    for x in (-(1 << 63), -(1 << 32), 1-(1 << 32), 1 << 32, (1 << 32)+1, (1 << 63)-1):
        for bad in ((x, x), (x, 5), (0, x)):
            yield PAYLOAD, bad+(0, 5)
            yield PAYLOAD, (0, 5)+bad
            yield PAYLOAD, bad+bad
    for n in (7, 8, 9, 15, 16, 17, 31, 32, 33, 255, 256, 257, 4095, 4096, 4097):
        data = bytes((i*73+255) % 256 for i in range(n))
        for bounds in ((1,n,0,n-1), (0,n-1,1,n), (2,n,0,n), (0,n,0,n),
                       (n,n,0,n), (1,n-1,n,n)):
            yield data, bounds


def run_matrix(build, work, counts):
    # Map each complete argument to its own half-open UTF-8 byte interval.
    raw = SOURCE.encode()
    spans = []
    for token in (DST.encode(), SRC.encode()):
        assert raw.count(token) == 1
        start = raw.index(token)
        spans.append((start, start+len(token)))
    marks = ''.join(f'//% {a} {b} 45 {a} {b}\n' for a, b in spans)
    mapped = '//%gy1 2\n' + marks + SOURCE
    build(mapped, 'check')
    exe = build(mapped)
    for data, bounds in cases():
        a, b, c, d = bounds
        first = not (0 <= a <= b <= len(data))
        second = not (0 <= c <= d <= len(data))
        args = [exe, *map(str, bounds)]
        if first or second:
            p = invoke(args, work, 2, raw=data)
            start, end = spans[0 if first else 1]
            assert p.stdout == bytes(range(1, 3 if first else 5)), (bounds, p)
            assert p.stderr.startswith(f'R007 1045:{start}:{end} '.encode()), (bounds, p)
            fault = 'badDst' if first else 'badSrc'
            counts['bothInvalid' if first and second else fault] += 1
        else:
            observed = invoke(args, work, raw=data).stdout
            want = output(expected(data, bounds))
            assert observed == want, (len(data), bounds, observed[:32], want[:32])
            counts['valid'] += 1


def control(build, work, counts):
    # An intentional snapshot changes only cases that need an earlier write.
    wrong = SOURCE.replace('let width=', '''let saved=bytes(array_len(src));
    for k in 0..array_len(src) {saved[k]=src[k];}
    let width=''').replace('dst[i]=(src[i]', 'dst[i]=(saved[i]')
    exe = build(wrong)
    assert expected(PAYLOAD, RIGHT) == bytes([10, 11, 13, 16, 20])
    for bounds, result in [(RIGHT, [10, 11, 22, 33, 44]), ((0, 2, 3, 5), [41, 52, 30, 40, 50])]:
        raw = invoke([exe, *map(str, bounds)], work, raw=PAYLOAD).stdout
        assert raw == output(bytes(result)), (bounds, raw)
        assert (bytes(result) != expected(PAYLOAD, bounds)) == (bounds == RIGHT)
        counts['snapshotControls'] += 1


def rejected_edits(lib, entry):
    # The same library and caller stay at stable file paths throughout the edits.
    narrow = DST.replace('parent', 'reader')
    yield lib, entry.replace(DST, narrow), 'S305', 2, narrow, 1
    yield lib.replace('src:[]u8', 'src:[]mut u8'), entry, 'S305', 2, SRC, 2
    yield lib.replace('dst[i]=', 'src[i]='), entry, 'S304', 1, 'src[i]=', 0
    keep = 'let keep=byte_slice(reader,0,n);'
    yield lib, entry.replace(keep, 'if true {'+keep+'}'), 'S303', 2, 'keep);', 0
    escape = 'fn escape()->[]u8 {let buf=bytes(5);return byte_slice(buf,1,3);}'
    yield lib+escape, entry, 'S334', 1, 'escape', 0


def edits(compiler, target, work, counts):
    folder = work/target
    folder.mkdir()
    lib, entry = folder/'ranges.gy', folder/'entry.gy'
    cache = folder/'edits.gic'
    # Keep the library free of hosted allocation and I/O.
    pre, main = SOURCE.split('fn visit(')
    main = 'fn visit(' + main
    serial = 0

    def compile_pair(jobs=0, state=None, error=None):
        nonlocal serial
        serial += 1
        out = folder/(str(serial)+suffix)
        cmd = [compiler, 'dev', 'build-many']
        if jobs:
            cmd += ['--jobs', str(jobs)]
        cmd += ['-o', out, lib, entry, '--target', target]
        if state or error:
            cmd += ['--incremental', cache]
        info = json.loads(invoke(cmd, folder, int(bool(error))).stdout)
        if error:
            assert info == error and not out.exists(), (cmd, info, error)
            return
        assert info['ok'] is True and out.is_file(), (cmd, info)
        if state:
            assert info['incremental']['cache'] == state, (cmd, info)
        return out

    for bias in (1, 2):
        helper = pre.replace('src[i]+i+1', f'src[i]+i+{bias}')
        lib.write_bytes(helper.encode())
        entry.write_bytes(main.encode())
        cmd = [compiler, 'dev', 'check-many', lib, entry, '--json', '--target', target]
        assert json.loads(invoke(cmd, folder).stdout) == dev_success()
        clean = compile_pair().read_bytes()
        assert compile_pair(2, 'written').read_bytes() == clean
        before = cache.read_bytes()
        for left, right, code, unit, marker, arg in rejected_edits(helper, main):
            lib.write_bytes(left.encode())
            entry.write_bytes(right.encode())
            info = json.loads(invoke(cmd, folder, 1).stdout)
            text = (left, right)[unit-1].encode()
            assert text.count(marker.encode()) == 1
            start = text.index(marker.encode())
            token = {'S304': 'src', 'S303': 'keep'}.get(code, marker)
            assert info['ok'] is False and info['code'] == code and info['fileIndex'] == unit, info
            assert info['span'] == dict(start=start, end=start+len(token.encode())), info
            if arg:
                assert info['argIndex'] == arg, info
                assert (info['expected'], info['actual']) == ('[]mut u8', '[]u8'), info
            compile_pair(2, error=info)
            assert cache.read_bytes() == before, (target, code)
            counts['rejectedEdits'] += 1
        lib.write_bytes(helper.encode())
        entry.write_bytes(main.encode())
        recovered = compile_pair(1, 'hit')
        assert recovered.read_bytes() == clean
        if target == host:
            got = invoke([recovered, *map(str, RIGHT)], folder, raw=PAYLOAD).stdout
            assert got == output(expected(PAYLOAD, RIGHT, bias)), got
        counts['cacheRounds'] += 1


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    args = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    compiler = args.compiler.resolve(strict=True)
    counts = Counter()
    with TemporaryDirectory(dir=root/'build', prefix='slice-alias-') as tmp:
        work = Path(tmp)
        build = partial(ModuleBuilder(work, require), compiler=compiler)
        for target in TARGETS:
            build(SOURCE, 'check', target=target)
            exe = build(SOURCE, target=target)
            if target == host:
                got = invoke([exe, *map(str, RIGHT)], work, raw=PAYLOAD).stdout
                assert got == output(bytes([10, 11, 13, 16, 20])), got
            counts['buildTargets'] += 1
            # The fixture has no contracted export.
            command = [compiler, 'dev', 'check', '--export', work/'unit.gy', '--json', '--target', target]
            unavailable = json.loads(invoke(command, work, 1).stdout)
            for verb in ('object', 'header', 'proof'):
                info = build(SOURCE, verb, 'S350', target)
                end = len(SOURCE.encode())
                assert info == unavailable and info['ok'] is False, info
                assert info['span'] == dict(start=end, end=end), info
                counts['unavailableExports'] += 1
            edits(compiler, target, work, counts)
        run_matrix(build, work, counts)
        control(build, work, counts)
    print(json.dumps(dict(host=host, compiler=sha256(compiler.read_bytes()).hexdigest(),
                          passed=sum(counts.values()), checks=counts)))


if __name__ == '__main__':
    main()
