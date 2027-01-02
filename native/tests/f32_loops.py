"""Compare scheduled mixed-precision loops to exact arithmetic and controls."""
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix, policies
import f32_scalar as single
import f64_rounding_oracle as double

GY = Path(__file__).with_suffix('.gy')
PROFILES = {'checked': ('loop',), 'stack': ('promote',), 'reload': ('hoist',),
            'no_inline': ('inline',)}
SEED = 0xF3244


def widen(x):
    return single.convert(x, single, double)


def narrow(x):
    return single.convert(x, double, single)


def choose(i, x, y, t, a, b, c):
    if i & 1:
        f = narrow(double.add(t, double.encode(b)))
        return single.add(single.product(f, y), c ^ single.SIGN)
    return single.add(single.product(a, x), c)


def reference(n, x, y):
    add, mul = single.add, single.product

    def sub(a, b):
        return add(a, b ^ single.SIGN)

    a, b, d = x, y, double.encode(Fraction(1, 2))
    m = flags = 0
    for i in range(n):
        was = a
        z = narrow(d)
        a = choose(i, b, z, d, a, i, y)
        d = double.add(d, widen(z))
        b = sub(was, b)
        f = single.flags(was, b)
        truths = [not f & 4, f & 32, not f & 1, f & 2, f & 8, f & 16]
        flags += sum(1 << j for j, ok in enumerate(truths) if ok)
        m ^= double.trunc(widen(b))
        if (a & single.MAG) <= single.INF:
            m ^= a
    out = [a, b, d, m, flags, single.SIGN]
    arr = [x]*23
    dot = 0
    for i in range(n):
        arr[i] = add(mul(arr[i], y), single.encode(i))
        dot = add(dot, mul(x, y))
    for i in range(1, n):
        arr[i] = sub(arr[i], arr[i-1])
    out.extend([*arr, dot, dot])
    a, b, c, d = x, y, single.ONE, single.ONE | single.SIGN
    e, f, g, h = widen(x), widen(y), x, y
    for k in range(n):
        u, v = mul(add(a, b), sub(c, d)), mul(add(d, g), sub(c, h))
        w, t = mul(add(b, c), sub(d, a)), mul(add(b, g), sub(h, a))
        a = mul(sub(g, c), add(b, h), True)
        b = choose(k, a, b, e, d, k, c)
        c = sub(d, single.square_root(c))
        d = sub(add(u, v), add(w, t))
        e = double.add(widen(d), f)
        f = double.sub(e, f)
        g ^= single.SIGN
        h = add(narrow(f), g)
    return [*out, a, b, c, d, e, f, g, h]


def verify(case, expected, output, mode):
    n = case[0]
    words = list(map(int, output.splitlines()))
    assert len(words) == len(expected) == 39
    raw = {5, 37, *(6+i for i in range(max(n, 0), 23))}
    if n <= 0:
        raw.update((0, 1, 31, 32, 38))
    for i, (got, want) in enumerate(zip(words, expected)):
        if i in (2, 35, 36):
            got &= 2*double.SIGN-1
            if want == double.NAN and double.nan(got) and got & (1 << 51):
                continue
        elif i not in (3, 4):
            assert 0 <= got <= single.MASK, (case, i, got)
            if (i not in raw and want == single.NAN and
                    (got & single.MAG) > single.INF and got & (1 << 22)):
                continue
        assert got == want, (mode, case, i, got, want)


def cases():
    words = [0, single.SIGN, 1, single.SIGN+3, (1 << 23)-1, 1 << 23,
             single.ONE, single.ONE-1, single.ONE+1, single.INF-1,
             single.INF, single.INF | single.SIGN, single.NAN+5, single.INF+21]
    for i, x in enumerate(words):
        for j, y in enumerate(words):
            yield [(-1, 0, 1, 2, 3, 7, 13, 22, 23)[(i+j) % 9], x, y]
    rng = Random(SEED)
    for _ in range(64):
        yield [rng.randrange(24), rng.getrandbits(32), rng.getrandbits(32)]


def metadata(compiler, target, folder):
    cmd = [compiler, 'inspect', GY, '--symbols', '--target', target]
    info = json.loads(invoke(cmd, folder).stdout)
    assert info['target'] == target
    metrics = {f['name']: f['machine']['ir'] for f in info['functions']}
    for name in ('main', 'mixed', 'packed', 'dot', 'through_record', 'pressure'):
        assert metrics[name]['scheduledLoops'] > 0, (name, metrics[name])
    assert metrics['pressure']['spillSlots'] > 0
    return metrics


def main():
    if not __debug__:
        raise SystemExit('Run with Python assertions enabled')
    tests = [(case, reference(*case)) for case in cases()]
    results, metrics = {}, {}
    with TemporaryDirectory(dir=root/'build', prefix='f32-loop-') as tmp:
        work = Path(tmp)
        for target in ('linux-x64', 'windows-x64'):
            metrics[target] = metadata(cc, target, work)
            invoke([cc, 'dev', 'build', GY, '-o', work/target, '--target', target], work)
        compilers = {'default': cc, **policies(work, PROFILES)}
        for name, tool in compilers.items():
            out = work/('check-'+name+suffix)
            invoke([tool, 'dev', 'build', GY, '-o', out], work)
            digest = sha256()
            for case, expected in tests:
                data = invoke([out, *map(str, case)], work).stdout
                verify(case, expected, data, name)
                digest.update(data)
            bad = invoke([out, '24', '1', '1'], work, 2)
            assert bad.stderr.startswith(b'R007 '), (name, bad)
            results[name] = dict(output=digest.hexdigest(), image=sha256(out.read_bytes()).hexdigest())
        assert len({e['output'] for e in results.values()}) == 1
        assert results['default']['image'] != results['checked']['image']
        print(json.dumps(dict(host=host, seed=SEED, passed=len(tests)*len(results)+len(results),
                              wordsPerProfile=len(tests)*39, results=results, metrics=metrics)))


if __name__ == '__main__':
    main()
