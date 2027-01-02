"""Check evaluation order, branches and loop-carried binary64 results against Python.

tests/floats.py already covers individual operations, literals and printing.
Here all operands arrive at run time, including raw signaling NaN patterns.
"""
import argparse
import json
import math
from pathlib import Path
from random import Random
import struct
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix, win

SEED = 0xF6407
SIGN = 1 << 63
LENGTHS = (0, 1, 2, 3, 4, 7, 8, 9, 15, 16, 17, 31, 32, 33, 63, 64, 65, 127, 128, 129, 255, 256, 257)
HELPERS = """
fn word(data:[]u8,offset:i64)->i64 {
    var v=0;
    for i in 0..8 { v=v | (data[offset+i] << (8*i)); }
    return v;
}
fn step(a:f64,b:f64,c:f64)->f64 { return a*b+c; }
fn probe(a:i64,b:i64,c:i64,n:i64)->unit {
    let x=f64_from_bits(a);
    let y=f64_from_bits(b);
    let z=f64_from_bits(c);
    print(f64_bits(x));
    print(f64_bits((x+y)+z));
    print(f64_bits(x+(y+z)));
    print(f64_bits(x-(y-z)));
    print(f64_bits(x*y+z));
    let p=x*y;
    print(f64_bits(p+z));
    print(f64_bits((x/y)*z));
    print(f64_bits(sqrt_f64(x*x+y*y)));
    print(f64_bits(to_f64(a)+z));
    print(trunc_i64(step(x,y,z)));
    var flags=0;
    if x==y { flags=flags+1; }
    if x!=y { flags=flags+2; }
    if x<y  { flags=flags+4; }
    if x<=y { flags=flags+8; }
    if x>y  { flags=flags+16; }
    if x>=y { flags=flags+32; }
    print(flags);
    var r=x;
    var acc=-0.0;
    for i in 0..n {
        r=step(r,y,z);
        acc=acc+r;
    }
    print(f64_bits(r));
    print(f64_bits(acc));
    var lanes=[x,y,z,-x,-y,-z,x,y,z];
    for j in 0..n { lanes[j]=lanes[j]*y+z; }
    print(f64_bits(lanes[8]));
    print(f64_bits(array_sum(lanes)));
    print(array_find(lanes,x));
    if array_contains(lanes,y) { print(1); } else { print(0); }
}
fn sweep(data:[]u8,base:i64,n:i64)->unit {
    var x=[0.0;257];
    var y=[0.0;257];
    var z=[0.0;257];
    for i in 0..257 {
        let p=base+24*i;
        x[i]=f64_from_bits(word(data,p));
        y[i]=f64_from_bits(word(data,p+8));
        z[i]=f64_from_bits(word(data,p+16));
    }
    for j in 0..n { x[j]=x[j]*y[j]+z[j]; }
    for j in 0..257 { print(f64_bits(x[j])); }
}
"""
ENTRY = """
fn main()->unit {
    let data=stdin_bytes();
    let count=array_len(data)/24;
    for i in 0..count {
        let p=24*i;
        probe(word(data,p),word(data,p+8),word(data,p+16),i%10);
    }
    if count>=257 {
        let lengths=SWEEP_LENGTHS;
        for j in 0..array_len(lengths) { sweep(data,24*(count-257),lengths[j]); }
    }
}
""".replace('SWEEP_LENGTHS', str(list(LENGTHS)))


def signed(word):
    return (word + SIGN) % (1 << 64) - SIGN


def bits(x):
    return struct.unpack('<q', struct.pack('<d', x))[0]


def value(word):
    return struct.unpack('<d', struct.pack('<q', word))[0]


def cases():
    # A fused multiply-add yields -2**-54 instead of +0.0 here.
    yield (bits(1.0 + 2**-27), bits(1.0 - 2**-27), bits(-1.0))
    for x, y, z in [(2.0**53, 1.0, -2.0**53), (1e300, -1e300, 1.0),
                    (2.0**-1022, 0.5, -2.0**-1023), (5e-324, 0.5, -0.0),
                    (1.5e308, 2.0, -1.5e308), (2.0**63, 1.0, -1024.0)]:
        yield bits(x), bits(y), bits(z)
    for a in [SIGN-1, -SIGN, 2**53-1, 2**53+1, 2**53+3, -(2**53+1)]:
        yield a, bits(1.0), bits(-float(a))
    magnitudes = [0, 1, 2, 3, (1 << 52)-1, 1 << 52, (1 << 52)+1,
                  bits(0.5), bits(1.0)-1, bits(1.0), bits(1.0)+1,
                  bits(float(SIGN))-1, bits(float(SIGN)), bits(sys.float_info.max),
                  bits(math.inf), 0x7ff0000000000001, 0x7ff8deadbeef1234]
    special = [signed(k | s) for k in magnitudes for s in (0, SIGN)]
    for i, a in enumerate(special):
        for j, b in enumerate(special):
            yield a, b, special[(i+3*j) % len(special)]
    rng = Random(SEED)
    for _ in range(512):
        yield tuple(signed(rng.getrandbits(64)) for _ in range(3))
        # Dense cancellation and rounding cases near one, with opposite addends.
        a = bits(1.0) + rng.randint(-2**30, 2**30)
        b = bits(1.0) + rng.randint(-2**30, 2**30)
        yield a, b, bits(-(value(a)*value(b)))


def reference(a, b, c, n):
    x, y, z = map(value, (a, b, c))
    if y != 0.0:
        quotient = x/y
    elif x == 0.0 or math.isnan(x):
        quotient = math.nan
    else:
        quotient = -math.inf if (a ^ b) < 0 else math.inf
    product = x*y
    t = product + z
    cut = 0 if math.isnan(t) else int(min(SIGN-1, max(-SIGN, t)))
    comparisons = (x == y, x != y, x < y, x <= y, x > y, x >= y)
    flags = sum(1 << i for i, test in enumerate(comparisons) if test)
    r, acc = x, -0.0
    lanes = [x, y, z, -x, -y, -z, x, y, z]
    for i in range(n):
        r = r*y + z
        acc += r
        lanes[i] = lanes[i]*y + z
    # Avoid a compensated sum. Gyeol specifies left-to-right from +0.0.
    total = 0.0
    for item in lanes:
        total += item
    return {'raw': a, 'left': (x+y)+z, 'right': x+(y+z), 'sub': x-(y-z),
            'mulAdd': t, 'split': t, 'divMul': quotient*z,
            'length': math.sqrt(x*x+y*y), 'convert': float(a)+z,
            'trunc': cut, 'branch': flags, 'state': r, 'fold': acc,
            'tail': lanes[-1], 'arraySum': total,
            'first': next((i for i, item in enumerate(lanes) if item == x), -1),
            'contains': int(any(item == y for item in lanes))}


def expectations(rows):
    for i, triple in enumerate(rows):
        n = i % 10
        for field, want in reference(*triple, n).items():
            yield i, n, field, want
    # Every lane past the runtime bound must retain its exact input bits.
    if len(rows) >= 257:
        for n in LENGTHS:
            for lane, (a, b, c) in enumerate(rows[-257:]):
                want = value(a)*value(b)+value(c) if lane < n else a
                yield len(rows)-257+lane, n, f'lane[{lane}]', want


def verify(rows, output):
    lines = iter(output.splitlines())
    checks = nan_results = 0
    for i, n, field, want in expectations(rows):
        line = next(lines, None)
        if line is None:
            raise AssertionError(('missing output', i, field))
        got = int(line)
        if isinstance(want, int):
            ok = got == want
        elif math.isnan(want):
            ok = math.isnan(value(got))
            nan_results += 1
        else:
            ok = got == bits(want)
        if not ok:
            expected = want if isinstance(want, int) else bits(want)
            raise AssertionError(dict(case=i, inputBits=rows[i], iterations=n, field=field,
                                      expected=expected, actual=got))
        checks += 1
    if next(lines, None) is not None:
        raise AssertionError('extra output')
    return dict(observationsPerEntryPoint=checks, triples=len(rows), nanClassChecks=nan_results,
                loopLengths=len(LENGTHS) if len(rows) >= 257 else 0, seed=SEED)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--compiler', type=Path, default=cc)
    args = cli.parse_args()
    compiler = args.compiler.resolve()
    rows = list(cases())
    raw = b''.join(struct.pack('<qqq', *row) for row in rows)
    with TemporaryDirectory(dir=root/'build', prefix='f64-eq-') as tmp:
        work = Path(tmp)
        src, exe = work/'probe.gy', work/('probe'+suffix)
        src.write_bytes((HELPERS + ENTRY).encode('ascii'))
        check = json.loads(invoke([compiler, 'dev', 'check', src, '--json'], work).stdout)
        if not check.get('ok'):
            raise AssertionError(check)
        invoke([compiler, 'dev', 'build', src, '-o', exe], work)
        helpers, entry = work/'helpers.gy', work/'entry.gy'
        helpers.write_bytes(HELPERS.encode('ascii'))
        entry.write_bytes(ENTRY.encode('ascii'))
        merged = work/('merged'+suffix)
        invoke([compiler, 'dev', 'build-many', '-o', merged, helpers, entry], work)
        commands = {'build': [exe], 'build-many': [merged]}
        if win:  # Only the Windows host provides the run command.
            commands['run'] = [compiler, 'dev', 'run', src]
        # Validate independently so different arithmetic NaN payloads are legal.
        results = None
        for name, command in commands.items():
            try:
                counts = verify(rows, invoke(command, work, raw=raw).stdout)
                if results is not None and counts != results:
                    raise AssertionError((counts, results))
                results = counts
            except AssertionError as exc:
                raise AssertionError((name, *exc.args)) from exc
    print(json.dumps(dict(host=host, passed=len(commands), entryPoints=list(commands), **results)))


if __name__ == '__main__':
    main()
