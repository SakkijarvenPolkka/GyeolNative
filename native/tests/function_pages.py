"""Check function records beyond the measured direct prefix on both hosts.

This optional large test compares serial and parallel incremental builds,
queries a late stable ID and checks the exact dependency closure after an edit.
"""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse,json,re,sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import cc, invoke, root, suffix


def run(work, count, jobs):
    source=work/'module.gy'
    state=work/'state.gic'
    middle=''.join('fn stem%d()->unit{}\n'%i for i in range(count-3))
    last='@id("after.pages") fn late(x:i64)->i64{return base(x)+base(x+1);}\n'
    main='fn main()->i64{return late(15)+base(4);}\n'

    def write(bias):
        first='fn base(x:i64)->i64{return x+%d;}\n'%bias
        source.write_bytes((first+middle+last+main).encode())

    def build(name,bias,mode=None):
        out=work/(name+suffix)
        args=[cc,'build',source,'-o',out]
        if mode:
            args.extend(['--incremental',state,'--jobs',str(jobs)])
        reply=json.loads(invoke(args,work,timeout=240).stdout)
        assert reply['ok']
        if mode:
            assert reply['incremental']['cache']==mode,reply
        assert int(invoke([out],work).stdout)==15+16+4+3*bias
        return sha256(out.read_bytes()).hexdigest(),reply.get('incremental')

    write(3)
    clean,_=build('clean',3)
    cold,first=build('cold',3,'written')
    hit,_=build('hit',3,'hit')
    assert clean==cold==hit and first['invalidated']==count
    selected=json.loads(invoke([cc,'query',source,'--function','@after.pages'],work,timeout=240).stdout)
    assert selected['symbol']['index']==count-1
    assert [edge['target'] for edge in selected['symbol']['calls']]==[1,1]
    assert [row['name'] for row in selected['callers']]==['main']
    write(9)
    ref,_=build('ref',9)
    edited,update=build('edited',9,'written')
    assert edited==ref!=clean and update['invalidated']==3,update
    prior=sha256(state.read_bytes()).hexdigest()
    with source.open('ab') as f:
        f.write(b'@id("after.pages") fn duplicate()->unit{}\n')
    bad=work/('bad'+suffix)
    reply=json.loads(invoke([cc,'build',source,'-o',bad,'--incremental',state],work,1,timeout=240).stdout)
    assert reply['code']=='S332' and not bad.exists(),reply
    assert sha256(state.read_bytes()).hexdigest()==prior
    return dict(functions=count,jobs=jobs,highestIndex=count-1,first=first,edit=update,
                cleanSha256=clean,editedSha256=edited,rejected=reply['code'],passed=7)


if __name__=='__main__':
    prefix=int(re.search(r'^const N_FUNCTIONS = (\d+);$',(root/'src/arena.gy').read_text(),re.M)[1])
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--count',type=int,default=prefix+1)
    parser.add_argument('--jobs',type=int,default=4)
    args=parser.parse_args()
    if not __debug__ or args.count<=prefix or args.jobs<1:
        parser.error('enable assertions and choose a count beyond the direct prefix with positive jobs')
    with TemporaryDirectory(dir=root/'build') as directory:
        print(json.dumps(run(Path(directory),args.count,args.jobs)))
