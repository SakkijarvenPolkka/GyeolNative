"""Check guarded call cycles, each callee's input domain and replayed leaves."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scalar_expand import Expansion, sample
from spec_auto import TARGETS
from variants import cc, host, invoke, root, suffix


def wrap(peers, body='return first(n);', high=12):
    return (f'@spec {{range0:0 {high} result:x0}}\n'
            f'fn count(n:i64)->i64 {{{body}}}\n'
            f'{peers}\nfn main(n:i64)->i64 {{return count(n);}}\n')


class Mutual(Expansion):
    def demo(self, target):
        src = sample('scalar_mutual')
        files = self.compile(src, target)
        rows = json.loads(files['proof'].read_bytes())['exports']
        assert [r['symbol'] for r in rows] == ['odd', 'even']
        report = self.replay(files, manifest=True, version=1)
        assert [r['cases'] for r in report['exports']] == [25, 24]
        for row in rows:
            assert row['proof']['calls'] == row['proof']['branches'] == 0
            start, raw = row['offset'], bytes.fromhex(row['hex'])
            assert raw == files['object'].read_bytes()[start:start+len(raw)]
            assert raw in files['build'].read_bytes()
            self.counts['leafCompared'] += 1
        if target == host:
            for n in range(24):
                out = invoke([files['build'], str(n)], self.work).stdout
                assert list(map(int, out.split())) == [n & 1, 1-(n & 1)]
                self.counts['executed'] += 2
            for n in (-1, 24):
                p = invoke([files['build'], str(n)], self.work, 2)
                assert p.stderr.startswith(b'R008 ')
                self.counts['guarded'] += 1
        # Changing the second body must be visible in the first leaf.
        bad = src.replace('return 1;', 'return 0;')
        f = self.compile(bad, target, reason='spec_mismatch')['failure']
        assert f['inputs'] == [1] and f['actual'] == 0 and f['expected'] == 1, f

    def paths(self):
        # The only guard can be anywhere along a cycle. The closing edge
        # can refer to an earlier ordinary frame with a different arity.
        three = ('fn first(n:i64)->i64 {return middle(n,1);}\n'
                 'fn middle(n:i64,k:i64)->i64 {if n==0 {return 0;} return last(n-1)+k;}\n'
                 'fn last(n:i64)->i64 {return first(n);}')
        mixed = 'fn first(n:i64)->i64 {return count(n)+1;}'
        pair = ('@spec {range0:0 3 range1:1 1 result:add(x0,x1)}\n'
                'fn first(n:i64,k:i64)->i64 {return count(n)+k;}')
        body = 'if n==0 {return 0;}return first(n-1,1);'
        for src, high in [(wrap(three), 12), (wrap(mixed, body.replace(',1', '')), 12),
                          (wrap(pair, body, 4), 4)]:
            files = self.compile(src, host, ('proof', 'object', 'build'))
            self.replay(files)
            for n in (0, 1, high):
                out = invoke([files['build'], str(n)], self.work).stdout
                assert int(out) == n
                self.counts['executed'] += 1
        self.refused(wrap(pair, body.replace(',1', ',2'), 4), 'S350')
        # Peer changes also invalidate an incremental build of count.
        source, cache = self.work/'cycle.gy', self.work/'cache'
        source.write_text(wrap(three), 'ascii')
        for label in ('written', 'hit', 'rejected'):
            dest = self.work/(label+suffix)
            cmd = [cc, 'dev', 'build', source, '--incremental', cache, '-o', dest]
            if label == 'rejected':
                snapshot = cache.read_bytes()
                source.write_text(wrap(three.replace('+k', '-k')), 'ascii')
                assert self.cmd(cmd, 1)['contractFailure']['reason'] == 'spec_mismatch'
                assert cache.read_bytes() == snapshot and not dest.exists()
            else:
                assert self.cmd(cmd)['incremental']['cache'] == label
                assert int(invoke([dest, '8'], self.work).stdout) == 8
            self.counts['cacheChecked'] += 1

    def refusals(self):
        src = sample('scalar_mutual')
        # Forward and backward references have distinct guards. Neither
        # may be discarded just because both bodies are verified locally.
        for old, new in [('0 23', '0 22'), ('0 24', '1 24')]:
            self.refused(src.replace(old, new), 'S350')
        pair = ('fn first(n:i64)->i64 {if n==0 {return 0;}return last(n);}\n'
                'fn last(n:i64)->i64 {return first(n);}')
        self.refused(wrap(pair), 'S350')
        self.refused(wrap(pair.replace('if n==0 {return 0;}', '').replace('last(n);','last(n-1);')), 'S350')
        self.refused(wrap(pair.replace('last(n);', 'last(n+1);')), 'S359')
        self.refused(wrap(pair.replace('first(n);', 'first(missing);'), high=0), 'S303')


if __name__ == '__main__':
    with TemporaryDirectory(dir=root/'build', prefix='mutual-') as directory:
        test = Mutual(Path(directory))
        for platform in TARGETS:
            test.demo(platform)
        test.paths()
        test.refusals()
        print(json.dumps(dict(ok=True, passed=sum(test.counts.values()), **test.counts)))
