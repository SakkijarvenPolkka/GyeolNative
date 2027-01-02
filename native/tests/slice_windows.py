"""Check nested byte views through the public CLI and an independent byte model."""
import argparse
from hashlib import sha256
from itertools import combinations_with_replacement
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coff import validate_coff
from exports import validate_elf
from freestanding import targets
from variants import ModuleBuilder, cc, host, invoke, root

HOSTS = ('linux-x64', 'windows-x64')
SAMPLE = Path(__file__).with_suffix('.gy').read_text('utf8')
CORE = SAMPLE.split('fn main(')[0]
KERNEL = (root/'examples/byte_pipeline.gy').read_text('utf8').split('fn fill(')[0]
DRIVER = '''
fn main(a:i64,b:i64,c:i64,d:i64)->unit {
    let n=array_len(stdin_bytes());
    let data=[0,255,128,65,10,13,127,7];
    let buf=bytes(n);
    for i in 0..n {buf[i]=(data[i%array_len(data)]+i)&255;}
    let parent=byte_slice(buf,a,b);
    let result=exercise(parent,c,d);
    let child=byte_slice(parent,c,d);
    let size=array_len(child);
    print(array_len(parent));
    print(size);
    print(result);
    write_bytes(buf);
    let whole=size-size%4;
    assert(swap_components(child,whole+4)==1);
    write_bytes(buf);
    assert(swap_components(child,whole)==0);
    write_bytes(buf);
}
'''
SOURCE = KERNEL + CORE + DRIVER


def expected(n, a, b, c, d):
    # Python indexing clips invalid intervals. Only compare valid cases here.
    assert 0 <= a <= b <= n and 0 <= c <= d <= b-a
    data = bytes([0, 255, 128, 65, 10, 13, 127, 7])
    owner = bytearray((data[i % len(data)] + i) % 256 for i in range(n))
    child = memoryview(owner)[a:b][c:d]
    for i, v in enumerate(child):
        child[i] = (v + i + 1) % 256
    weighted = sum(j * v for j, v in enumerate(child, 1))
    before = bytes(owner)
    for i in range(0, len(child)-3, 4):
        child[i], child[i+2] = child[i+2], child[i]
    return (b-a, len(child), weighted), before + before + bytes(owner)


def windows():
    # Every nested half-open interval, including both empty parents and tails.
    for n in range(6):
        for a, lo, hi, b in combinations_with_replacement(range(n+1), 4):
            yield n, a, b, lo-a, hi-a
    for size in (0, 1, 3, 4, 7, 8, 15, 16, 17, 31, 32, 33, 255, 256, 257):
        yield size+11, 1, size+6, 2, size+2


def run_window(work, exe, args):
    out = invoke([exe, *map(str, args[1:])], work, raw=bytes(args[0])).stdout
    # Preserve raw bytes including CR, LF and NUL after the three integers.
    a, b, score, raw = out.split(b'\n', 3)
    return (int(a), int(b), int(score)), raw


def hosted(build, compiler, work):
    count = 0
    reference = None
    for target in HOSTS:
        build(SOURCE, 'check', target=target)
        exe = build(SOURCE, target=target)
        obj = build(SOURCE, 'object', target=target)
        header = build(SOURCE, 'header', target=target).decode('ascii')
        proof = build(SOURCE, 'proof', target=target)
        source = work/'unit.gy'
        export = invoke([compiler, 'dev', 'check', '--export', source, '--json', '--target', target], work)
        assert json.loads(export.stdout)['ok'] is True, export
        info = json.loads(invoke([compiler, 'inspect', source, '--symbols', '--target', target], work).stdout)
        if target == 'linux-x64':
            validate_elf(obj, proof, lanes={'swap_components': ('u8x4', 8)})
            reference = proof
        else:
            validate_coff(obj, proof, header, reference)
        entry, = proof['exports']
        assert entry['symbol'] == 'swap_components' and entry['linkSymbol'] in header
        leaf, = (f['machine']['leaf'] for f in info['functions'] if f['name'] == entry['symbol'])
        assert exe.read_bytes()[leaf['start']:leaf['end']].hex() == entry['hex']
        if target == host:
            for count, args in enumerate(windows(), 1):
                got = run_window(work, exe, args)
                assert got == expected(*args), (args, got, expected(*args))

    # A valid but wrong call treats parent-relative offsets as root-relative.
    wrong = build(SOURCE.replace('exercise(parent,c,d)', 'exercise(buf,c,d)'))
    case = (8, 2, 7, 1, 4)
    got = run_window(work, wrong, case)
    want = expected(*case)
    # The three-byte case has no complete kernel group, so only touch moves.
    assert got == expected(8, 0, 5, 1, 4) and got[0][2] != want[0][2], (got, want)
    return count, dict(args=case, expected=want[0][2], actual=got[0][2])


def traps(build, work):
    # Each trap must name its own operation. A trap in an earlier statement fails.
    prefix = '''// 결의 범위
fn main(a:i64,b:i64,i:i64,x:i64)->i64 {
    let buf=bytes(12);
    let parent=byte_slice(buf,3,8);
    let child=byte_slice(parent,a,b);
    '''
    low, high = -(1 << 63), (1 << 63)-1
    bad_ranges = [(-1, 0), (2, 1), (0, 6), (6, 6), (low, 1), (0, high), (0, 1 << 32)]
    # Several offsets would still be physically inside the larger local buffer.
    bad_indices = [(0, 0, 0), (5, 5, 0), (1, 4, -1), (1, 4, 3),
                   (0, 5, low), (0, 5, high), (0, 1, 1 << 32)]
    count = 0
    for action, marker, cases in [
        ('return array_len(child);', 'byte_slice(parent,a,b)', [(a,b,0,0) for a,b in bad_ranges]),
        ('return child[i];', '[i]', [(*args,0) for args in bad_indices]),
        ('child[i]=x;return 0;', '[i]', [(*args,0) for args in bad_indices] +
         [(1,4,0,x) for x in (-1, 256, 1 << 32, high, low)]),
    ]:
        body = prefix + action + '}'
        start = body.encode().index(marker.encode())
        end = start + len(marker.encode())
        mapped = f'//%gy1 1\n//% {start} {end} 45 {start} {end}\n' + body
        build(mapped, 'check')
        exe = build(mapped)
        for args in cases:
            result = invoke([exe, *map(str, args)], work, 2)
            assert not result.stdout and result.stderr.startswith(
                f'R007 1045:{start}:{end} '.encode()), (args, result)
            count += 1
    return count


def lifetimes(build, work):
    build(SAMPLE, 'check')
    exe = build(SAMPLE)
    sizes = (5, 4096, 20_000_000)
    for n in sizes:
        assert int(invoke([exe, str(n)], work).stdout) == 37*100 + 19 + 2*255 + 3*7, n
    return len(sizes)


def refusals(build):
    # Mark the exact token or expression in the UTF-8 module before stripping tags.
    base = 'fn main()->unit{let buf=bytes(9);let v=byte_slice(buf,1,7);'
    read = base + 'let r:[]u8=v;'
    expired = 'fn main()->unit{if true {let buf=bytes(4);let tiny=byte_slice(buf,1,3);}'
    cases = [
        ('S304', read+'let q=byte_slice(r,1,2);|q|[0]=1;}'),
        ('S304', read+'let empty=byte_slice(r,0,0);|empty|[0]=1;}'),
        ('S304', 'const T:[]u8=[8,9];fn main()->unit{let s=byte_slice(T,0,1);|s|[0]=4;}'),
        ('S305', read+'let q:[]mut u8=|byte_slice(r,0,1)|;}'),
        ('S305', read+'touch(|byte_slice(r,0,1)|);}'),
        ('S305', read+'_=swap_components(|byte_slice(r,0,4)|,4);}'),
        ('S305', base+'_=byte_slice(v,|false|,2);}'),
        ('S303', expired+'_=|tiny|[0];}'),
        ('S303', expired+'|tiny|[0]=1;}'),
        ('S304', base+'var out=v;if true {let tmp=bytes(4);|out|=byte_slice(tmp,0,2);}}'),
        ('S334', 'fn |escape|()->[]mut u8{let b=bytes(3);return byte_slice(b,0,1);}fn main()->unit{}'),
        ('S334', 'fn |leak|(b:[]u8)->[]u8{return byte_slice(b,0,1);}fn main()->unit{}'),
        ('S328', 'struct Saved{p:|[|]u8}fn main()->unit{}'),
    ]
    for code, marked in cases:
        head, token, tail = marked.split('|')
        prefix = KERNEL + CORE + '// 빌린 구간\n' + head
        start = len(prefix.encode())
        span = dict(start=start, end=start+len(token.encode()))
        for target in HOSTS:
            for verb in ('check', 'build', 'object', 'header', 'proof'):
                info = build(prefix+token+tail, verb, code, target)
                assert info['ok'] is False and info['span'] == span, (target, verb, info, span)
                if token.startswith('byte_slice('):
                    assert (info['expected'], info['actual']) == ('[]mut u8', '[]u8'), info
    return len(cases)


def p41_baseline(build):
    # Keep historical limitations out of the candidate's passing criteria.
    source = CORE + 'fn main(a:i64,b:i64)->i64{return a+b;}'
    pos = source.encode().index(b'byte_slice')
    for target in targets:
        for verb in ('check', 'build'):
            info = build(source, verb, 'S362', target)
            assert info['span'] == dict(start=pos, end=pos+10), info
    array = 'fn main()->unit{let a=[1,2,3];_=byte_slice(a,1,2);}'
    for verb in ('check', 'build'):
        info = build(array, verb, 'S305', host)
        assert (info['expected'], info['actual']) == ('[]u8', '[i64;3]'), info
    return dict(byteSliceS362=targets, i64Array='S305')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--p41-baseline', action='store_true', help='also check P41-only unsupported cases')
    args = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    compiler = args.compiler.resolve(strict=True)
    checks = 0

    def check(ok, detail):
        nonlocal checks
        if not ok:
            raise AssertionError(detail)
        checks += 1

    with TemporaryDirectory(dir=root/'build', prefix='slice-checks-') as folder:
        work = Path(folder)
        builder = ModuleBuilder(work, check)

        def build(*args, **kwargs):
            return builder(*args, **kwargs, compiler=compiler)

        count, counterexample = hosted(build, compiler, work)
        trapped = traps(build, work)
        retained = lifetimes(build, work)
        rejected = refusals(build)
        baseline = p41_baseline(build) if args.p41_baseline else None
        print(json.dumps(dict(host=host, compiler=sha256(compiler.read_bytes()).hexdigest(),
                              passed=checks+count+trapped+retained+1, nestedWindows=count,
                              wrongOrigin=counterexample, runtimeTraps=trapped, liveAliases=retained,
                              rejectedSources=rejected, artifactTargets=HOSTS, p41Only=baseline)))


if __name__ == '__main__':
    main()
