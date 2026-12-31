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


def program(body):
    return """fn calc(x:vec[f32],y:mut vec[f32],lo:i64,hi:i64,off:i64,a:f32)->unit {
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


def constant(loops, ir):
    scheduled(loops, ir)
    # Neither the checked tail nor the full-width path may repeat CVTSD2SS.
    assert all(b'\xf2\x0f\x5a' not in loop for loop in loops), ir


def variable(loops, ir):
    scheduled(loops, ir)
    # No round trip through the integer bank between narrowing and storing.
    assert b'\xf2\x0f\x5a' in loops[-1], ir
    assert not re.search(rb'\x66[\x40-\x4f]?\x0f\x7e[\xc0-\xff]', loops[-1])


def conversions(suite):
    suite.module('narrow', """fn calc(x:vec[f64],y:mut vec[f32])->unit {
    for i in 0..vec_len(x) { y[i]=to_f32(x[i]); }
}
fn main(bits:i64)->unit {
    vec x:f64;
    vec y:f32;
    for i in 0..5 {
        vec_push(x,f64_from_bits(bits+i));
        vec_push(y,to_f32(1));
    }
    calc(x,y);
    for i in 0..5 {print(f32_bits(y[i]));}
}""", variable)
    for raw in (0, 1 << 63, 0x3690000000000000, 0x380fffffe0000000,
                0x3ff0000010000000, 0xbff0000030000000, 0x47effffff0000000,
                0x7feffffffffffffb):
        suite.compare([word(raw)], [fp.convert(raw+i, fp.double, fp) for i in range(5)])

    # The lifted result needs a full-loop lifetime even under pressure.
    suite.module('reuse', program(
        'let l=x[i]*to_f32(2.5); let r=y[i]*to_f32(3); '
        'let t=(x[i]-y[i])*to_f32(1.25); y[i]=l+(r+t);'), constant)
    for n in (0, 1, 2, 7, 16, 17):
        y = [0xbe000007+i*9973 for i in range(19)]
        for i in range(n):
            x = 0x3e800013+i*7919
            left = fp.product(x, fp.encode(Fraction(5, 2)))
            right = fp.product(y[i], fp.encode(3))
            diff = fp.add(x, y[i] ^ fp.SIGN)
            y[i] = fp.add(left, fp.add(right, fp.product(diff, fp.encode(Fraction(5, 4)))))
        suite.compare([0, n, 0, 0], y)


def grouped(loops, ir):
    scheduled(loops, ir)
    assert ir['flags'] & 4 and len(loops) == 2, (ir, [b.hex() for b in loops])
    packed, tail = loops
    assert re.search(rb'\xf3[\x40-\x4f]?\x0f\x6f', packed)
    assert re.search(rb'\xf3[\x40-\x4f]?\x0f\x7f', packed)
    assert b'\x0f\x82' not in packed and b'\x0f\x82' in tail
    assert any(b'\x0f'+op in packed and b'\xf3\x0f'+op in tail
               for op in (b'\x58', b'\x59', b'\x5c', b'\x5e'))


def intervals(suite):
    # Both offsets wrap. limit-3 is not representable for the first two
    # nonempty ranges at MIN. Leave the signed scalar tail in control.
    suite.module('wrap', """fn calc(x:vec[f32],y:mut vec[f32],lo:i64,hi:i64,off:i64)->unit {
    for i in lo..hi { y[i+off]=x[off+i]/to_f32(2); }
}
fn main(lo:i64,hi:i64,off:i64)->unit {
    vec x:f32;
    vec y:f32;
    for i in 0..15 {vec_push(x,to_f32(3*i-7));vec_push(y,f32_from_bits(1));}
    calc(x,y,lo,hi,off);
    for i in 0..15 {print(f32_bits(y[i]));}
}""", grouped)
    for lo in (MIN, -13, 0, MAX-16):
        for n in (0, 1, 2, 3, 4, 5, 7, 8, 9, 15, 16):
            expected = [fp.encode(Fraction(3*i-7, 2)) if i < n else 1 for i in range(15)]
            suite.compare((lo, lo+n, word(-lo)), expected if n <= 15 else None)

    # The range proof and the data pointer stride are independent. A
    # reduction may omit repeated bounds checks but may not group terms.
    def ordered(loops, ir):
        assert len(loops) == 2 and not ir['flags'] & 4, ir
        assert all(b'\xf3\x0f\x59' in loop and b'\xf3\x0f\x58' in loop for loop in loops)

    suite.module('dot', """fn calc(x:vec[f32],w:vec[f32],off:i64,step:i64,n:i64)->f32 {
    var acc=to_f32(0);
    for i in 0..n {acc=acc+x[i]*w[off+i*step];}
    return acc;
}
fn main(off:i64,step:i64,n:i64)->i64 {
    vec x:f32;
    vec w:f32;
    for i in 0..17 {
        vec_push(x,f32_from_bits(0x3f000013+i*971));
        vec_push(w,f32_from_bits(0x3f800011-i*727));
    }
    return f32_bits(calc(x,w,off,step,n));
}""", ordered)
    for off, step in [(0, 1), (16, -1), (0, 2), (16, -2), (5, 0), (-1, 1), (1, MIN), (0, MAX)]:
        for n in (0, 1, 2, 5, 9, 17, 18):
            total = 0
            for i in range(n):
                j = word(off + i*step)
                if i >= 17 or not 0 <= j < 17:
                    total = None
                    break
                total = fp.add(total, fp.product(0x3f000013+i*971, 0x3f800011-j*727))
            suite.compare((off, step, n), None if total is None else [total])


def ieee(suite):
    # Copy/check raw words separately from arithmetic, where the host
    # chooses a quiet NaN payload. All compiler profiles must agree.
    initial = [0, fp.SIGN, 1, fp.SIGN | 1, fp.ONE+1, fp.INF-1, fp.INF,
               fp.SIGN | fp.INF, fp.NAN+5, fp.INF+21, fp.ONE-1, fp.SIGN | fp.ONE]
    data = ''.join(f'vec_push(x,f32_from_bits({v}));' for v in initial)
    source = """fn calc(x:vec[f32],y:mut vec[f32],a:f32)->unit {
    for i in 0..vec_len(x) {y[i]=x[i]*a+y[i];}
}
fn main(bits:i64)->unit {
    vec x:f32;
    vec y:f32;
    """ + data + """
    for i in 0..vec_len(x) {vec_push(y,f32_from_bits(0x80000000));}
    calc(x,y,f32_from_bits(bits));
    for i in 0..vec_len(y) {print(f32_bits(y[i]));}
}"""
    suite.module('ieee', source, grouped)
    for a in initial:
        suite.compare((a,), 'differential')
    suite.module('copy', source.replace('x[i]*a+y[i]', 'x[i]'), scheduled)
    suite.compare((0,), initial)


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


def grouped_literal(loops, ir):
    constant(loops, ir)
    grouped(loops, ir)


def run(folder):
    suite = Suite(folder, None)
    for kind, body in (
            ('axpy', 'y[off+i]=a*x[i]+y[off+i];'),
            ('literal', 'y[off+i]=x[i]*to_f32(2.5);'),
            ('shift', 'y[off+i]=y[i]+a;')):
        suite.module(kind, program(body), grouped_literal if kind == 'literal' else grouped)
        for n in (0, 1, 2, 3, 4, 5, 7, 8, 9, 15, 16, 17, 18, 19, 20):
            for a in (0x80000000, 1, 0x3f800001, 0xc0200000):
                args = (0, n, 0, a)
                suite.compare(args, result(kind, *args))
        for lo, hi, off in [(0, 13, i) for i in range(1, 5)] + [
                (2, 17, -2), (1, 7, -2), (0, 17, 3), (-1, 1, 1),
                (MAX, MIN, 1), (0, 5, MAX), (0, 8, MIN), (MIN, MIN+2, MIN)]:
            args = (lo, hi, off, 0x3f100007)
            suite.compare(args, result(kind, *args))
    conversions(suite)
    intervals(suite)
    ieee(suite)
    suite.reject(program('y[i]=to_f64(x[i]);'))
    suite.reject(program('y[i]=f32_bits(x[i]);'))
    return suite.counts


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with Python assertions enabled')
    with TemporaryDirectory(dir=root/'build', prefix='f32-store-') as tmp:
        counts = run(Path(tmp))
    print(json.dumps(dict(host=host, passed=sum(counts.values()), counts=counts)))
