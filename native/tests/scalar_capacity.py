"""Cross scalar inline storage and verify high-pressure leaves from bytes."""
from copy import deepcopy
from itertools import product
import json
from math import prod
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_auto import Suite, TARGETS, unary
from variants import cc, host, invoke, root, suffix


def pressure(count):
    # Every term survives the sum to feed the product. In the larger case
    # even the complete register pool cannot retain all intermediate words.
    def fold(op):
        expr = 'add(mul(x0,2),x1)'
        for i in range(1, count):
            expr = f'{op}({expr},add(mul(x0,{i+2}),x1))'
        return expr

    terms = [f't{i}' for i in range(count)]
    body = ''.join(f'let {t}=x*{i+2}+y;\n' for i, t in enumerate(terms))
    return (f"@spec {{ range0:-1 1 range1:0 2 result:sub({fold('add')},{fold('mul')}) }}\n"
            f"fn combine(x:i64,y:i64)->i64 {{\n{body}"
            f"return {'+'.join(terms)}-{'*'.join(terms)}; }}\n"
            "fn main(x:i64,y:i64)->i64 {return combine(x,y);}\n")


class Capacity(Suite):
    def automatic_allowance(self):
        # The concrete schedule costs more per tuple than the old fixed
        # pool can pay for one sweep. Use the public policy as the baseline.
        policy = json.loads(invoke([cc, 'capabilities', '--json'], self.work).stdout)['machine']['scalarChecks']
        floor, ticks = policy['workUnits'], policy['workUnitSize']
        term, body = 'x0', 'x'
        for k in range(1, floor+1):
            term = f'add({term},{k})'
            body += f'+{k}'
        src = (f'@spec {{range0:0 {ticks-1} proof:exhaustive result:{term}}}\n'
               f'fn fold(x:i64)->i64{{return {body};}}')
        files = self.compile(src, host, ('proof', 'object'))
        row, = self.replay(files)['exports']
        assert row['cases'] == ticks and row['arithmetic'] == 'exhaustive'
        err = self.cmd([self.checker, files['proof'].name, '--work', str(floor)], 2)
        assert err['reason'] == 'spec_budget' and err['limit'] < ticks
        self.counts['replayRefused'] += 1
        self.compile(src.replace('proof:', f'work:{floor} proof:'), host, ('proof',), 'spec_budget')
        wrong = src.replace('return x+', 'return 1+x+')
        failure = self.compile(wrong, host, ('proof',), 'spec_mismatch')['failure']
        assert failure['inputs'] == [0] and failure['actual'] == 1+failure['expected']

    def long_graph(self, target):
        src = (root/'examples/scalar_capacity.gy').read_text('ascii')
        files = self.compile(src, target)
        row, = json.loads(files['proof'].read_bytes())['exports']
        code = bytes.fromhex(row['hex'])
        assert row['proof']['instructions'] > 4096
        assert code in files['build'].read_bytes()
        assert self.replay(files)['exports'][0]['grid'] == [2]
        if target == host:
            assert int(invoke([files['build'], '-123'], self.work).stdout) == -615000
            self.counts['executed'] += 1
        failure = self.compile(src.replace('mul(x0,5000)', 'mul(x0,4999)'), target,
                               reason='spec_mismatch')['failure']
        x, = failure['inputs']
        assert (failure['actual'], failure['expected']) == (x*5000, x*4999)

    def budgets(self):
        # A wide bit proof needs scratch beyond the last live node, even
        # when the host's compact instruction arena ends much earlier.
        bits = unary('x0', 'var n=x; for i in 0..5000 {n=n^1;} return n;')
        files = self.compile(bits, host, ('proof', 'object'))
        assert self.replay(files)['exports'][0]['arithmetic'] == 'bitvector'
        # The final leaf is tiny. Expansion exceeds the default allowance.
        folded = unary('add(x0,70000)', 'var n=0;for i in 0..70000 {n=n+1;}return n+x;', 0, 2)
        folded = folded.replace('proof:auto', 'work:4 proof:auto')
        files = self.compile(folded, host, ('proof', 'object'))
        self.replay(files)
        unit = self.work/'tight.gy'
        unit.write_text(folded.replace('work:4', 'work:1'), encoding='ascii')
        for verb in ('proof', 'object', 'header', 'build'):
            # A native build validates the output suffix before expanding
            # the leaf. Use the host's executable suffix for that command.
            out = self.work/('absent'+(suffix if verb == 'build' else '.'+verb))
            result = self.cmd([cc, verb, unit, '-o', out], 1)
            assert result['code'] == 'S359' and not out.exists(), (verb, result)
            self.counts['refused'] += 1

    def deep_diagram(self):
        # Add one decision at the front at a time. The final mask reaches
        # the deepest rank. Neither Boolean engine may recurse on the host
        # stack, or confuse an entry moved by an intervening hash split.
        n = 4096
        args = ','.join(f'a{i}:i64' for i in range(n))
        ranges = ' '.join(f'range{i}:0 1' for i in range(n))
        expr = '|'.join(f'a{i}' for i in reversed(range(n)))
        src = (f'@spec {{{ranges} proof:auto result:x{n-1}}}\n'
               f'fn reduce({args})->i64 {{return ({expr}) & a{n-1};}}\n')
        files = self.compile(src, host, ('proof', 'object'))
        assert self.replay(files)['exports'][0]['arithmetic'] == 'bitvector'
        wrong = src.replace(f'& a{n-1}', f'& a{n-2}')
        failure = self.compile(wrong, host, ('object',), reason='spec_mismatch')['failure']
        assert failure['inputs'][-2:] == [failure['actual'], failure['expected']]
        altered = json.loads(files['proof'].read_bytes())
        altered['exports'][0]['spec']['result'] = f'x{n-2}'
        replay = self.replay(files, altered=altered, reason='spec_mismatch')
        assert replay['inputs'][-2:] == [replay['expected'], replay['actual']]
        tight = src.replace('proof:auto', 'work:1 proof:auto')
        self.compile(tight, host, ('proof',), reason='spec_budget')

    def fused_retention(self, target):
        # Multiplication by one is exact. Each sum is a small integral
        # multiple of the minimum subnormal, so cancellation yields +0.
        # Both precisions need XMM0..2 while whole words remain saved.
        for ty, one in [('f32', 1065353216), ('f64', 4607182418800017408)]:
            terms = [f't{i}' for i in range(12)]
            source = (f'@spec {{range0:0 4 result:0}}\nfn cancel(x:{ty})->{ty} {{\n'
                      f'let one={ty}_from_bits({one});\n')
            source += ''.join(f'let {v}=x+{ty}_from_bits({i+1});\n' for i, v in enumerate(terms))
            total = terms[0]
            for v in terms[1:]:
                total = f'fma(one,{v},{total})'
            source += f"return {total}-({'+'.join(reversed(terms))});}}\n"
            source += f'fn main()->i64 {{return {ty}_bits(cancel({ty}_from_bits(1)));}}\n'
            files = self.compile(source, target)
            row, = json.loads(files['proof'].read_bytes())['exports']
            code = bytes.fromhex(row['hex'])
            assert code in files['build'].read_bytes()
            assert any(code[i] == 0x66 and code[i+1] in (0x48, 0x49) and
                       code[i+2:i+4] == b'\x0f\x6e' and code[i+4] >= 0xd8 for i in range(len(code)-4))
            assert self.replay(files)['exports'][0]['cases'] == 5
            wrong = source.replace('result:0', 'result:1')
            self.compile(wrong, target, ('proof', 'object'), reason='spec_mismatch')

    def retention(self, target, count):
        src = pressure(count)
        files = self.compile(src, target)
        doc = json.loads(files['proof'].read_bytes())
        row, = doc['exports']
        cost = row['proof']
        assert cost['spills'] == cost['stackBytes'] == cost['branches'] == cost['calls'] == 0
        code = bytes.fromhex(row['hex'])
        assert code in files['build'].read_bytes()
        assert self.replay(files)['exports'][0]['cases'] == 9
        if target == host:
            for x, y in product(range(-1, 2), range(3)):
                terms = [x*(i+2)+y for i in range(count)]
                got = int(invoke([files['build'], str(x), str(y)], self.work).stdout)
                assert got == sum(terms)-prod(terms), (x, y, got)
                self.counts['executed'] += 1
        # Force a wrong reference without changing emission or layout.
        wrong = src.replace('result:sub(', 'result:add(')
        self.compile(wrong, target, reason='spec_mismatch')
        tight = src.replace('fn combine', '@machine_contract {target:x86_64 max_bytes:64}\nfn combine')
        self.compile(tight, target, reason='max_bytes')
        if count == 11:
            # Alter the first save into an undefined restore, a MOVD,
            # a nonvolatile register read, or a memory access.
            i = code.index(b'\x66')
            assert code[i+2:i+4] == b'\x0f\x6e' and code[i+4] >= 0xd8
            for offset, value in [(3, 0x7e), (1, 0x41), (4, 0xdb), (4, 0x18)]:
                bad = deepcopy(doc)
                raw = bytearray(code)
                raw[i+1] = 0x48
                raw[i+offset] = value
                bad['exports'][0]['hex'] = raw.hex()
                path = self.work/'tampered.json'
                path.write_text(json.dumps(bad), encoding='ascii')
                assert self.cmd([self.checker, path.name], 1)['reason'] == 'invalid_leaf'
                self.counts['replayRefused'] += 1


if __name__ == '__main__':
    with TemporaryDirectory(dir=root/'build', prefix='scalar-capacity-') as directory:
        suite = Capacity(Path(directory))
        suite.budgets()
        suite.automatic_allowance()
        suite.deep_diagram()
        for target in TARGETS:
            suite.long_graph(target)
            suite.fused_retention(target)
            for n in (11, 16):
                suite.retention(target, n)
        print(json.dumps(dict(ok=True, passed=sum(suite.counts.values()), **suite.counts)))
