"""Independent flat reductions, including actual sequential reads of the destination.
Exit 1 indicates schedule gaps. Exit 2 indicates semantic errors or an inconclusive run.
"""
import argparse,struct,sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from columns_matrix import observe,copies,signed,entry,sha,require,HOST

@dataclass(frozen=True)
class Fold:
    label: str
    local: int=0
    alias: bool=False
    wrong: bool=False

FORMS=(Fold('separate'),Fold('separate-copies',2),
       Fold('alias',alias=True),Fold('alias-copies',2,alias=True),
       Fold('snapshot-mutant',1,alias=True,wrong=True))

def program(ty,form):
    n,span=copies('size','depth',form.local)
    h,step=copies('delta','pitch',form.local)
    src='zs' if form.alias and not form.wrong else 'xs'
    real=ty=='f64'
    zero='0.0' if real else '0'
    value='f64_bits(zs[t])' if real else 'zs[t]'
    sample='to_f64(v)/13.0' if real else 'v*8589934591'
    return f"""fn sample(v:i64)->{ty} {{return {sample};}}
fn fold(xs:vec[{ty}],ys:vec[{ty}],zs:mut vec[{ty}],lo:i64,hi:i64,depth:i64,pitch:i64)->unit {{
    for j in lo..hi {{
        {n}
        var total={zero};
        {h}
        for k in 0..{span} {{total=total+ys[j+{step}*k]*{src}[k];}}
        zs[j]=total;
    }}
}}
fn main(lo:i64,hi:i64,depth:i64,pitch:i64)->unit {{
    vec xs:{ty}; vec ys:{ty}; vec zs:{ty};
    var steps=0;
    if depth>0 {{steps=depth;}}
    var size=hi+1;
    if pitch>0 {{size=size+steps*pitch;}}
    for t in 0..hi+1+steps {{
        let item=sample((t*3+4)%19-9);
        vec_push(xs,item); vec_push(zs,item);
    }}
    for t in 0..size {{vec_push(ys,sample((t*13+2)%23-10));}}
    fold(xs,ys,zs,lo,hi,depth,pitch);
    for t in 0..vec_len(zs) {{print({value});}}
}}
"""

def expected(ty,dims,form):
    lo,hi,depth,pitch=dims
    real=ty=='f64'
    def sample(v):return v/13.0 if real else v*((1<<33)-1)
    src=[sample((i*3+4)%19-9) for i in range(hi+1+max(0,depth))]
    dest=src[:]
    # A live view of the destination must observe every preceding column.
    view=dest if form.alias else src
    for col in range(lo,hi):
        total=0.0 if real else 0
        for k in range(depth):
            term=sample(((col+k*pitch)*13+2)%23-10)*view[k]
            total=total+term
        dest[col]=total if real else signed(total)
    return [struct.unpack('<q',struct.pack('<d',v))[0] if real else v for v in dest]

def shapes(extra):
    yield from [(2,2,3,11),(3,1,4,9),(1,10,0,13),(1,10,-2,9),
                (0,7,4,8),(0,8,7,8),(1,10,5,11),(2,18,8,19),
                (1,18,7,0),(1,12,5,3),(5,18,3,23),(0,13,1,-4)]
    for spec in extra:
        dims=tuple(map(int,spec.split(',')))
        require(len(dims)==4,'lo,hi,depth,pitch')
        lo,hi,depth,pitch=dims
        require(min(lo,hi)>=0 and (depth<=1 or pitch>=0),'nonnegative buffer indices')
        yield dims

def suite(cc,work,extra):
    work.mkdir(parents=True)
    cases=list(dict.fromkeys(shapes(extra)))
    errors,gaps,records=[],[],[]
    stats=Counter()
    for ty in ('i64','f64'):
        plain={}
        for f in FORMS:
            row=observe(cc,work/(ty+'-'+f.label),cases,ty,f,program,expected)
            records.append(row)
            wrong=[r for r in row['runs'] if r['mismatches']]
            if f.wrong:
                stats['mutantCases']+=len(cases)
                stats['mutantWitnesses']+=len(wrong)
                # A copied initial vector can first disagree *after* a live
                # element has been overwritten. Empty loops must still agree.
                if not wrong or any(r['first']['index']<=r['dims'][0] or r['dims'][0]>=r['dims'][2] for r in wrong):
                    errors.append((ty,'snapshot mutant did not isolate sequential dependence'))
                continue
            stats['validCases']+=len(cases)
            stats['validWords']+=sum(r['outputWords'] for r in row['runs'])
            stats['validMismatches']+=len(wrong)
            if wrong:errors.append((ty,f.label,wrong[0]))
            if not f.local:
                plain[f.alias]=row['scheduled']
                if not row['scheduled']:errors.append((ty,f.label,'no observable schedule'))
            elif plain[f.alias]!=row['scheduled']:
                gaps.append(dict(type=ty,layout=f.label,reference=plain[f.alias],observed=row['scheduled']))
    return dict(compilerSHA256=sha(cc.read_bytes()),declaredScope='uncertified '+HOST+' development',
                scheduleEvidence='inspect summary only, not proof of fast-path execution',
                counts=dict(stats),gaps=gaps,errors=errors,records=records)
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('compiler',type=Path)
    p.add_argument('work',type=Path)
    p.add_argument('--shape',action='append',default=[],help='lo,hi,depth,pitch')
    args=p.parse_args()
    raise SystemExit(entry(suite,args.compiler,args.work,args.shape))
