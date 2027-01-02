"""Independent numerical gate for hosted Gyeol binary64 operations.

No host floating-point arithmetic is used in the Python reference. Pass
--cc gcc for an additional C11 control or --counterexamples to run the
wrong programs against the same gate. Use --compiler PATH for a candidate.
"""
import argparse
from fractions import Fraction
from hashlib import sha256
import json
from math import isqrt
import os
from pathlib import Path
from random import Random
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix, win

GY = Path(__file__).with_suffix('.gy')
C = Path(__file__).with_suffix('.c')
SIGN = 1 << 63
MAG = SIGN - 1
HIDDEN = 1 << 52
INF = 2047 << 52
NAN = INF | (1 << 51)
ONE = 1023 << 52
SEED = 0x3757
INT_FIELDS = {'trunc', 'round_trip', 'flags', 'steps', 'find', 'scan', 'contains'}


def nan(bits):
    return (bits & MAG) > INF


def finite(bits):
    """Decode a finite pattern exactly, keeping the zero sign at the caller."""
    exponent = (bits & MAG) >> 52
    if exponent == 2047:
        raise ValueError('nonfinite operand')
    significand = bits & (HIDDEN - 1)
    if exponent:
        significand |= HIDDEN
    shift = max(exponent, 1) - 1075
    value = Fraction(significand << max(0, shift), 1 << max(0, -shift))
    return -value if bits & SIGN else value


def floor_log2(n, d):
    e = n.bit_length() - d.bit_length()
    return e - int((n << max(0, -e)) < (d << max(0, e)))


def encode(value):
    """Round an integer or a rational to nearest, ties to even."""
    if not value:
        return 0
    sign = SIGN if value < 0 else 0
    n, d = abs(value.numerator), value.denominator
    e = max(-1022, floor_log2(n, d))
    if e > 1023:
        return sign | INF
    n <<= max(0, 52-e)
    d <<= max(0, e-52)
    q, r = divmod(n, d)
    q += int(2*r > d or (2*r == d and q & 1))
    # Adding the significand also handles carries into the first normal
    # value, the next binade, or infinity at the overflow midpoint.
    return sign | (((e+1022) << 52) + q)


def square_root(x):
    if x in (0, SIGN, INF):
        return x
    if x & SIGN or nan(x):
        return NAN
    value = finite(x)
    n, d = value.numerator, value.denominator
    e = floor_log2(n, d) // 2
    n <<= max(0, 2*(52-e))
    d <<= max(0, 2*(e-52))
    q = isqrt(n//d)
    # Compare the exact radicand with the square of the rounding midpoint.
    delta = 4*n - d*(2*q+1)**2
    q += int(delta > 0 or (delta == 0 and q & 1))
    return ((e+1022) << 52) + q


def add(x, y):
    if nan(x) or nan(y):
        return NAN
    if (x & MAG) == INF:
        return NAN if (x ^ y) == SIGN else x
    if (y & MAG) == INF:
        return y
    if x == y == SIGN:
        return SIGN
    return encode(finite(x) + finite(y))


def sub(x, y):
    return add(x, y ^ SIGN)


def mul(x, y):
    sign, a, b = (x ^ y) & SIGN, x & MAG, y & MAG
    if nan(x) or nan(y) or (max(a, b) == INF and min(a, b) == 0):
        return NAN
    if max(a, b) == INF:
        return sign | INF
    return sign | encode(finite(a) * finite(b))


def div(x, y):
    sign, a, b = (x ^ y) & SIGN, x & MAG, y & MAG
    if nan(x) or nan(y) or (a == b and a in (0, INF)):
        return NAN
    if a == INF or b == 0:
        return sign | INF
    if b == INF:
        return sign
    return sign | encode(finite(a) / finite(b))


def trunc(x):
    if nan(x):
        return 0
    if (x & MAG) == INF:
        return -SIGN if x & SIGN else MAG
    return max(-SIGN, min(MAG, int(finite(x))))


def key(x):
    # Positive encoding is monotone. Both signs of zero map to integer zero.
    return -(x & MAG) if x & SIGN else x


def flags(x, y):
    if nan(x) or nan(y):
        return 2  # Only != holds.
    a, b = key(x), key(y)
    return sum(1 << i for i, cond in enumerate((a == b, a != b, a < b, a <= b, a > b, a >= b))
               if cond)


def reference(x, y, z, integer, n):
    converted = encode(integer)
    product = mul(x, y)
    total = add(x, y)
    ratio = div(x, y)
    u, v = x, z
    for _ in range(n):
        u, v = add(mul(u, y), v), sub(v, u)
    state, steps = x, 0
    for _ in range(n):
        state = add(state, y) if flags(state, z) & 4 else div(sub(state, z), y)
        steps += 1
        if nan(state):
            break
    items = (x, y, z, x ^ SIGN, y ^ SIGN, z ^ SIGN, converted, ONE, ONE | SIGN)
    reduced = 0
    for item in items:
        reduced = add(reduced, item)
    first = next((i for i, item in enumerate(items) if flags(item, total) & 1), -1)
    return dict(raw=x, converted=converted, trunc=trunc(x), round_trip=trunc(converted),
                reencode=encode(trunc(x)), add=total, sub=sub(x, y), mul=product, div=ratio,
                sqrt=square_root(x), flags=flags(x, y), mul_add=add(product, z),
                split=add(product, z), left=sub(total, z), right=add(x, sub(y, z)),
                residual=sub(x, mul(ratio, y)), norm=square_root(div(add(mul(x, x), mul(y, y)), z)),
                u=u, v=v, countdown=u, state=state, steps=steps, array_sum=reduced, for_sum=reduced,
                find=first, scan=first, contains=int(first >= 0))


def reference_checks():
    # Independent landmarks for the encoding, tie, overflow and square-root rules.
    landmarks = (
        (encode(Fraction(1, 10)), 0x3fb999999999999a),
        (encode(Fraction(1, 1 << 1075)), 0),
        (encode(Fraction(-3, 1 << 1075)), SIGN | 2),
        (encode(Fraction(2*HIDDEN-1, 1 << 1075)), HIDDEN),
        (encode((1 << 53)+1), ONE + (53 << 52)),
        (encode((1 << 53)+3), ONE + (53 << 52) + 2),
        (encode((1 << 1024)-(1 << 970)-1), INF-1),
        (encode((1 << 1024)-(1 << 970)), INF),
        (square_root(1), 486 << 52),
        (square_root(1024 << 52), 0x3ff6a09e667f3bcd),
        (square_root(SIGN), SIGN),
        (div(ONE, SIGN), SIGN | INF),
        (add(SIGN, SIGN), SIGN),
        (trunc(NAN), 0),
        (trunc(INF), MAG),
        (trunc(SIGN | INF), -SIGN),
    )
    for got, expected in landmarks:
        if got != expected:
            raise AssertionError(('reference landmark', got, expected))


def cases(seed):
    half = ONE - HIDDEN
    two63 = ONE + (63 << 52)
    # Noncontracted product, cancellation, division versus reciprocal,
    # and the exact boundary between max finite and infinity.
    yield ONE+(1 << 25), ONE-(1 << 26), ONE | SIGN, 0, 2
    yield encode(1 << 53), ONE, encode(1 << 53), 1, 3
    yield encode(3), encode(10), ONE, 3, 2
    yield INF-1, ONE+(970 << 52), ONE, MAG, 1
    for i in (0, 1, 2, 3, HIDDEN-1, HIDDEN, HIDDEN+1):
        for sign in (0, SIGN):
            yield sign | i, half, 1, -7, 4
    # Conversion of both odd and even halfway cases, and saturation after
    # rounding an integer near +/-2**63. Include all shifts that lose bits.
    for exponent in range(53, 63):
        midpoint = 1 << (exponent-53)
        for delta in (midpoint-1, midpoint, midpoint+1, 3*midpoint):
            integer = (1 << exponent) + delta
            for sign in (1, -1):
                yield encode(sign*integer), ONE, half, sign*integer, 3
    for offset in (0, 1, 511, 512, 513, 1023, 1024):
        yield two63-1, ONE, half, MAG-offset, 1
        yield SIGN | (two63+1), ONE, half, -SIGN+offset, 1
    magnitudes = (0, 1, 3, HIDDEN-1, HIDDEN, HIDDEN+1, half, ONE-1, ONE, ONE+1,
                  two63-1, two63, two63+1, INF-1, INF, INF+1, NAN+0x12345)
    edges = [sign | x for sign in (0, SIGN) for x in magnitudes]
    for i, x in enumerate(edges):
        for j, y in enumerate(edges):
            yield x, y, edges[(7*i+3*j) % len(edges)], i-j, (i+j) % 6
    for n in (0, 1, 2, 3, 4, 7, 8, 9, 15, 16, 17, 31, 32, 33, 63, 64):
        yield ONE+1, half+1, SIGN | half, -1, n
        yield HIDDEN+3, half, SIGN | 1, 1, n
        yield SIGN, 0, SIGN, 0, n
    rng = Random(seed)
    for _ in range(256):
        yield (rng.getrandbits(64), rng.getrandbits(64), rng.getrandbits(64),
               rng.randrange(-SIGN, SIGN), rng.randrange(10))


def exponent_boundaries():
    # Cover every finite exponent field at both ends of the mantissa range.
    # The complementary exponent keeps the product near one when the
    # division of the very same operands would underflow or overflow.
    for exponent in range(2047):
        lower = (exponent << 52) or 1
        upper = (exponent << 52) | (HIDDEN-1)
        other = ((2046-exponent) << 52) | (HIDDEN >> 1)
        yield lower, other, SIGN | ONE, exponent-1023, 2
        yield SIGN | upper, ONE-HIDDEN, lower, 1023-exponent, 1


class Mismatch(AssertionError):
    pass


def verify(rows, expected, output, label):
    lines = iter(output.splitlines())
    observations = nan_checks = 0
    for i, fields in enumerate(expected):
        for field, want in fields.items():
            line = next(lines, None)
            if line is None:
                raise AssertionError((label, 'missing output', i, field))
            got = int(line)
            if not -SIGN <= got < SIGN:
                raise AssertionError((label, 'output outside i64', got))
            if field in INT_FIELDS:
                ok = got == want
            else:
                got &= 2*SIGN-1
                if field != 'raw' and nan(want):
                    nan_checks += 1
                    ok = nan(got)
                else:
                    ok = got == want
            if not ok:
                raise Mismatch(dict(path=label, case=i, input=rows[i], field=field,
                                    expected=want, actual=got))
            observations += 1
    if next(lines, None) is not None:
        raise AssertionError((label, 'extra output'))
    return dict(observations=observations, arithmeticNaNs=nan_checks)


def payload(rows):
    return b''.join(struct.pack('<QQQqq', *row) for row in rows)


def check_c(compiler, work, data):
    flags = ['-std=c11', '-O2', '-ffp-contract=off', '-fno-fast-math', '-Wall', '-Wextra', '-Werror']
    path = work/('c-reference'+suffix)
    env = dict(os.environ, TEMP=str(work), TMP=str(work), TMPDIR=str(work))
    subprocess.run([compiler, *flags, C, '-o', path, '-lm'], env=env, cwd=work,
                   timeout=90, check=True)
    version = subprocess.check_output([compiler, '--version'], cwd=work, timeout=15).splitlines()[0]
    return invoke([path], work, raw=data).stdout, dict(version=version.decode(), flags=flags)


def programs(compiler, work, source, name):
    single, merged = work/(name+suffix), work/(name+'-merged'+suffix)
    helpers, entry = work/(name+'-helpers.gy'), work/(name+'-entry.gy')
    code = source.read_bytes()
    split = code.index(b'fn main(')
    helpers.write_bytes(code[:split])
    entry.write_bytes(code[split:])
    for args in (['check', source], ['check-many', helpers, entry]):
        check = json.loads(invoke([compiler, 'dev', *args, '--json'], work).stdout)
        if not check.get('ok'):
            raise AssertionError(check)
    invoke([compiler, 'dev', 'build', source, '-o', single], work)
    invoke([compiler, 'dev', 'build-many', '-o', merged, helpers, entry], work)
    commands = {'build': [single], 'build-many': [merged]}
    if win:  # Direct run is a Windows host command in Preview 36.
        commands['run'] = [compiler, 'dev', 'run', source]
    return commands


def counterexamples(compiler, work):
    """A compile failure, a crash or a mismatch in another field is not a witness."""
    wrong = (
        ('lose-zero-sign', 'raw', (SIGN, ONE, 0, 0, 1),
         'print(f64_bits(x));', 'print(f64_bits(x+0.0));'),
        ('nan-payload', 'raw', (NAN+9, ONE, 0, 0, 1),
         'print(f64_bits(x));', 'print(f64_bits(x) ^ 1);'),
        ('cast-overflow', 'trunc', (ONE + (63 << 52), ONE, 0, 0, 1),
         'print(trunc_i64(x));',
         'if x>=9223372036854775808.0 { print(-9223372036854775808); } else { print(trunc_i64(x)); }'),
        ('reassociate', 'left', (encode(1 << 53), ONE, encode(1 << 53), 0, 1),
         'print(f64_bits((x+y)-z));', 'print(f64_bits(x+(y-z)));'),
        ('reciprocal', 'div', (encode(3), encode(10), ONE, 1, 2),
         'print(f64_bits(x/y));', 'print(f64_bits(x*(1.0/y)));'),
        ('underflow', 'mul', (3, ONE-HIDDEN, ONE, 1, 1),
         'print(f64_bits(x*y));', 'print(f64_bits((x*y+1.0)-1.0));'),
        ('unordered', 'flags', (NAN+7, ONE, ONE, 0, 1),
         'if x<y { flags=flags+4; }', 'if !(x>=y) { flags=flags+4; }'),
        ('loop-update', 'v', (ONE, encode(2), ONE, 1, 1),
         'v=v-u;', 'v=v-next;'),
    )
    source = GY.read_text(encoding='ascii')
    witnesses = {}
    for name, field, row, old, new in wrong:
        if source.count(old) != 1:
            raise AssertionError(('stale mutation', name))
        src = work/(name+'.gy')
        src.write_bytes(source.replace(old, new).encode('ascii'))
        expected = reference(*row)
        witnesses[name] = {}
        for path, command in programs(compiler, work, src, name).items():
            output = invoke(command, work, raw=payload([row])).stdout
            if len(output.splitlines()) != len(expected):
                raise AssertionError(('incomplete counterexample', name, path))
            try:
                verify([row], [expected], output, path)
            except Mismatch as exc:
                evidence = exc.args[0]
                if evidence['field'] != field:
                    raise
                witnesses[name][path] = evidence
            else:
                raise AssertionError(('incorrect program accepted', name, path))
    return witnesses


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--cc', help='also verify a C11 reference with this GCC or Clang')
    parser.add_argument('--seed', type=int, default=SEED)
    parser.add_argument('--counterexamples', action='store_true')
    parser.add_argument('--sweep-exponents', action='store_true',
                        help='also check the extremes of every finite binary64 exponent field')
    args = parser.parse_args()
    if not __debug__:
        parser.error('the shared test runner requires Python assertions')
    reference_checks()
    compiler = args.compiler.resolve()
    rows = list(cases(args.seed))
    if args.sweep_exponents:
        rows.extend(exponent_boundaries())
    data = payload(rows)
    expected = [reference(*row) for row in rows]
    report = dict(host=host, seed=args.seed, records=len(rows), sweepExponents=args.sweep_exponents,
                  inputSHA256=sha256(data).hexdigest(),
                  compilerSHA256=sha256(compiler.read_bytes()).hexdigest(),
                  sources={p.name: sha256(p.read_bytes()).hexdigest() for p in (GY, C, Path(__file__))},
                  cReference=None, entryPoints={})
    (root/'build').mkdir(exist_ok=True)
    with TemporaryDirectory(dir=root/'build', prefix='binary64-reference-') as tmp:
        work = Path(tmp)
        if args.cc:
            c = str(Path(args.cc).resolve()) if Path(args.cc).is_file() else args.cc
            output, control = check_c(c, work, data)
            report['cReference'] = dict(**control, **verify(rows, expected, output, 'C'))
        for name, command in programs(compiler, work, GY, 'program').items():
            output = invoke(command, work, raw=data).stdout
            report['entryPoints'][name] = verify(rows, expected, output, name)
        if args.counterexamples:
            report['counterexamples'] = counterexamples(compiler, work)
    print(json.dumps(dict(passed=len(report['entryPoints']), **report)))


if __name__ == '__main__':
    main()
