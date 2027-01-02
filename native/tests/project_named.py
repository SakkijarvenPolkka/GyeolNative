"""Independent v2 approvals, equal-value role controls and full-domain replay through the installed CLI."""
from pathlib import Path
from itertools import product
import argparse, hashlib, json, subprocess, sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"bootstrap"))
from certify import HOST, PLATFORMS, issue
CC=PLATFORMS[HOST][0]
EXT='.exe' if HOST=='windows-x64' else ''
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def function(name,equation,axes,children=(),positions=None,limits=(48,16,3)):
    f=dict(name=name,ranges=axes,result=equation,calls=list(children),proof='exhaustive',nmh='data',
           budget=dict(maxBytes=limits[0],maxInstructions=limits[1],maxLiterals=limits[2],
                       maxBranches=0,maxRodataBytes=0,branchless=True))
    if positions is not None:f['fromCaller']=positions
    return f
def fixture(functions,**data):
    return dict(schema='gyeol.project',version=2,revision=1,project='reviewed_roles',
                profile='closed-i64-v2',targets=['windows-x64','linux-x64'],
                nmh=dict(mode='data',suite='grammar-v1',holdoutFamilies=2),
                constants=[dict(name=k,kind='table' if isinstance(v,list) else 'scalar',
                                values=v if isinstance(v,list) else [v]) for k,v in data.items()],functions=functions)
def source(policy,closed,bodies):
    out=[]
    for c in policy['constants']:
        v=c['values'] if c['kind']=='table' else c['values'][0]
        out.append(f'const {c["name"]} = {v};')
    for f,formula,body in zip(policy['functions'],closed,bodies,strict=True):
        ranges=' '.join(f'range{i}:{lo} {hi}' for i,(lo,hi) in enumerate(f['ranges']))
        names=','.join(c+':i64' for c in 'xyzw'[:len(f['ranges'])])
        out.extend(('@spec { '+ranges+' proof:exhaustive nmh:data result:'+formula+' }',
                    '@machine_contract { target:x86_64 max_bytes:%(maxBytes)s max_instructions:%(maxInstructions)s max_branches:0 max_literals:%(maxLiterals)s max_rodata_bytes:0 branchless:true }'%f['budget'],
                    f'fn {f["name"]}({names})->i64 {{ {body} }}'))
    return ('\n'.join(out)+'\n').encode()
A=[[-2,2]]
B=[[-2,2],[1,4]]
def cases():
    f=function('main','add(mul(x0,const(PRICE)),band(x1,7))',B,limits=(80,20,4))
    p=fixture([f],PRICE=7)
    yield 'roles',p,['add(mul(x0,7),band(x1,7))'],['return x*PRICE+(y&7);'],lambda x,y:7*x+(y&7),[
        ('other-role',['return x*PRICE+(y&PRICE);'],'dependency_mismatch'),
        ('literal',['return x*7+(y&7);'],'inactive_constant')]
    p=fixture([function('main','add(mul(x0,table(COSTS,2)),const(BASE))',A,limits=(80,20,4))],BASE=10,COSTS=[10,20,20])
    yield 'same-value',p,['add(mul(x0,20),10)'],['let fee=x*COSTS[2]; return BASE+fee;'],lambda x:20*x+10,[
        ('other-index',['return x*COSTS[1]+BASE;'],'dependency_mismatch'),
        ('other-name',['return x*COSTS[2]+COSTS[0];'],'inactive_constant')]
    tree={'op':'add','args':[{'op':'mul','args':[{'arg':0},{'table':'LEVEL','index':2}]},1]}
    p=fixture([function('main',tree,A,limits=(80,20,4))],LEVEL=[1,2,4])
    yield 'numeric',p,['add(mul(x0,4),1)'],['return x*LEVEL[2]+1;'],lambda x:4*x+1,[
        ('excess-data',['return x*LEVEL[2]+LEVEL[0];'],'dependency_mismatch')]
    common=['return x*RATE;']
    p=fixture([function('base','mul(x0,const(RATE))',A),function('main','add(call(base),mul(x0,add(const(RATE),const(RATE))))',A,['base'],limits=(96,24,5))],RATE=17)
    yield 'derived',p,['mul(x0,17)','add(mul(x0,17),mul(x0,34))'],common+['return base(x)+x*(RATE+RATE);'],lambda x:x*51,[
        ('replacement',common+['return base(x)+x*34;'],'dependency_mismatch'),
        ('recalculation',common+['let u=base(x); return u*2+x*RATE;'],'dependency_mismatch')]
    p=fixture([function('main','add(add(x0,band(x1,7)),mul(const(MONTHLY),const(MONTHS)))',B,limits=(112,32,5))],MONTHLY=500,MONTHS=12)
    yield 'mixed',p,['add(add(x0,band(x1,7)),mul(500,12))'],['return x+(y&7)+MONTHLY*MONTHS;'],lambda x,y:6000+x+(y&7),[
        ('frozen',['return x+(y&7)+6000;'],'inactive_constant')]
    p=fixture([function('cost','add(x0,1)',A),function('main','mul(call(cost),2)',A,['cost'],limits=(64,20,4))])
    yield 'distribution',p,['add(x0,1)','add(mul(x0,2),2)'],['return x+1;','return cost(x)*2;'],lambda x:2*(x+1),[
        ('recompute',['return x+1;','return cost(x)+x+1;'],'dependency_mismatch')]
    p=fixture([function('base','mul(x0,10)',A),function('extra','mul(x0,7)',A),function('main','add(add(call(base),call(extra)),const(FEE))',A,['base','extra'],limits=(112,28,6))],FEE=500)
    yield 'multi',p,['mul(x0,10)','mul(x0,7)','add(mul(x0,17),500)'],['return x*10;','return x*7;','return base(x)+extra(x)+FEE;'],lambda x:500+x*17,[
        ('missing',['return x*10;','return x*7;','return base(x)+x*7+FEE;'],'dead_evidence')]
    p=fixture([function('rate','mul(x0,10)',[B[1]],positions=[1]),function('main','add(call(rate),x0)',B,['rate'],limits=(72,18,3))])
    yield 'subset',p,['mul(x0,10)','add(mul(x1,10),x0)'],['return x*10;','return rate(y)+x;'],lambda x,y:10*y+x,[
        ('wrong-axis',['return x*10;','return rate(x)+y;'],'coverage_mismatch')]
    p=fixture([function('swap','sub(x0,x1)',B[::-1],positions=[1,0]),function('main','add(call(swap),5)',B,['swap'],limits=(64,16,3))])
    yield 'permutation',p,['sub(x0,x1)','add(sub(x1,x0),5)'],['return x-y;','return swap(y,x)+5;'],lambda x,y:y-x+5,[
        ('wrong-axis',['return x-y;','return swap(x,y)+5;'],'coverage_mismatch')]
    p=fixture([function('rate','mul(x0,10)',[B[1]],positions=[1]),function('main','add(call(rate),x0)',B,['rate'],limits=(72,18,3))])
    yield 'aliased-axis',p,['mul(x0,10)','add(mul(x1,10),x0)'],['return x*10;','let u=y; let v=u; return rate((v))+x;'],lambda x,y:10*y+x,[
        ('wrong-axis',['return x*10;','let u=x; return rate(u)+y;'],'coverage_mismatch')]
    p=fixture([function('main','sub(0,add(x0,1))',A,limits=(64,16,4))])
    yield 'unary',p,['sub(0,add(x0,1))'],['return -(x+1);'],lambda x:-(x+1),[
        ('wrong-sign',['return -x+1;'],'spec_mismatch')]
    p=fixture([function('main','add(x0,x1)',B,limits=(64,24,3))])
    yield 'erasure',p,['add(x0,x1)'],['return -(0-x)+y;'],lambda x,y:x+y,[
        ('zero-product',['let unused=x*0; return x+y+unused;'],'dead_evidence'),
        ('zero-mask',['let unused=y&0; return x+y+unused;'],'dead_evidence'),
        ('same-alias',['let u=x+y; let unused=u^u; return u+unused;'],'dead_evidence')]
    p=fixture([function('main','add(x0,mul(x0,const(ZERO)))',A,limits=(80,20,4))],ZERO=0)
    yield 'named-zero',p,['add(x0,mul(x0,0))'],['return x+x*ZERO;'],lambda x:x,[
        ('frozen',['return x+x*0;'],'inactive_constant')]
    p=fixture([function('main','add(add(x0,band(x1,3)),mul(const(DAYS),const(FEE)))',B,limits=(96,24,5))],DAYS=13,FEE=31)
    yield 'mixed-order',p,['add(add(x0,band(x1,3)),mul(13,31))'],['return x+FEE*DAYS+(y&3);'],lambda x,y:403+x+(y&3),[
        ('mask-shift',['return x+FEE*DAYS+(y&5);'],'spec_mismatch')]
    p=fixture([function('main','add(mul(x0,const(W)),mul(band(x1,3),const(W)))',B,limits=(96,24,5))],W=13)
    yield 'mixed-factor',p,['add(mul(x0,13),mul(band(x1,3),13))'],['return (x+(y&3))*W;'],lambda x,y:13*(x+(y&3)),[
        ('literal-role',['return x*W+(y&3)*13;'],'dependency_mismatch')]
    axes=[[-1,1],[1,3],[0,2]]
    eq='bor(band(add(x0,3),x1),band(add(x0,3),x2))'
    p=fixture([function('main',eq,axes,limits=(96,24,5))])
    yield 'mixed-logic',p,[eq],['return (x+3)&(z|y);'],lambda x,y,z:(x+3)&(y|z),[
        ('wrong-op',['return (x+3)&(z^y);'],'spec_mismatch')]
def invoke(d,*argv):
    p=subprocess.run(list(map(str,argv)),cwd=d,capture_output=True,timeout=120)
    assert not p.stderr,(argv,p.stderr)
    return p.returncode,json.loads(p.stdout)
def run_case(root,compiler,key,policy,closed,bodies,oracle,negative):
    d=root/key
    d.mkdir()
    path=d/'gyeol.policy.json'
    path.write_bytes((json.dumps(policy,indent=2)+'\n').encode())
    tools=root/('tools-'+key)
    identity=issue(compiler,HOST,tools,path,digest(path))
    tool=tools/CC
    out=d/('ok'+EXT)
    src=d/'application.gy'
    src.write_bytes(source(policy,closed,bodies))
    rc,dev=invoke(d,tool,'dev','build',src.name,'-o','dev'+EXT)
    assert rc==0 and dev['certified'] is False,(key,dev)
    rc,result=invoke(d,tool,'build',src.name,'-o',out.name)
    assert rc==0 and result['certified'] is True,(key,result)
    assert digest(d/('dev'+EXT))==digest(out)
    report=json.loads((d/(out.name+'.gyeol.json')).read_bytes())
    assert report['sourceSha256']==digest(src)==report['cases'][0]['loweredSha256']
    assert report['policy']==policy and report['dependencyModel']=='named-policy'
    assert report['compilerSha256']==digest(tool) and report['challenge']==identity['challenge']
    rc,check=invoke(d,tool,'verify',src.name,'-o',out.name)
    assert rc==0 and check['certified'] and check['artifactSha256']==digest(out),(key,check)
    runs=0
    for args in product(*(range(lo,hi+1) for lo,hi in policy['functions'][-1]['ranges'])):
        p=subprocess.run([out,*map(str,args)],cwd=d,capture_output=True,timeout=8)
        assert p.returncode==0 and p.stdout.splitlines()==[str(oracle(*args)).encode()] and not p.stderr,(args,p.stdout,p.stderr)
        runs+=1
    refused={}
    for tag,bad,reason in negative:
        src=d/(tag+'.gy')
        src.write_bytes(source(policy,closed,bad))
        name=tag+EXT
        rc,r=invoke(d,tool,'build',src.name,'-o',name)
        cause=r.get('cause',r)
        assert rc in (1,2) and r['ok'] is False and r['certified'] is False and cause.get('reason')==reason,(key,tag,r)
        assert not (d/name).exists() and not (d/(name+'.gyeol.json')).exists()
        refused[tag]=reason
    return dict(case=key,runs=runs,refused=refused,policy=digest(path))
if __name__=='__main__':
    if not __debug__:raise RuntimeError('Run with assertions.')
    p=argparse.ArgumentParser()
    p.add_argument('--compiler',required=True,type=Path)
    p.add_argument('--out',required=True,type=Path)
    a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=False)
    results=[]
    failures=[]
    for c in cases():
        try:results.append(run_case(a.out.resolve(),a.compiler.resolve(),*c))
        except Exception as e:
            failures.append([c[0],repr(e)[:1400]])
            print('failed',failures[-1],flush=True)
        else:print('passed',c[0],results[-1]['runs'],flush=True)
    report=dict(host=HOST,cases=results,failures=failures,positive=len(results),
                negative=sum(len(r['refused']) for r in results),runs=sum(r['runs'] for r in results))
    (a.out/'results.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print('positive',report['positive'],'negative',report['negative'],'runs',report['runs'])
    if failures:raise SystemExit(1)
