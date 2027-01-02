"""Hosted binary32 against exact rational arithmetic with no host float casts."""
from fractions import Fraction
from hashlib import sha256
from math import isqrt
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import json
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import f64_rounding_oracle as double
from variants import cc, host, invoke, root, suffix

GY = Path(__file__).with_suffix('.gy')
SIGN, MAG, INF, ONE = 1 << 31, (1 << 31)-1, 255 << 23, 127 << 23
NAN = INF | (1 << 22)
MASK = 2*SIGN-1
SEED = 0xF3243


def finite(word):
    sig = word & ((1 << 23)-1)
    exp = (word & MAG) >> 23
    assert exp != 255
    if exp:
        sig |= 1 << 23
    v = Fraction(sig, 1 << 149) * (1 << max(0, exp-1))
    return -v if word & SIGN else v


def encode(v, sqrt=False):
    """Quantize in units of the target ulp. Compare exact midpoints."""
    if not v:
        return 0
    sign = SIGN if v < 0 else 0
    n, d = abs(v.numerator), v.denominator
    scale = 2 if sqrt else 1
    exp = max(-126, double.floor_log2(n, d)//scale)
    if exp > 127:
        return sign | INF
    n <<= scale*max(0, 23-exp)
    d <<= scale*max(0, exp-23)
    q = isqrt(n//d) if sqrt else n//d
    diff = (n << scale) - d*(2*q+1)**scale
    q += int(diff > 0 or (diff == 0 and q % 2))
    return sign | (((exp+126) << 23) + q)


def add(x, y):
    if max(x & MAG, y & MAG) >= INF:
        if max(x & MAG, y & MAG) > INF or x ^ y == SIGN:
            return NAN
        return x if x & MAG == INF else y
    if x == y == SIGN:
        return SIGN
    return encode(finite(x) + finite(y))


def product(x, y, divide=False):
    a, b, s = x & MAG, y & MAG, (x ^ y) & SIGN
    if max(a, b) > INF:
        return NAN
    if divide:
        if a == b and a in (0, INF):
            return NAN
        if b == 0 or a == INF:
            return s | INF
        return s if b == INF else s | encode(finite(a)/finite(b))
    if max(a, b) == INF:
        return NAN if min(a, b) == 0 else s | INF
    return s | encode(finite(a)*finite(b))


def convert(x, src, dst):
    a = x & src.MAG
    if a > src.INF:
        return dst.NAN
    sign = dst.SIGN if x & src.SIGN else 0
    return sign | (dst.INF if a == src.INF else dst.encode(src.finite(a)))


def flags(x, y):
    if max(x & MAG, y & MAG) > INF:
        return 2
    a, b = [-(v & MAG) if v & SIGN else v for v in (x, y)]
    return sum(1 << i for i, truth in enumerate((a == b, a != b, a < b, a <= b, a > b, a >= b)) if truth)


def square_root(x):
    if x in (0, SIGN, INF):
        return x
    return NAN if x > INF else encode(finite(x), True)


def reference(row):
    x, y, z, n, q = row
    x, y, z = x & MASK, y & MASK, z & MASK
    single = sys.modules[__name__]
    widened = convert(x, single, double)
    narrowed = convert(q, double, single)
    mul = product(x,y)
    u, v, count = x, z, 0
    for _ in range(4):
        count += int(not (flags(u,v) & 32))
        u, v = add(product(u,y),v), add(v,u ^ SIGN)
    return dict(raw=x, neg=x ^ SIGN, relay=x, integer=encode(n), narrow=narrowed,
                widen=widened, trunc=double.trunc(widened), plus=add(x,y), minus=add(x,y ^ SIGN),
                mul=mul, div=product(x,y,True), sqrt=square_root(x), ordered=add(mul,z), spilled=add(mul,z),
                grouped=add(add(x,y),z ^ SIGN), flags=flags(x,y), u=u, v=v, count=count)


def cases():
    # Cross all edge classes. Test both quiet and signaling NaNs, subnormal
    # carries, finite overflow and the direct integer rounding boundary.
    rng = Random(SEED)
    words = [0, 1, 2, 3, (1<<23)-1, 1<<23, (1<<23)+1, ONE-(1<<23),
             ONE-1, ONE, ONE+1, ONE+2, ONE+(63<<23), INF-1, INF, INF+5, NAN+19]
    words += [x | SIGN for x in words]
    for x in words:
        for y in words:
            yield x,y,rng.choice(words),rng.randrange(-double.SIGN,double.SIGN),rng.getrandbits(64)
    for e in range(255):
        # Binary64 neighbors of an exact midpoint between consecutive singles.
        for f in (0, (1<<23)-1):
            lo = (e<<23) + f
            upper = finite(lo+1) if lo+1 < INF else 1 << 128
            mid = double.encode((finite(lo)+upper)/2)
            for delta in (-1,0,1):
                yield lo,ONE+1,ONE | SIGN, (1<<62)+(1<<38)+delta, mid+delta
                yield lo | SIGN,ONE-1,ONE, -((1<<62)+(1<<38)+delta), double.SIGN | (mid+delta)
    for _ in range(768):
        yield (rng.getrandbits(64),rng.getrandbits(64),rng.getrandbits(64),
               rng.randrange(-double.SIGN,double.SIGN),rng.getrandbits(64))


def verify(records,out):
    actual = list(map(int,out.splitlines()))
    assert len(actual) == len(records)*19, len(actual)
    for i,record in enumerate(records):
        for j,(name,want) in enumerate(record.items()):
            got = actual[19*i+j]
            if name == 'widen':
                got &= 2*double.SIGN-1
                if want == double.NAN and double.nan(got) and got & (1<<51):
                    continue
            elif name not in ('raw','neg','relay','trunc','flags','count'):
                assert 0 <= got <= MASK, (i,name,got)
                if want == NAN and (got & MAG) > INF and got & (1<<22):
                    continue
            if got != want:
                raise AssertionError((i,name,want,got))
    return len(actual)


def counterexamples(work,compiler):
    # Each wrong program must execute and disagree in the intended field.
    mutations = [
        ('raw','f32_bits(x)','f32_bits(x+to_f32(0))',(SIGN,ONE,0,0,0)),
        ('integer','to_f32(n)','to_f32(to_f64(n))',(0,ONE,0,(1<<62)+(1<<38)+1,0)),
        ('grouped','(x+y)-z','x+(y-z)',(encode(1<<24),ONE,encode(1<<24),0,0)),
        ('flags','if x<y','if !(x>=y)',(NAN+1,ONE,0,0,0)),
        ('div','x/y','x*(to_f32(1)/y)',(encode(3),encode(7),0,0,0)),
        ('ordered','x*y+z','to_f32(to_f64(x)*to_f64(y)+to_f64(z))',
         (ONE+1,ONE-2,ONE | SIGN,0,0)),
    ]
    evidence = {}
    for name,old,new,row in mutations:
        text = GY.read_text('ascii')
        assert text.count(old)==1,old
        src = work/(name+'.gy')
        src.write_bytes(text.replace(old,new).encode('ascii'))
        out = work/(name+suffix)
        invoke([compiler,'dev','build',src,'-o',out],work)
        data = struct.pack('<QQQqQ',*row)
        got = invoke([out],work,raw=data).stdout
        try:
            verify([reference(row)],got)
        except AssertionError as exc:
            detail = exc.args[0]
            assert detail[1] == name, detail
            evidence[name] = detail[2:]
        else:
            raise AssertionError(('wrong program accepted',name))
    return evidence


def main(compiler):
    if not __debug__:
        raise SystemExit('Run with Python assertions enabled')
    rows = list(cases())
    raw = b''.join(struct.pack('<QQQqQ',*row) for row in rows)
    expected = list(map(reference,rows))
    with TemporaryDirectory(dir=root/'build',prefix='f32-') as tmp:
        work = Path(tmp)
        modes = double.programs(compiler,work,GY,'single')
        counts, digests = {}, {}
        for name,cmd in modes.items():
            out = invoke(cmd,work,raw=raw).stdout
            counts[name] = verify(expected,out)
            digests[name] = sha256(out).hexdigest()
        assert len(set(digests.values())) == 1
        wrong = counterexamples(work,compiler)
        print(json.dumps(dict(host=host,passed=len(modes)+len(wrong),seed=SEED,
                              inputSHA256=sha256(raw).hexdigest(),outputSHA256=digests,
                              words=counts,records=len(rows),mutations=wrong)))


if __name__ == '__main__':
    main(cc)
