"""Packed vector replacements, exact binary32 values and original trap sites."""
from fractions import Fraction
import json
import re
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vec_numeric_loops import Suite, host, root, word, MIN, MAX
import f32_scalar as fp


def program(body, extra=''):
    return """fn calc(x:vec[f32],y:mut vec[f32],lo:i64,hi:i64,off:i64,a:f32)->unit {
    """+extra+"""
    for i in lo..hi { """+body+""" }
}
fn main(lo:i64,hi:i64,off:i64,a:i64)->unit {
    vec x:f32;
    vec y:f32;
    for i in 0..17 {vec_push(x,f32_from_bits(0x3e800013+i*7919));}
    for i in 0..19 {vec_push(y,f32_from_bits(0xbe000007+i*9973));}
    calc(x,y,lo,hi,off,f32_from_bits(a));
    for i in 0..vec_len(y) {print(f32_bits(y[i]));}
}"""


def scheduled(loops, ir):
    assert ir['scheduledLoops'] == 1 and ir['unscheduledLoops'] == 0, ir
    # MOVSS m32,xmm may carry a REX prefix. Require an indexed memory
    # operand with a four-byte scale, including high base/index registers.
    stores = re.finditer(rb'\xf3[\x40-\x4f]?\x0f\x11(..)', loops[-1], re.S)
    assert any(m[1][0] < 192 and m[1][0] & 7 == 4 and m[1][1] >> 6 == 2
               for m in stores), (ir, [b.hex() for b in loops])


def result(kind, lo, hi, off, a):
    x = [0x3e800013+i*7919 for i in range(17)]
    y = [0xbe000007+i*9973 for i in range(19)]
    for i in range(lo, hi):
        j = word(off+i)
        if not 0 <= j < len(y):
            return None
        if kind == 'shift':
            if not 0 <= i < len(y):
                return None
            y[j] = fp.add(y[i], a)
        else:
            if not 0 <= i < len(x):
                return None
            if kind == 'axpy':
                y[j] = fp.add(fp.product(a, x[i]), y[j])
            elif kind == 'literal':
                y[j] = fp.product(x[i], fp.encode(Fraction(5, 2)))
            else:
                raise AssertionError(kind)
    return y


def run(folder):
    suite = Suite(folder, None)
    for kind, body in (
            ('axpy', 'y[off+i]=a*x[i]+y[off+i];'),
            ('literal', 'y[off+i]=x[i]*to_f32(2.5);'),
            ('shift', 'y[off+i]=y[i]+a;')):
        suite.module(kind, program(body), scheduled)
        for n in (0, 1, 2, 3, 4, 5, 7, 8, 9, 15, 16, 17, 18, 19, 20):
            for a in (0x80000000, 1, 0x3f800001, 0xc0200000):
                args = (0, n, 0, a)
                suite.compare(args, result(kind, *args))
        for lo, hi, off in [(0, 13, i) for i in range(1, 5)] + [
                (2, 17, -2), (1, 7, -2), (0, 17, 3), (-1, 1, 1),
                (MAX, MIN, 1), (0, 5, MAX), (0, 8, MIN), (MIN, MIN+2, MIN)]:
            args = (lo, hi, off, 0x3f100007)
            suite.compare(args, result(kind, *args))
    suite.reject(program('y[i]=to_f64(x[i]);'))
    suite.reject(program('y[i]=f32_bits(x[i]);'))
    return suite.counts


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with Python assertions enabled')
    with TemporaryDirectory(dir=root/'build', prefix='f32-store-') as tmp:
        counts = run(Path(tmp))
    print(json.dumps(dict(host=host, passed=sum(counts.values()), counts=counts)))
