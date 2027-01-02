"""Exercise scalar generalization from a Linux x64 release.
Run python3 -IBS tests/scalar_generalized.py . from native/.
All input modules, plans, objects and programs are private scratch files.
"""
from copy import deepcopy
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import json
import subprocess
import sys

if not __debug__:
    raise RuntimeError("Enable Python assertions.")
root = Path(sys.argv[1] if len(sys.argv) > 1 else '.').resolve()
cc, checker = (root/'build'/n for n in ('gyeol-linux-x64', 'gyeol-verify'))
driver = root/'bootstrap/portable_scalar.py'
targets = ('linux-x64', 'windows-x64')
seed = 11390517
rng = Random(seed)
rows = []

def run(*args, code=0):
    p = subprocess.run(args, cwd=work, capture_output=True, timeout=60)
    assert p.returncode == code and not p.stderr, (args, p.returncode, p.stdout[:500], p.stderr[:300])
    return p.stdout

def verdict(*args, code=0):
    reply = json.loads(run(*args, code=code))
    assert reply['ok'] == (code == 0), reply
    if args[0]==cc and not code:
        assert args[1]=='dev' and reply==dict(ok=True,certified=False,mode='development'),reply
    return reply

def reject(text, target, reason, witness=None):
    (work/'bad.gy').write_text(text, encoding='ascii')
    out = work/'bad.json'
    assert not out.exists()
    bad = verdict(cc,'dev','proof','bad.gy','--target',target,'-o',out,code=1)
    assert not out.exists() and bad['code']==reason, bad
    if reason=='S324':
        f=bad['contractFailure']
        assert f['reason']=='spec_mismatch' and f['actual']!=f['expected'], bad
        if witness is not None:
            assert f['inputs']==[witness], f
    return bad

def native(label, src, pairs, mutants):
    for target in targets:
        with TemporaryDirectory(dir=work) as directory:
            tmp=Path(directory)
            unit=tmp/'module.gy'
            unit.write_text(src, encoding='ascii')
            proof,obj=tmp/'proof.json',tmp/'module.o'
            verdict(cc,'dev','proof',unit,'--target',target,'-o',proof)
            verdict(cc,'dev','object',unit,'--target',target,'-o',obj)
            checked=verdict(checker,proof.relative_to(work),'--object',obj.relative_to(work))
            assert checked['objectCompared'] and len(checked['exports'])==1
            runs=0
            if target=='linux-x64':
                exe=tmp/'program'
                verdict(cc,'dev','build',unit,'--target',target,'-o',exe)
                for x,want in pairs:
                    assert int(run(exe,str(x)))==want,(label,x,want)
                    runs+=1
            errors=[]
            for text,code,witness in mutants:
                error=reject(text,target,code,witness)
                if code=='S350':
                    assert 'nmh' in error['message'].lower(),error
                errors.append(code)
            rows.append(dict(kind=label,target=target,objectCompared=True,
                             arithmetic=checked['exports'][0]['arithmetic'],executions=runs,refused=errors))

def portable(n):
    # Every argument participates. Distinct per-axis ranges make the
    # declaration order observable independently of the formula.
    order=list(range(n))
    rng.shuffle(order)
    values=[i+3 for i in range(n)]
    limits=[(x-2,x+1) for x in values]
    axes=' '.join(f'range{i}:{limits[i][0]} {limits[i][1]}' for i in order)
    types=[('i64','f32','f64')[i%3] for i in range(n)]
    params=','.join(f'a{i}:{ty}' for i,ty in enumerate(types))
    def bits(ty,i):
        return f'a{i}' if ty=='i64' else f'{ty}_bits(a{i})'
    def argument(ty,x):
        return str(x) if ty=='i64' else f'{ty}_from_bits({x})'
    formula='x0'
    body='var z=a0;'
    for i in range(1,n):
        formula=f'add({formula},x{i})'
        body+=f'z=z+{bits(types[i],i)};'
    args=','.join(argument(ty,x) for ty,x in zip(types,values))
    src=(f'@spec {{{axes} proof:portable nmh:data result:{formula}}}\n'
         f'fn fold{n}({params})->i64 {{{body}return z;}}\n'
         f'fn main()->i64 {{return fold{n}({args});}}\n')
    last=n-1
    for target in targets:
        with TemporaryDirectory(dir=work) as directory:
            tmp=Path(directory)
            unit=tmp/'module.gy'
            unit.write_text(src,encoding='ascii')
            bundle=tmp/'bundle'
            out=verdict(sys.executable,'-IBS',driver,'--dev',unit,'--target',target,'--bundle','-o',bundle)
            assert out['certified'] is False and out['mode']=='development',out
            assert out['scope']=='portable-image' and out['functions']==1 and not out['objectCompared']
            plan=json.loads((bundle/'plan.json').read_bytes())
            assert plan[1][2]==[x for bounds in limits for x in bounds]
            assert plan[1][3]==formula
            runs=0
            if target=='linux-x64':
                assert int(run(bundle/'program'))==sum(values)
                runs+=1
            wrong=src.replace('return z;', 'return z+1;')
            errors=[]
            for invalid,code in [
                (src.replace(f'range{last}:','range0:'),'S353'),
                (src.replace(f'range{last}:',f'range{n}:'),'S353'),
                (src.replace(f'x{last})',f'x{n})'),'S357'),
                (wrong,'S350')]:
                bad=reject(invalid,target,code)
                if code=='S350':
                    assert 'portable' in bad['message'].lower(), bad
                errors.append(code)
            rejected=[]
            for mode in ('axis','formula','operand'):
                changed=deepcopy(plan)
                r=changed[1]
                if mode=='axis':
                    r[2][-1]=r[2][-2]-1
                elif mode=='formula':
                    r[3]=r[3].replace(f'x{last})',f'x{n})')
                else:
                    r[4][-1][2]=1
                assert changed!=plan
                badpath=tmp/'badplan.json'
                badpath.write_text(json.dumps(changed),encoding='ascii')
                err=verdict(checker,'--portable',badpath.relative_to(work),code=1)
                rejected.append(err['reason'])
            rows.append(dict(kind='mixedPortable',arity=n,target=target,objectCompared=False,
                             executions=runs,refused=errors,planRefusals=rejected))

def control():
    for depth in (81, 257):
        choices=''.join(f'if x=={i} {{return x+7;}} else ' for i in range(depth))
        src=(f'@spec {{range0:0 {depth} result:add(x0,7)}}\n'
             f'fn pick(x:i64)->i64 {{{choices}{{return x+7;}}}}\n'
             'fn main(x:i64)->i64 {return pick(x);}')
        strike=depth-2
        wrong=src.replace(f'if x=={strike} {{return x+7;',f'if x=={strike} {{return x+8;')
        native(f'elseIf{depth}',src,[(i,i+7) for i in (0,1,depth//2,strike,depth)],[(wrong,'S324',strike)])
    size=83
    names=[f'r{rng.getrandbits(56):x}' for _ in range(size)]
    hi=size+2
    src=f'@spec {{range0:0 {hi} result:mul(x0,3)}}\n'
    for i,name in enumerate(names):
        src+=f'fn {name}(x:i64)->i64 {{if x==0 {{return 0;}} return 3+{names[(i+1)%size]}(x-1);}}\n'
    src+=f'fn main(x:i64)->i64 {{return {names[0]}(x);}}'
    wrong=src.replace(f'3+{names[0]}(x-1)',f'4+{names[0]}(x-1)')
    native(f'mutual{size}',src,[(i,3*i) for i in (0,1,size-1,size,hi)],[(wrong,'S324',size)])

def nmh():
    for length in (5,9):
        c=rng.randrange(3,67)
        claim=f'@spec {{range0:0 {length-1} result:add(mul(x0,x0),{c})}}\n'
        strict=claim.replace('result:', 'nmh:data result:')
        order=list(range(length))
        rng.shuffle(order)
        code=''.join(f'if x=={i} {{return {i*i+c};}}' for i in order[:-1])
        value=order[-1]**2+c
        table=f'{code}return {value};'
        def function(body):
            return f'fn calc(x:i64)->i64 {{{body}}}\nfn main(n:i64)->i64 {{return calc(n);}}'
        exact=[(i,i*i+c) for i in range(length)]
        bad=[(strict+function(table),'S350',None)]
        for mask in ('(x-x)','(x^x)','(x*0)','(x&0)'):
            bad.append((strict+function(f'{code}return {value}+{mask};'),'S350',None))
        native(f'intentionalTable{length}',claim+function(table),exact,bad)
        src=strict+function(f'return x*x+{c};')
        wrong=strict+function(f'return x*x+{c+1};')
        native(f'dataArithmetic{length}',src,exact,[(wrong,'S324',0)])

with TemporaryDirectory() as folder:
    work=Path(folder)
    nmh()
    control()
    # Only a64 matters to a correlated subtraction. Its domain needs
    # subdivision, and a0..a63 have much wider irrelevant domains.
    for last in (64,128):
        axes=' '.join(f'range{i}:{-(1<<63)} {(1<<63)-1}' for i in range(last))
        params=','.join(f'a{i}:i64' for i in range(last+1))
        claim=f'@spec {{{axes} range{last}:0 {1<<62} proof:portable nmh:data result:add(sub(x{last},x{last}),{1<<62})}}'
        unit=claim+f'fn cancel({params})->i64 {{return (a{last}-a{last})+{1<<62};}}'
        # A cancelled expression alone has no input origin.
        reject(unit,'linux-x64','S350')
        unit=unit.replace('nmh:data ','')
        (work/'cancel.gy').write_text(unit)
        verdict(cc,'dev','proof','cancel.gy','-o',f'cancel{last}.json')
        verdict(checker,'--portable',f'cancel{last}.json')
        rows.append(dict(kind=f'partition{last}',target='linux-x64',objectCompared=False,
                         executions=0,refused=['S350']))
    for arity in (7, 13, 65, 129, 269, 311):
        portable(arity)
print(json.dumps(dict(ok=True,seed=seed,host='linux-x64',accepted=len(rows),
                      nativeReplays=sum(r['objectCompared'] for r in rows),
                      executions=sum(r['executions'] for r in rows),
                      refused=sum(len(r['refused']) for r in rows),
                      planRefusals=sum(len(r.get('planRefusals',[])) for r in rows),
                      cases=rows),indent=2))
