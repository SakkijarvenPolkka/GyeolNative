"""Optional native math differential test. Requires MPFR 4 (libmpfr.so.6)."""
import argparse
from ctypes import (CDLL, POINTER, Structure, byref, c_double, c_float, c_int,
                    c_long, c_void_p)
import json
import math
from pathlib import Path
from random import Random
import struct
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, invoke, root, suffix

NEAREST, UP, DOWN = 0, 2, 3
FUNCTIONS = ('sin', 'cos', 'exp', 'log')


class Number(Structure):
    _fields_ = [('prec', c_long), ('sign', c_int), ('exponent', c_long),
                ('limbs', c_void_p)]


def mpfr():
    lib = CDLL('libmpfr.so.6')
    value = POINTER(Number)

    def bind(name, returns, *args):
        f = getattr(lib, 'mpfr_' + name)
        f.restype, f.argtypes = returns, args

    bind('init2', None, value, c_long)
    bind('clear', None, value)
    bind('set_d', c_int, value, c_double, c_int)
    bind('get_d', c_double, value, c_int)
    bind('get_flt', c_float, value, c_int)
    bind('nan_p', c_int, value)
    for name in FUNCTIONS:
        bind(name, c_int, value, value, c_int)
    return lib


def encode(x, width):
    return int.from_bytes(struct.pack('<f' if width == 32 else '<d', x), 'little')


def decode(raw, width):
    return struct.unpack('<f' if width == 32 else '<d',
                         raw.to_bytes(width // 8, 'little'))[0]


def reference(lib, name, raw, width):
    # Each binary32 input is also exactly representable as a binary64.
    # Convert both endpoints *directly* to the requested IEEE format.
    # Rounding through double would give a weaker binary32 oracle.
    arg, out = Number(), Number()
    x, y = byref(arg), byref(out)
    function = getattr(lib, 'mpfr_' + name)
    convert = lib.mpfr_get_flt if width == 32 else lib.mpfr_get_d
    lib.mpfr_init2(x, 53)
    try:
        lib.mpfr_set_d(x, decode(raw, width), NEAREST)
        prec = width
        while True:
            lib.mpfr_init2(y, prec)
            try:
                function(y, x, DOWN)
                if lib.mpfr_nan_p(y):
                    # MPFR does not expose payloads. The scalar ABI quiets
                    # input NaNs and uses a negative quiet NaN for invalid.
                    inf = encode(math.inf, width)
                    quiet = (inf & -inf) >> 1
                    sign = 1 << (width-1)
                    if raw & (sign-1) > inf:
                        return raw | quiet, prec
                    return sign | inf | quiet, prec
                low = encode(convert(y, NEAREST), width)
                function(y, x, UP)
                high = encode(convert(y, NEAREST), width)
                if low == high:
                    return low, prec
            finally:
                lib.mpfr_clear(y)
            prec *= 2
    finally:
        lib.mpfr_clear(x)


def samples(rng, width, name, count):
    sign, inf = 1 << (width-1), encode(math.inf, width)
    frac = 23 if width == 32 else 52
    bias = (inf >> frac) // 2
    tiny = 1 << frac
    edge = {0, 1, 2, tiny-1, tiny, tiny+1, inf-1, inf, inf+1, inf+tiny//2, sign-1}
    centers = [0.5, 1., 2., math.ldexp(1., -frac-3)]
    if name in ('sin', 'cos'):
        centers += [math.pi/4, math.pi/2, math.pi, math.tau,
                    math.ldexp(math.pi/2, bias), math.ldexp(math.pi/2, frac)]
    if name == 'exp':
        centers += [math.log(2) * n for n in
                    (1, bias-1, bias+1, bias+frac-1, bias+frac)]
    for center in centers:
        raw = encode(center, width)
        edge.update(range(raw-2, raw+3))
    for raw in sorted(edge):
        yield raw
        yield raw | sign
    for _ in range(count):
        mode = rng.randrange(3)
        if mode == 0:
            yield rng.getrandbits(width)
        elif mode == 1:
            raw = rng.randrange(inf)
            yield raw if name == 'log' else raw | (rng.getrandbits(1) * sign)
        else:
            scale = bias if name == 'exp' else math.tau
            yield encode(rng.uniform(-scale, scale), width)


def probe_source(runtime, name, width):
    # Exercise a named operation, independent of the portable wire format.
    assert name in FUNCTIONS and width in (32, 64)
    single = str(width == 32).lower()
    return runtime + f'\nfn main(x:i64)->i64 {{return pm_exact(PM_{name.upper()},{single},x);}}\n'


def check(directory, random_cases, seed):
    runtime = (root / 'portable_math.gy').read_text('ascii')
    lib, rng = mpfr(), Random(seed)
    totals = {}
    max_precision = 0
    for name in FUNCTIONS:
        for width in (64, 32):
            stem = name + str(width)
            unit = directory / (stem + '.gy')
            exe = directory / (stem + suffix)
            unit.write_text(probe_source(runtime, name, width), 'ascii')
            invoke([cc, 'build', unit, '-o', exe], directory)
            count = 0
            for raw in samples(rng, width, name, random_cases):
                expected, precision = reference(lib, name, raw, width)
                max_precision = max(precision, max_precision)
                arg = raw-(1 << 64) if raw >= 1 << 63 else raw
                result = invoke([exe, str(arg)], directory)
                bits = int(result.stdout) % (1 << 64)
                assert bits == expected, (name, width, hex(raw), hex(expected), hex(bits))
                count += 1
            totals[name + str(width)] = count
    print(json.dumps(dict(ok=True, passed=sum(totals.values()), cases=totals,
                          maxPrecision=max_precision, seed=seed)))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--random-cases', type=int, default=256, help='per operation and format')
    parser.add_argument('--seed', type=int, default=1)
    args = parser.parse_args()
    with TemporaryDirectory(dir=root / 'build', prefix='mpfr-') as work:
        check(Path(work), args.random_cases, args.seed)
