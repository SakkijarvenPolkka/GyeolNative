"""Compare runtime loop bounds and recursive leaves against exact integer sums."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scalar_expand import Expansion, sample
from spec_auto import LOW, HIGH, TARGETS
from variants import host, invoke, root


def unit(body, ref='x0', lo=0, hi=12):
    return (f'@spec {{range0:{lo} {hi} result:{ref}}}\n'
            f'fn test(x:i64)->i64 {{{body}}}\n'
            'fn main(n:i64)->i64 {return test(n);}\n')


class Flow(Expansion):
    def demo(self, target):
        src = sample('scalar_flow')
        files = self.compile(src, target)
        rows = json.loads(files['proof'].read_bytes())['exports']
        assert [r['symbol'] for r in rows] == ['sumFor','sumWhile','sumRecursive']
        report = self.replay(files, manifest=True, version=1)
        assert [r['cases'] for r in report['exports']] == [25]*3
        for row in rows:
            assert row['proof']['calls'] == row['proof']['branches'] == 0
            offset, raw = row['offset'], bytes.fromhex(row['hex'])
            assert raw == files['object'].read_bytes()[offset:offset+len(raw)]
            assert raw in files['build'].read_bytes()
            self.counts['leafCompared'] += 1
        if target == host:
            for x in range(25):
                data = invoke([files['build'],str(x)], self.work).stdout
                assert list(map(int,data.split())) == [x*(x+1)//2]*3
                self.counts['executed'] += 3
            for x in (-1,25):
                assert invoke([files['build'],str(x)], self.work, 2).stderr.startswith(b'R008 ')
                self.counts['guarded'] += 1
        for old,new,witness in [('1..n+1','1..n',1),('i > 0','i > 1',1),
                                ('return 0;', 'return 1;',0)]:
            f = self.compile(src.replace(old,new),target,reason='spec_mismatch')['failure']
            assert f['inputs']==[witness] and f['actual']!=f['expected'], f

    def boundary(self):
        # Bounds are evaluated once. Zero trips, nested loops, last i64
        # endpoints and duplicate local spellings in other frames all matter.
        cases = [
            unit('var z=0; for i in x..5 {z=z+1;} return z;', 'max(0,sub(5,x0))', -4,9),
            unit('var n=x;var z=0;for i in 0..n {n=0;z=z+1;}return z;'),
            unit('var i=x;var y=0;while (i!=0) {y=y+1;i=i-1;}return y;'),
            unit('var z=0;for i in 0..x {for j in 0..i {z=z+1;}}return z;',
                 'div(mul(x0,sub(x0,1)),2)'),
            unit(f'var z=0;for i in x..{HIGH} {{z=z+1;}}return z;',f'sub({HIGH},x0)',HIGH-5,HIGH),
            unit('if x<3 {return x;} return 2+test(x-2);'),
            unit('if x>0 {return test(x-1)+1;}return 0;', 'max(x0,0)',-4,10),
            'fn helper(x:i64)->i64 {if x==0 {return 0;} return 1+helper(x-1);}\n'
                +unit('return helper(x);')]
        for text in cases:
            self.replay(self.compile(text,host,('proof','object')))
        # The iteration bound is derived from the mask even when x spans
        # all 64 bits. No enumeration of the declared box would be feasible.
        src = unit('var y=0;while y < (x&7) {y=y+1;}return y;', 'band(x0,7)',LOW,HIGH)
        files = self.compile(src,host)
        assert self.replay(files)['exports'][0]['arithmetic']=='bitvector'
        for n in (LOW,LOW+3,-1,0,1,6,7,HIGH):
            assert int(invoke([files['build'],str(n)], self.work).stdout)==n&7
            self.counts['executed'] += 1
        # A long dependency chain must not consume the host call stack.
        src = unit('if x==0 {return 0;}return x+test(x-1);',
                   'div(mul(x0,add(x0,1)),2)',0,208)
        files = self.compile(src,host,('proof','object','build'))
        assert self.replay(files)['exports'][0]['cases']==209
        assert int(invoke([files['build'],'208'],self.work).stdout)==208*209//2
        self.counts['executed'] += 1

    def refusals(self):
        for text,code in [
            (unit('if x==0 {return 0;}return test(x);'),'S350'),
            (unit('if x==0 {return 0;}return test(x-2);'),'S350'),
            (unit('if x==0 {return 0;}return test(missing);','0',0,0),'S303'),
            (unit('var i=x;while i>0 {i=i+1;}return i;'),'S359'),
            (unit('while x==1 {} return x;'),'S359'),
            (unit('var i=x;while i>=0 {i=i+1;}return i;','x0',HIGH,HIGH),'S359'),
            (unit('while x<0 {let y=x/0;}return x;'),'S350'),
            (unit('for i in 0..x {return x;}return x;'),'S350'),
            (unit('var y=0;for i in 0..x {y=y+1;}return y;').replace(
             'result:', 'proof:poly result:'),'S350')]:
            self.refused(text,code)


if __name__ == '__main__':
    with TemporaryDirectory(dir=root/'build',prefix='flow-') as d:
        test=Flow(Path(d))
        for platform in TARGETS:
            test.demo(platform)
        test.boundary()
        test.refusals()
        print(json.dumps(dict(ok=True,passed=sum(test.counts.values()),**test.counts)))
