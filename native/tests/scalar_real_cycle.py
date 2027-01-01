"""Check typed recursion and IEEE comparison guards on both scalar targets."""
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scalar_expand import Expansion, sample
from spec_auto import TARGETS
from variants import host, invoke, root


def bits(width, x):
    return int.from_bytes(struct.pack('<f' if width == 32 else '<d', x),
                          'little', signed=width == 64)


class RealCycle(Expansion):
    def run(self, src, target, expected):
        files = self.compile(src, target)
        rows = self.replay(files, manifest=True, version=6)['exports']
        for row in json.loads(files['proof'].read_bytes())['exports']:
            assert row['proof']['calls'] == row['proof']['branches'] == 0
            start, raw = row['offset'], bytes.fromhex(row['hex'])
            assert raw == files['object'].read_bytes()[start:start+len(raw)]
            assert raw in files['build'].read_bytes()
            self.counts['leafCompared'] += 1
        if target == host:
            for x, y in expected:
                result = invoke([files['build'], str(x)], self.work)
                assert int(result.stdout) == y, (src, x, result.stdout, y)
                self.counts['executed'] += 1
        return rows

    def demo(self, target, width):
        src = sample('scalar_real_cycle').replace('f64', f'f{width}')
        rows = self.run(src, target, ((x, x) for x in range(5)))
        assert [row['cases'] for row in rows] == [5, 4]
        broken = src.replace('walk(x - unit) + unit', 'walk(x - unit) - unit')
        issue = self.compile(broken, target, reason='spec_mismatch')['failure']
        assert issue['inputs'] == [2] and issue['expected'] == 2 and issue['actual'] != 2
        if target == host:
            self.refused(src.replace('0 3', '0 2'), 'S350')
            self.refused(src.replace('step(x - unit)', 'step(x)'), 'S350')

    def descend(self, width, value, halve=False):
        ty = f'f{width}'
        lo = bits(width, value)
        one = bits(width, 1. if value >= 0 else -1.)
        cmp = '<' if value >= 0 else '>'
        op, reverse, k = ('/', '*', bits(width, 2.)) if halve else ('-', '+', one)
        # Independent oracle: each operation is exact on these dyadic inputs.
        src = f"""
@spec {{range0:{lo} {lo+16} result:x0}}
fn restore(x:{ty})->{ty} {{return down(x);}}
fn down(x:{ty})->{ty} {{
    if x {cmp} {ty}_from_bits({one}) {{return x;}}
    let unit = {ty}_from_bits({k});
    return down(x {op} unit) {reverse} unit;
}}
fn main(n:i64)->i64 {{return {ty}_bits(restore({ty}_from_bits(n)));}}
"""
        self.run(src, host, ((x, x) for x in range(lo, lo+17)))
        if not halve and value > 0:
            self.refused(src.replace('down(x - unit)', 'down(x)'), 'S350')

    def compare(self, width):
        ty = f'f{width}'
        inf = bits(width, float('inf'))
        zero = bits(width, -0.)
        for lo, hi, op, y, spec in [
            (inf-1, inf+1, '!=', 'x', f'max(0,sub(x0,{inf}))'),
            (zero, zero+1, '==', f'{ty}_from_bits(0)', f'sub({zero+1},x0)'),
            (inf-1, inf+1, '>=', f'{ty}_from_bits({inf})',
             f'sub(1,max(sub(x0,{inf}),sub({inf},x0)))')
        ]:
            src = f"""
@spec {{range0:{lo} {hi} result:{spec}}}
fn matches(x:{ty})->{ty} {{
    if x {op} {y} {{return {ty}_from_bits(1);}}
    return {ty}_from_bits(0);
}}
fn main(n:i64)->i64 {{return {ty}_bits(matches({ty}_from_bits(n)));}}
"""
            wanted = {'!=': inf+1, '==': zero, '>=': inf}[op]
            self.run(src, host, ((x, int(x == wanted)) for x in range(lo, hi+1)))

    def chain(self):
        # Outlast the nested parser frame budget on the first pass
        # around the cycle. The only test sits on the closing edge.
        size = 120
        peers = ''.join(f'fn via{i}(n:i64)->i64 {{return via{i+1}(n);}}\n'
                        for i in range(size))
        src = ('@spec {range0:0 4 result:x0}\n'
               'fn count(n:i64)->i64 {return via0(n);}\n'
               f'{peers}fn via{size}(n:i64)->i64 '
               '{if n==0 {return 0;} return via0(n-1)+1;}\n'
               'fn main(n:i64)->i64 {return count(n);}')
        files = self.compile(src, host)
        self.replay(files)
        for n in range(5):
            assert int(invoke([files['build'], str(n)], self.work).stdout) == n
            self.counts['executed'] += 1
        pending = src.replace(peers, peers.replace('(n);', '(n)+1;'))
        pending = pending.replace('result:x0', f'result:add(mul(add(x0,1),{size}),x0)')
        files = self.compile(pending, host)
        self.replay(files)
        for n in range(5):
            expected = size*(n+1)+n
            assert int(invoke([files['build'], str(n)], self.work).stdout) == expected
            self.counts['executed'] += 1
        self.refused(src.replace('n-1', 'n'), 'S350')
        self.refused(src.replace('if n==0 {return 0;}', ''), 'S350')

    def mixed(self, target):
        src = """
@spec {range0:0 20 result:f64mul(f64mul(x0,4611686018427387904),4611686018427387904)}
fn apply(x:f64)->f64 { return grow(2,x); }
fn grow(n:i64,x:f64)->f64 {
    if n == 0 { return x; }
    return f64_from_bits(peer(x*2.0,n-1));
}
fn peer(x:f64,n:i64)->i64 {
    if n == 0 { return f64_bits(x); }
    return f64_bits(grow(n-1,x*2.0));
}
fn main(n:i64)->i64 {return f64_bits(apply(f64_from_bits(n)));}
"""
        self.run(src, target, ((x, 4*x) for x in range(21)))


if __name__ == '__main__':
    with TemporaryDirectory(dir=root/'build', prefix='realcycle-') as directory:
        test = RealCycle(Path(directory))
        test.chain()
        for platform in TARGETS:
            for w in (32, 64):
                test.demo(platform, w)
            test.mixed(platform)
        for w in (32, 64):
            test.descend(w, 56.5)
            test.descend(w, -56.5)
            test.descend(w, 7777.5, True)
            test.compare(w)
        print(json.dumps(dict(ok=True, passed=sum(test.counts.values()), **test.counts)))
