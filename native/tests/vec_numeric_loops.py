"""Checked numeric vec schedules, interval guards and ordered f64 operations."""
import argparse
from collections import Counter
import json
from pathlib import Path
import random
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, policies, root, suffix

MIN, MAX = -(1 << 63), (1 << 63)-1
TARGETS = ('linux-x64', 'windows-x64')


def word(value):
    return (value-MIN) % (1 << 64) + MIN


def bits(value):
    return struct.unpack('<q', struct.pack('<d', value))[0]


def backedges(body):
    """Extract signed J[L] loops directly from the actual symbol."""
    for i in range(len(body)-5):
        if body[i:i+2] == b'\x0f\x8c':
            start = i+6+int.from_bytes(body[i+2:i+6], 'little', signed=True)
            if 0 <= start < i:
                yield body[start:i+6]


def dot(kind, latch, length=24):
    body = 's=s+a[off+i]*b[i*step+start];'
    loop = 'for i in lo..hi {'+body+'}'
    if latch == 'while':
        loop = 'var i=lo; while i<hi {'+body+'i=i+1;}'
    init = ('0.0', 'to_f64(3*i-7)', 'to_f64(17-2*i)', 'f64_bits(s)') if kind == 'f64' else (
        '0', '(3*i-7)*4294967297', '(17-2*i)*4294967297', 's')
    zero, a, b, result = init
    return f"""fn calc(a:vec[{kind}],b:vec[{kind}],lo:i64,hi:i64,start:i64,step:i64)->i64 {{
    var s={zero};
    let off=0-lo;
    {loop}
    return {result};
}}
fn main(lo:i64,hi:i64,start:i64,step:i64)->i64 {{
    vec a:{kind}; vec b:{kind};
    for i in 0..{length} {{ vec_push(a,{a}); vec_push(b,{b}); }}
    return calc(a,b,lo,hi,start,step);
}}"""


def spans():
    # Extreme indices are valid only after modular multiplication/addition.
    yield from [(0, 24, 0, 1), (0, 1, 0, MIN), (0, 7, 18, -3),
                (0, 0, -1, MAX), (7, -8, MIN, MIN), (0, 24, 23, 0),
                (8, 9, 17, 1 << 61), (-9, 12, 9, 1),
                (MIN, MIN+6, MIN, 1), (MAX-4, MAX, 4-MAX, 1),
                (MIN, MAX, 0, 0), (MIN, MAX, MIN, 1),
                (0, 3, 0, MAX), (0, 3, 0, MIN), (0, 2, 1, MIN),
                (0, 24, 0, -1), (0, 5, 20, 1), (0, 1, -1, 1),
                (0, 25, 0, 0), (0, 28, 0, 1), (1, 4, MAX, MAX)]
    rng = random.Random(137)
    for _ in range(48):
        lo = rng.randrange(-16, 16)
        step = rng.randrange(-4, 5)
        yield lo, lo+rng.randrange(1, 15), rng.randrange(-1, 25)-step*lo, step


def dot_result(kind, lo, hi, start, step, length=24):
    total = 0
    for i in range(lo, hi):
        j = word(i*step+start)
        if i-lo >= length or not 0 <= j < length:
            return None
        value = (3*(i-lo)-7)*(17-2*j)
        total += value if kind == 'f64' else value*4294967297**2
    return [bits(float(total)) if kind == 'f64' else word(total)]


def update(kind):
    # A shift of +1 is a true cross-iteration dependence. All reads of the
    # current iteration precede its write, including when both would trap.
    a, b, factor, result = ('f64_from_bits(x)', 'f64_from_bits(y)', 'f64_from_bits(y)',
                            'f64_bits(v[i])') if kind == 'f64' else ('x+i', 'y-i', 'y', 'v[i]')
    return f"""fn calc(v:mut vec[{kind}],b:vec[{kind}],n:i64,shift:i64,f:{kind})->unit {{
    for i in 0..n {{ v[i+shift]=v[i]+f*b[i]; }}
}}
fn main(n:i64,shift:i64,x:i64,y:i64)->unit {{
    vec v:{kind}; vec b:{kind};
    for i in 0..17 {{ vec_push(v,{a}); vec_push(b,{b}); }}
    calc(v,b,n,shift,{factor});
    for i in 0..17 {{ print({result}); }}
}}"""


def samples():
    yield from [(MAX, MIN), (0, MIN), (MIN, MIN), (MIN, 0), (MIN+1, 1),
                (bits(1.0), bits(-1.0)), (bits(-1.0), bits(1.0+2**-52)),
                (bits(float('-inf')), bits(float('inf'))),
                (0x7ff8000000001234, 0x7ff0000000005678),
                (0x7ff0000000005678, word(0xfff8000000001234))]


def update_result(kind, n, shift, x, y):
    if n > 0 and (shift < 0 or n+shift > 17):
        return None
    if kind == 'i64':
        v = [word(x+i) for i in range(17)]
        for i in range(n):
            v[i+shift] = word(v[i]+y*(y-i))
        return v
    # For NaN inputs the disabled scheduler is the payload/sign oracle.
    return 'differential'


ORDER = """fn calc(a:vec[f64],b:vec[f64],lo:i64,hi:i64,s0:f64)->i64 {
    var s=s0;
    for i in lo..hi { s=s+a[i]*b[i]; }
    return f64_bits(s);
}
fn main(lo:i64,hi:i64,seed:i64)->i64 {
    vec a:f64; vec b:f64;
    vec_push(a,1e16); vec_push(a,1.0); vec_push(a,-1e16); vec_push(a,1.0);
    vec_push(a,-0.0); vec_push(a,1.0000000074505806);
    for i in 0..5 { vec_push(b,1.0); }
    vec_push(b,0.9999999925494194);
    return calc(a,b,lo,hi,f64_from_bits(seed));
}"""

EFFECT = """fn calc(v:mut vec[i64],n:i64)->unit {
    for i in 0..n { v[i]=v[i]+vec_pop(v); }
}
fn main(n:i64)->i64 {
    vec v:i64; for i in 0..7 { vec_push(v,i+1); }
    calc(v,n);
    return v[0];
}"""

FIELD = """struct Pair { i:i64,x:f64 }
fn calc(v:vec[Pair],n:i64)->i64 {
    var s=0.0;
    for i in 0..n { let x=v[i].x; s=s+x; }
    return f64_bits(s);
}
fn main(n:i64)->i64 {
    vec v:Pair;
    for i in 0..8 { vec_push(v,Pair(i+17,to_f64(i))); }
    return calc(v,n);
}"""

MOVING = """fn calc(v:mut vec[i64],w:vec[i64],n:i64)->unit {
    var off=0;
    for i in 0..n { v[i]=v[off+i]+w[i]; off=off+1; }
}
fn main(n:i64)->unit {
    vec v:i64; vec w:i64;
    for i in 0..17 { vec_push(v,i*i); vec_push(w,i); }
    calc(v,w,n);
    for i in 0..17 { print(v[i]); }
}"""


class Suite:
    def __init__(self, work, reference):
        self.counts = Counter()
        self.work = work
        self.compilers = {'candidate': cc, **policies(work, {'plain': ('loop',), 'checked': ('hoist',)})}
        if reference:
            self.compilers['baseline'] = reference.resolve()

    def module(self, name, source, structure=None):
        gy = self.work/(name+'.gy')
        gy.write_bytes(source.encode())
        self.programs = {}
        for label, compiler in self.compilers.items():
            command = [compiler] if label == 'baseline' else [compiler, 'dev']
            for target in TARGETS if label == 'candidate' else (host,):
                out = self.work/(name+'-'+label+'-'+target+suffix)
                opts = ['--target', target]
                assert json.loads(invoke([*command, 'check', gy, '--json', *opts], self.work).stdout)['ok']
                invoke([*command, 'build', gy, '-o', out, *opts], self.work)
                if target == host:
                    self.programs[label] = out
                if label != 'candidate':
                    continue
                info = json.loads(invoke([compiler, 'inspect', gy, '--symbols', *opts], self.work).stdout)
                meta = next(f['machine'] for f in info['functions'] if f['name'] == 'calc')
                span = meta['body']
                body = out.read_bytes()[span['start']:span['end']]
                assert body and (out.read_bytes()[:2] == b'MZ') == (target == 'windows-x64')
                if structure:
                    structure(list(backedges(body)), meta['ir'])
                self.counts['artifacts'] += 1

    def compare(self, args, expected):
        observations = {}
        for label, out in self.programs.items():
            p = subprocess.run([out, *map(str, args)], cwd=self.work, timeout=5, capture_output=True)
            observations[label] = (p.returncode, p.stdout, p.stderr)
        assert len(set(observations.values())) == 1, (args, observations)
        code, stdout, stderr = observations['candidate']
        if expected is None:
            assert code == 2 and stderr.startswith(b'R007 '), (args, observations)
            self.counts['traps'] += 1
        else:
            assert code == 0 and not stderr, (args, observations)
            if expected != 'differential':
                assert list(map(int, stdout.splitlines())) == expected, (args, expected, stdout)
            self.counts['results'] += 1

    def reject(self, source):
        gy = self.work/'invalid.gy'
        gy.write_bytes(source.encode())
        for target in TARGETS:
            output = self.work/'unavailable'
            opts = ['--target', target]
            error = json.loads(invoke([cc, 'dev', 'check', gy, '--json', *opts], self.work, 1).stdout)
            failed = json.loads(invoke([cc, 'dev', 'build', gy, '-o', output, *opts], self.work, 1).stdout)
            assert not output.exists() and error['code'] == failed['code'] and not error['ok']
            self.counts['rejections'] += 1


def ordered(loops, ir):
    assert ir['scheduledLoops'] == 1 and not ir['flags'] & 4, ir
    assert len(loops) == 2, (ir, list(map(len, loops)))
    fast, checked = loops
    for body in (fast, checked):
        assert b'\xf2\x0f\x59' in body and b'\xf2\x0f\x58' in body, body.hex()
    assert b'\x0f\x82' not in fast and b'\x0f\x82' in checked
    assert b'\x0f\xaf' not in fast and len(fast) < len(checked)


def pointwise(loops, ir):
    assert ir['scheduledLoops'] == 1 and ir['flags'] & 4, ir
    assert len(loops) == 2, (ir, list(map(len, loops)))
    fast, checked = loops
    for op in (b'\x0f\x59', b'\x0f\x58'):
        assert b'\x66'+op in fast and b'\xf2'+op in checked
    assert b'\x0f\x82' not in fast and b'\x0f\x82' in checked


def mutable(loops, ir):
    assert not ir['flags'] & 4 and len(loops) == 1, (ir, list(map(len, loops)))


def suite(work, reference):
    tests = Suite(work, reference)
    for kind in ('i64', 'f64'):
        for latch in ('for', 'while'):
            tests.module(kind+latch, dot(kind, latch), ordered if kind == 'f64' else None)
            for args in spans():
                tests.compare(args, dot_result(kind, *args))
        # Exercise both signs and neighboring strides on each side of
        # the sparse-read cost decision. The oracle has no cost model.
        length = 65537
        tests.module(kind+'wide', dot(kind, 'for', length), ordered if kind == 'f64' else None)
        for step in (255, 256, 257, 511, 512, 513, 1024):
            n = 1+(64*4096//8)//step
            for args in [(0, n, 0, step), (0, n+1, 0, step), (0, n+1, n*step, -step),
                         (0, n+1, length-n*step, step), (0, n+1, n*step-1, -step)]:
                tests.compare(args, dot_result(kind, *args, length=length))
        tests.module(kind+'update', update(kind), pointwise if kind == 'f64' else None)
        for x, y in samples():
            for n, shift in [(0, MAX), (-1, MIN), (1, 0), (2, 0), (3, 1), (15, 1),
                             (16, 1), (15, 2), (9, 4), (17, 0), (18, 0), (17, 1), (4, -1)]:
                args = n, shift, x, y
                tests.compare(args, update_result(kind, *args))
    # Non-commutative and non-finite arithmetic on unequal lanes. Also
    # start inside the vector so the packed access can be unaligned.
    formula = update('f64').replace('v[i]+f*b[i]', 'f-v[i]/b[i]').replace(
        'in 0..n', 'in 1..n').replace('f64_from_bits(x)', 'f64_from_bits(x+i)')
    tests.module('ratio', formula)
    for x, y in samples():
        for n, shift in [(1, 1), (4, 0), (10, 1), (17, -1), (16, 1), (17, 0)]:
            tests.compare((n, shift, x, y), 'differential')
    # Identical invariant subexpressions can share a cursor. A different
    # multiplier can create a forward dependence or a distinct trap site.
    for scale in (2, 3):
        edit = update('f64').replace('v[i]+f', 'v[shift*2+i]+f').replace('i+shift', f'shift*{scale}+i')
        tests.module('reuse'+str(scale), edit, pointwise)
        for n, shift in [(0, MIN), (14, 1), (10, 2), (5, 4), (17, 0), (16, 1),
                         (3, MIN), (1, MAX), (1, -1), (2, MIN+1)]:
            expected = 'differential'
            for i in range(n):
                if any(not 0 <= word(shift*t+i) < 17 for t in (2, scale)):
                    expected = None
            tests.compare((n, shift, bits(1.0), bits(2.0)), expected)
    tests.module('field', FIELD)
    for n in (0, 1, 7, 8, 9):
        tests.compare((n,), [bits(float(sum(range(n))))] if n < 9 else None)
    tests.module('vary', MOVING, mutable)
    for n in (0, 1, 8, 9, 10):
        tests.compare((n,), [(2*i)**2+i if i < n else i*i for i in range(17)] if n < 10 else None)
    tests.module('ordered', ORDER, ordered)
    for args, value in [((0, 4, 0), bits(1.0)), ((4, 5, MIN), MIN), ((5, 6, bits(-1.0)), 0),
                        ((1, 1, MIN), MIN), ((1, 0, 0x7ff0000000005678), 0x7ff0000000005678)]:
        tests.compare(args, [value])
    tests.module('effects', EFFECT)
    for n, value in [(0, [1]), (1, [8]), (3, [8]), (4, None)]:
        tests.compare((n,), value)
    tests.reject(update('f64').replace('mut vec', 'vec'))
    tests.reject(update('f64').replace('f*b[i]', '1'))
    return dict(host=host, profiles=list(tests.compilers), **tests.counts)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path)
    with TemporaryDirectory(dir=root/'build') as tmp:
        print(json.dumps(suite(Path(tmp), parser.parse_args().baseline)))
