"""Independent development-CLI oracle for column reductions, including a padded-row mutant.
Exit 1 records a schedule regression; exit 2 means a semantic error or an inconclusive run.
"""
from dataclasses import dataclass
from pathlib import Path
from itertools import product
from collections import Counter
import argparse, hashlib, json, os, struct, subprocess, sys

HOST='windows-x64' if os.name=='nt' else 'linux-x64'
PRODUCT='product.exe' if os.name=='nt' else 'product'

def require(condition,message):
    if not condition:raise AssertionError(message)

def sha(data):
    return hashlib.sha256(data).hexdigest()

@dataclass(frozen=True)
class Layout:
    label: str
    count: int=0
    step: int=0
    row: int=0
    hoist: bool=False
    reverse: bool=False
    seed: int=0
    variable: bool=False
    wrong: bool=False

LAYOUTS = (Layout('direct'), Layout('before',count=1), Layout('after',step=1),
           Layout('row-chain',row=2), Layout('combined',count=2,step=2,row=2,reverse=True),
           Layout('moved',count=2,step=2,row=2,hoist=True,reverse=True),
           Layout('biased',seed=1), Layout('dependent',step=1,variable=True),
           Layout('pitch-mutant',wrong=True))

def copies(root,term,count):
    text=[]
    for index in range(count):
        name=f'{root}{index}'
        text.append(f'let {name}={term};')
        term=name
    return ' '.join(text),term

def program(ty,layout):
    real=ty=='f64'
    count,d=copies('extent','depth',layout.count)
    step,p=copies('spacing','pitch+j' if layout.variable else 'pitch',layout.step)
    bases,base=copies('start',f'i*{d}',layout.row)
    if layout.wrong:p='width'
    left,right=f'xs[{base}+k]',f'ys[k*{p}+j]'
    terms=[right,left] if layout.reverse else [left,right]
    before,after=f'{count} {bases}',step
    outer=''
    if layout.hoist:outer,before,after=before+' '+after,'',''
    seed=str(layout.seed)+('.0' if real else '')
    expr='to_f64(v)/7.0' if real else 'v*4294967297'
    value='f64_bits(zs[t])' if real else 'zs[t]'
    return f"""fn sample(v:i64)->{ty} {{return {expr};}}
fn fold(xs:vec[{ty}],ys:vec[{ty}],zs:mut vec[{ty}],rows:i64,width:i64,depth:i64,pitch:i64)->unit {{
    for i in 0..rows {{
        {outer}
        for j in 0..width {{
            {before}
            var total={seed};
            {after}
            for k in 0..{d} {{total=total+{'*'.join(terms)};}}
            zs[i*width+j]=total;
        }}
    }}
}}
fn main(rows:i64,width:i64,depth:i64,pitch:i64)->unit {{
    vec xs:{ty}; vec ys:{ty}; vec zs:{ty};
    for t in 0..rows*depth {{vec_push(xs,sample((t*11+3)%29-14));}}
    for t in 0..(pitch+width)*depth+width {{vec_push(ys,sample((t*7+1)%31-15));}}
    for t in 0..rows*width+1 {{vec_push(zs,sample(-23));}}
    fold(xs,ys,zs,rows,width,depth,pitch);
    for t in 0..vec_len(zs) {{print({value});}}
}}
"""

def signed(x):
    return (x+(1<<63))%(1<<64)-(1<<63)

def expected(ty,dims,layout):
    rows,width,depth,pitch=dims
    real=ty=='f64'
    def sample(v):return v/7.0 if real else v*((1<<32)+1)
    def bits(v):return struct.unpack('<q',struct.pack('<d',v))[0] if real else signed(v)
    # Independent mathematical dot products. No scheduling, strip or alias resolution.
    left=[[sample(((r*depth+k)*11+3)%29-14) for k in range(depth)] for r in range(rows)]
    right=[[sample((7*(k*(pitch+(j if layout.variable else 0))+j)+1)%31-15)
            for k in range(depth)] for j in range(width)]
    answer=[]
    for row,col in product(left,right):
        total=float(layout.seed) if real else layout.seed
        for a,b in zip(row,col,strict=True):
            total=total+(a*b)
        answer.append(bits(total))
    answer.append(bits(sample(-23)))
    return answer

def cases(extra):
    # Boundary selection follows the documented eight-word strip, not a compiler test seed.
    for dims in [(0,5,3,8),(2,0,4,11),(2,7,0,12),(1,7,3,7),(3,8,2,8),
                 (2,9,5,13),(3,15,4,17),(2,16,7,19),(1,17,6,17),(1,13,2,6)]:
        yield dims
    for spec in extra:
        dims=tuple(map(int,spec.split(',')))
        require(len(dims)==4 and min(dims)>=0,'four nonnegative integers required')
        yield dims

def cli(cmd,folder):
    return subprocess.run(cmd,cwd=folder,input=b'',capture_output=True,timeout=15)

def checked(p):
    require(p.returncode==0 and not p.stderr,(p.args,p.returncode,p.stdout[:200],p.stderr[:200]))
    value=json.loads(p.stdout)
    require(value['ok'] is True,p.args)
    return value

def dev(p):
    d=checked(p)
    require(d['mode']=='development' and d['certified'] is False,'expected uncertified development mode')
    return sha(p.stdout)

def observe(cc,work,dims,ty,layout,generate=program,oracle=expected):
    work.mkdir()
    src=generate(ty,layout).encode()
    path=work/'op.gy'
    path.write_bytes(src)
    commands=[]
    def action(*args):
        p=cli([cc,*args],work)
        commands.append(dict(argv=args,exit=p.returncode,stdoutSHA256=sha(p.stdout)))
        return p
    dev(action('dev','check','op.gy','--json','--target',HOST))
    info=checked(action('inspect','op.gy','--symbols','--json','--target',HOST))
    machine,=(r['machine'] for r in info['functions'] if r['name']=='fold')
    dev(action('dev','build','op.gy','-o',PRODUCT,'--target',HOST))
    runs=[]
    for shape in dims:
        want=oracle(ty,shape,layout)
        p=cli([str(work/PRODUCT),*map(str,shape)],work)
        require(not p.returncode and not p.stderr,(ty,layout,shape,p.returncode,p.stderr))
        got=[int(x) for x in p.stdout.splitlines()]
        require(len(got)==len(want) and p.stdout==''.join(f'{n}{os.linesep}' for n in got).encode(),'output format')
        mismatches=[i for i,(x,y) in enumerate(zip(want,got,strict=True)) if x!=y]
        bad=None
        if mismatches:
            pos=mismatches[0]
            bad=dict(index=pos,expected=want[pos],actual=got[pos])
        runs.append(dict(dims=shape,outputWords=len(got),outputSHA256=sha(p.stdout),mismatches=len(mismatches),first=bad))
    require(path.read_bytes()==src,'source drift')
    return dict(type=ty,layout=layout.label,wrong=layout.wrong,sourceSHA256=sha(src),argv=commands,
                programSHA256=sha((work/PRODUCT).read_bytes()),scheduled=machine['ir']['scheduledLoops'],
                unscheduled=machine['ir']['unscheduledLoops'],flags=machine['ir']['flags'],
                bytes=machine['body']['end']-machine['body']['start'],runs=runs)

def suite(compiler,work,extra):
    cc=compiler.resolve(strict=True)
    work.mkdir(parents=True)
    shapes=list(dict.fromkeys(cases(extra)))
    outcomes,misses,errors=[],[],[]
    stats=Counter()
    for ty in ('i64','f64'):
        batch={f.label:observe(cc,work/(ty+'-'+f.label),shapes,ty,f) for f in LAYOUTS}
        plain=batch['direct']['scheduled']
        control=batch['biased']['scheduled']
        if plain<=control:
            errors.append([ty,'no observable schedule distinction in direct/control'])
        for layout in LAYOUTS:
            row=batch[layout.label]
            outcomes.append(row)
            wrong=[x for x in row['runs'] if x['mismatches']]
            if layout.wrong:
                stats['mutantCases']+=len(row['runs'])
                stats['mutantWitnesses']+=len(wrong)
                if not wrong or any(r['dims'][1]==r['dims'][3] for r in wrong):
                    errors.append([ty,'pitch oracle did not isolate a dimension error'])
                continue
            stats['validCases']+=len(row['runs'])
            stats['validMismatches']+=len(wrong)
            stats['validWords']+=sum(r['outputWords'] for r in row['runs'])
            if wrong:errors.append([ty,layout.label,wrong[0]])
            if layout.variable or layout.seed:
                if row['scheduled']>=plain:errors.append([ty,layout.label,'unexpected schedule'])
            elif row['scheduled']!=plain:
                misses.append(dict(type=ty,layout=layout.label,reference=plain,observed=row['scheduled']))
    return dict(compilerSHA256=sha(cc.read_bytes()),declaredScope='uncertified '+HOST+' development',
                scheduleEvidence='inspect summary only, not proof of fast-path execution',
                counts=dict(stats),gaps=misses,errors=errors,records=outcomes)

def entry(run,compiler,work,extra):
    try:
        outcome=run(compiler.resolve(strict=True),work.resolve(),extra)
    except (ValueError,TypeError,KeyError,IndexError,OSError,subprocess.SubprocessError) as error:
        print(json.dumps(dict(inconclusive=True,reason=str(error))))
        return 2
    print(json.dumps(outcome,indent=2))
    return 2 if outcome['errors'] else int(bool(outcome['gaps']))

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('compiler',type=Path)
    p.add_argument('work',type=Path)
    p.add_argument('--shape',action='append',default=[],help='rows,width,depth,pitch')
    args=p.parse_args()
    raise SystemExit(entry(suite,args.compiler,args.work,args.shape))
