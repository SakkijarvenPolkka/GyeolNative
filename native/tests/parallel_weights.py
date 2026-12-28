"""Cross-check measured, deterministic interval assignment in compiled Gyeol."""
from itertools import accumulate
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import random
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix


def partition(offsets, jobs, start=0):
    if jobs == 1:
        return [start, start+len(offsets)-1]
    left = jobs//2
    width, extra = divmod(offsets[-1]-offsets[0], jobs)
    goal = offsets[0]+width*left+min(left, extra)
    # Independent linear search over the feasible cuts, lower ID wins ties.
    split = min(range(left, len(offsets)-(jobs-left)), key=lambda k: abs(offsets[k]-goal))
    return (partition(offsets[:split+1], left, start)[:-1] +
            partition(offsets[split:], jobs-left, start+split))


def verify(compiler):
    source = (root/'src/parallel.gy').read_text('ascii')
    def function(name):
        body = source[source.index('fn '+name+'('):]
        return body[:body.index('\n}')+2]+'\n'
    # Only the accessor is supplied by the fixture. Both partition and
    # offset arithmetic are the production bodies, compiled unchanged.
    code = function('job_cut')+function('job_split')
    code += 'fn job_boundary(i:i64,n:i64)->i64 {\n'
    rng = random.Random(0x3ce7)
    spans = [[64, 64], [64, 8192, 128], [64, 128, 128, 64],
             [128, 64, 64, 65536, 128], [131072, 64, 64, 64, 64, 64],
             [65536, 65536, 65536, 64, 64, 64, 64, 64, 64, 64, 64, 64]]
    for count in (7, 9, 15, 18, 27, 33):
        spans.append([32*rng.randrange(2, 4097) for _ in range(count)])
    # i64 arithmetic at and immediately below the positive limit.
    starts = [25600] * len(spans)
    spans.append([64, 96, 128, 160, 192, 224, 256, 288])
    starts.append((1 << 63)-1-sum(spans[-1]))
    expected = []
    for lengths, first in zip(spans, starts, strict=True):
        n = len(lengths)
        offsets = list(accumulate(lengths, initial=first))
        code += f'if n == {n} {{\n'
        for i, p in enumerate(offsets):
            code += f'if i == {i} {{ return {p}; }}\n'
        code += '}\n'
        for jobs in sorted({1,2, min(3,n), min(4,n), n}):
            cuts = partition(offsets, jobs)
            assert cuts[0] == 0 and cuts[-1] == n
            assert all(a < b for a, b in zip(cuts, cuts[1:]))
            expected += [(i,jobs,n,v) for i,v in enumerate(cuts)]
    code += 'return -1;\n}\n'
    code += 'fn main(i:i64,j:i64,n:i64)->i64 {return job_split(i,j,n);}\n'
    expected += [(-1,2,2,-1), (3,2,2,-1), (0,0,3,-1), (0,4,3,-1), (1,2,10,-1)]
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        source, image = work/'weighted.gy', work/('weighted'+suffix)
        source.write_text(code, 'ascii')
        invoke([compiler,'check',source],work)
        invoke([compiler,'build',source,'-o',image,'--target',host],work)
        for i,j,n,value in expected:
            p = invoke([image,str(i),str(j),str(n)],work)
            assert int(p.stdout) == value, (i,j,n,value,p.stdout)
    return dict(passed=len(expected), layouts=len(spans))


if __name__ == '__main__':
    print(json.dumps(verify(Path(sys.argv[1]).resolve() if len(sys.argv)>1 else cc)))
