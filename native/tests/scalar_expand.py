"""Check exact expansion, resource admission and leaf bytes on both targets."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_auto import Suite, TARGETS, LOW, HIGH, unary
from variants import cc, host, invoke, root, suffix


def sample(name):
    return (root / 'examples' / (name+'.gy')).read_text('ascii')


class Expansion(Suite):
    def refused(self, text, code):
        path = self.work/'bad.gy'
        path.write_text(text, 'ascii')
        for mode in ('check', 'proof', 'object', 'header', 'build'):
            out = self.work/('absent'+suffix)
            args = ['--json'] if mode == 'check' else ['-o', out]
            doc = self.cmd([cc, 'dev', mode, path, *args], 1)
            assert doc['code'] == code and not out.exists(), (text[:160], doc)
            self.counts['refused'] += 1

    def examples(self, target):
        demo = sample('scalar_expand')
        files = self.compile(demo, target)
        row, = json.loads(files['proof'].read_bytes())['exports']
        assert row['spec']['grid'] == [2] and row['arithmetic'] == 'polynomial'
        assert row['proof']['calls'] == row['proof']['branches'] == 0
        assert bytes.fromhex(row['hex']) in files['build'].read_bytes()
        self.replay(files)
        if target == host:
            assert int(invoke([files['build']], self.work).stdout) == 40
        broken = demo.replace('return x + y;', 'return x + y + 1;')
        issue = self.compile(broken, target, reason='spec_mismatch')['failure']
        x, = issue['inputs']
        assert issue['expected'] == x*5+10 and issue['actual'] == x*5+20
        files = self.compile(sample('spec_float_bits'), target)
        rows = self.replay(files, manifest=True)['exports']
        assert [row['arithmetic'] for row in rows] == ['bitvector']*2
        if target == host:
            # Signed zeros, subnormals, infinities and NaN payloads.
            for a,b in [(LOW,1<<31),(LOW+1,(1<<31)+1),(-(1<<52),0xff800000),
                        (-1,0xffc00003),(HIGH,0x7f800001)]:
                got = invoke([files['build'],str(a),str(b)], self.work).stdout.split()
                assert list(map(int,got)) == [a & HIGH, b & 0x7fffffff]
                self.counts['bitPatterns'] += 1

    def cache(self):
        src, cache = self.work/'cache.gy', self.work/'cache'
        demo = sample('scalar_expand')
        src.write_text(demo, 'ascii')
        for label in ('written', 'hit', 'rejected'):
            dest = self.work/(label+suffix)
            args = [cc,'dev','build',src,'--incremental',cache,'-o',dest]
            if label == 'rejected':
                snapshot = cache.read_bytes()
                src.write_text(demo.replace('x + y','x - y'), 'ascii')
                assert self.cmd(args,1)['contractFailure']['reason']=='spec_mismatch'
                assert cache.read_bytes() == snapshot and not dest.exists()
            else:
                assert self.cmd(args)['incremental']['cache']==label
                assert int(invoke([dest],self.work).stdout) == 40
            self.counts['cacheChecked'] += 1

    def scope(self):
        demo = sample('scalar_expand')
        for old,new,code in [
            ('x + y','blend(x,y)','S350'), ('x + y','x / y','S350'),
            ('0..COUNT','x..COUNT','S359'), ('0..COUNT',f'{LOW}..{HIGH}','S359'),
            ('0..COUNT','1..999999999','S359'),
            ('0..COUNT','0..0','S324'), ('let n = blend(x,i);','let n = blend(x,y);','S324'),
            ('y = blend(y,n);','return n;','S350'),
            ('var y','let y','S304'), ('x + y','x + hidden','S303')]:
            self.refused(demo.replace(old,new),code)
        # A zero-trip body is checked, but its updates do not escape.
        head = 'fn inc(x:i64)->i64 {let y=x+1;return y;}\n'
        inner = ('var y=x;for i in -1..2 {for j in 2..4 {y=inc(inc(y))+i+j;}}'
                 'for i in 5..2 {y=1000;} return y;')
        text = head + unary('add(x0,27)',inner,-100000,100000)
        files = self.compile(text,host)
        self.replay(files)
        assert int(invoke([files['build']], self.work).stdout) == 27
        self.refused(text.replace('y=1000;', 'y=x/0;'),'S350')
        self.refused(text.replace('let y=x+1;', 'let y=i+1;'),'S303')
        self.refused(text.replace('inc(inc(y))', 'inc(inc(y),x)'), 'S307')

        # The same formal and local names occur at all three call depths.
        # Direct reads and duplicate checks must both see the restored slot.
        helper = 'fn middle(x:i64)->i64{let y=x+2;let z=inc(y);return z+y+x;}\n'
        body = 'let y=x+3;let z=middle(y);return z+y+x;'
        nested = head + helper + unary('add(mul(x0,5),17)',body,-50,50)
        files = self.compile(nested,host)
        self.replay(files)
        assert int(invoke([files['build']], self.work).stdout) == 17
        self.refused(nested.replace('middle(y);','middle(y);let y=0;'),'S302')
        self.refused(nested.replace('middle(y);','middle(y);let x=0;'),'S302')

    def width(self):
        # A graph longer than the old 256 verification and 512 IR slots.
        n = 640
        src = unary(f'mul(x0,{n})',f'var z=0; for i in 0..{n} {{z=z+x;}} return z;',-500000,500000)
        files = self.compile(src,host)
        assert self.replay(files)['exports'][0]['cases'] == 2
        def tree(depth):
            if not depth: return 'x0'
            part=tree(depth-1)
            return f'add({part},{part})'
        # Cross the old term count, call depth and 16-bit token span.
        # Verify the exact claim against object, independent replay and manifest.
        for formula,body in [(tree(k),f'return x*{2**k};') for k in (7, 9)] + [
                ('add(0,'*k+'x0'+')'*k,'return x;') for k in (48, 49, 16385)]:
            src = unary(formula,body,-100000,100000)
            files = self.compile(src,host,('proof','object'))
            self.replay(files,manifest=True,version=4)
            result = json.loads(files['proof'].read_bytes())['exports'][0]['spec']['result']
            assert result == formula
            wrong = src.replace(formula,'add(1,'+formula+')')
            self.compile(wrong,host,('proof',),reason='spec_mismatch')
            self.refused(src.replace(formula,formula[:-1]),'S357')
        # Logical slots must not overlap the following declaration.
        parts = []
        for i,wide in enumerate((98765432101, -76543210123)):
            k = 1024+i
            expr = 'add(0,'*k+f'add(x0,{wide})'+')'*k
            src = unary(expr,f'return x+({wide});',-9,9)
            parts.append(src.split('fn main')[0].replace('evaluate',f'term{i}'))
        files = self.compile(''.join(parts),host,('proof','object'))
        self.replay(files,manifest=True,version=4)
        base = unary('x0','return x;',0,65536)
        for work in ('0', '-1', str(HIGH//65536+1), '1 work:2'):
            self.refused(base.replace('proof:auto',f'work:{work} proof:auto'),'S357')
        limited = base.replace('proof:auto','work:2 proof:exhaustive')
        assert self.compile(limited,host,reason='spec_budget')['failure']['limit']==65536
        files = self.compile(limited.replace('work:2','work:3'),host)
        assert self.replay(files)['exports'][0]['cases']==65537
        self.compile(base.replace('proof:auto','proof:exhaustive').replace('0 65536',f'{LOW} {HIGH}'),
                     host,reason='spec_budget')
        # An allowance belongs to one export. Its neighbour gets no credit.
        first = base.split('fn main')[0].replace('evaluate','other').replace('proof:auto','work:400')
        self.compile(first+limited,host,reason='spec_budget')

    def leaves(self):
        # xor eax,eax is two bytes. The final RET adds one.
        def source(n):
            return ('@machine_contract {target:x86_64 max_bytes:131072 max_stack:0 allow_calls:false}\n'
                    'fn large(a:i64,b:i64)->i64 {asm u32 {'+'xor eax,eax; '*n+
                    'ret;}}fn main()->i64{return large(1,2);}')
        text = source(65535)
        for target in TARGETS:
            files = self.compile(text,target)
            row, = json.loads(files['proof'].read_bytes())['exports']
            assert row['proof']['instructions']==65536 and row['proof']['bytes']==131071
            raw = bytes.fromhex(row['hex'])
            assert raw == bytes.fromhex('31c0')*65535 + b'\xc3'
            assert raw in files['object'].read_bytes() and raw in files['build'].read_bytes()
            short = source(32768).replace('max_bytes:131072','max_bytes:65536')
            err = self.compile(short,target,reason='max_bytes')['failure']
            assert err['actual']==65537 and err['limit']==65536
            larger = source(65536)
            err = self.compile(larger,target,reason='max_bytes')['failure']
            assert err['actual']==131073 and err['limit']==131072
            files = self.compile(larger.replace('max_bytes:131072','max_bytes:131073'),target)
            row, = json.loads(files['proof'].read_bytes())['exports']
            assert row['proof']['bytes']==131073


if __name__ == '__main__':
    with TemporaryDirectory(dir=root/'build',prefix='expand-') as temp:
        suite=Expansion(Path(temp))
        for platform in TARGETS:
            suite.examples(platform)
        suite.cache()
        suite.scope()
        suite.width()
        suite.leaves()
        print(json.dumps(dict(ok=True,passed=sum(suite.counts.values()),**suite.counts)))
