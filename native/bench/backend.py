"""Check first. Then measure isolated changes and the previous native compiler."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from hashlib import sha256
import argparse,json,platform,sys,random,os
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
from variants import root,cc,win,host,invoke,policies,inspect_loop,release_executable,suffix

def wrap(n): return (n+(1<<63))%(1<<64)-(1<<63)
def checksum(n):
    # Independent oracle. Reduce work only after observing a complete cycle.
    def lane(v,step,armor):
        history=[]; index={}
        for i in range(n):
            if v in index:
                begin=index[v]
                return history[begin+(n-begin)%(i-begin)]
            index[v]=i
            history.append(v)
            v=max(0,((v+step)&65535)-armor)
        return v
    vals=[lane(i+1,d,a) for i,(d,a) in enumerate(zip([17,19,23,29,31,37,41,43],[3,5,7,11,13,17,19,23]))]
    total=sum(v*(3 if i>=4 else 1)<<(16*(i%4)) for i,v in enumerate(vals))
    return (total+2**63)%2**64-2**63

def leaf(n):
    # Independent affine exponentiation. f(s+1,10) = 37*s+27.
    r=n; a,b=37,27
    while n>0:
        if n&1: r=wrap(a*r+b)
        a,b=wrap(a*a),wrap(a*b+b);n>>=1
    return r
def divisions(n):
    # Signed recurrence split at the origin into runs of 7 equal residues.
    def sum7(start,count):
        groups,tail=divmod(count,7)
        return (groups*sum((start+43*j)//7 for j in range(7))
                +7*43*groups*(groups-1)//2
                +sum((start+43*j)//7+43*groups for j in range(tail)))
    m=(n+42)//43
    return wrap(sum7(43*m-n,n-m)-sum7(n-43*(m-1),m))
def classes():
    data=(root/'bench/feedback.gy').read_text('ascii')
    loop='for i in 0..n { x = step(x, delta, shield); }'
    assert data.count(loop)==1
    counted=data.replace(loop,'var cnt:i64=0; for i in 0..n { x=step(x,delta,shield); cnt=cnt+1; }')
    yield 'feedback',data,1000000,checksum,['new','stable']
    yield 'counter',counted,1000000,checksum,['new','noResident','stable']
    # The extra scalar is observable and depends on the loop's induction value.
    live=counted.replace('cnt=cnt+1;', 'cnt=cnt+i;').replace('return lo + hi * 3;', 'return lo + hi * 3 + cnt;')
    assert live.count('cnt=cnt+i;')==1 and live.count('+ cnt;')==1
    yield 'live',live,1000000,lambda n:wrap(checksum(n)+n*(n-1)//2),['new','noResident','stable']
    yield 'inline','''fn blend(a:i64,b:i64)->i64 { return a*37-b; }
fn main(n:i64)->i64{var v=n;for i in 0..n {v=blend(v+1,10);}return v;}''',3000000,leaf,['new','noInline','stable']
    yield 'divisor','''fn main(n:i64)->i64{let d=7;var q=0;
for i in 0..n {q=q+((i*43-n)/d);}
return q;}''',4000000,divisions,['new','noLoop','noLoopDiv','stable']
    yield 'late','''fn main(n:i64)->i64{
let a=n+1;let b=n+2;let c=n+3;let d=n+4;let e=n+5;let f=n+6;let g=n+7;
var s=0;
for i in 0..n {s=s+(i*i);}
return s+a+b+c+d+e+f+g;}''',6000000,lambda n:wrap(n*(n-1)*(2*n-1)//6+n*7+28),['new','noPromote','stable']
    yield 'invariant','''fn main(n:i64)->i64{
var x=7;
for i in 0..n {x=x+(i*((n+3)*(n-7)));}
return x;}''',5000000,lambda n:wrap(7+n*(n-1)//2*(n+3)*(n-7)),['new','noHoist','stable']
    yield 'scaled','''fn main(n:i64)->i64{
var x=0;
for i in 0..n {x=x+(i*(((n+1)*(n-11)+3)/97));}
return x;}''',4000000,lambda n:wrap(n*(n-1)//2*(((n+1)*(n-11)+3)//97)),['new','noHoist','stable']
    yield 'conditional','''fn main(n:i64)->i64{
var s="start";var k=0;
for i in 0..n {if i%2==0{s=str_concat(s,"x");}else{s=str_concat(s,"y");} k=k+1;}
return byte_len(s)+k;}''',3000,lambda n:5+2*n,['new','noBuilder','stable']

def quartiles(a):
    xs=sorted(a)
    def value(q):
        k=(len(xs)-1)*q; i=int(k)
        return round(xs[i]+(xs[min(i+1,len(xs)-1)]-xs[i])*(k-i),6)
    return [value(q) for q in (.25,.5,.75)]
def clocks(samples):
    return dict(build=quartiles([s[0]/1e6 for s in samples]),
                process=quartiles([s[1]/1e6 for s in samples]),
                compute=quartiles([s[2]*1000/s[3] for s in samples]))
def measure(exe,n,want,timed):
    begin=perf_counter_ns()
    r=invoke([exe,str(n)],work)
    elapsed=perf_counter_ns()-begin
    lines=r.stdout.splitlines()
    assert len(lines)==1+int(timed) and int(lines[0])==want,(exe.name,n,want,lines)
    if not timed: return elapsed
    t,f=map(int,lines[1].split())
    assert t>=0 and f>0
    return t,f
def digest(p): return sha256(p.read_bytes()).hexdigest()
def build(tag,label,timed):
    compiler,src,n,want=trials[tag]
    out=work/(tag+label+suffix)
    before=perf_counter_ns()
    r=invoke([compiler,'build',src,'-o',out,*(['--timed'] if timed else [])],work)
    elapsed=perf_counter_ns()-before
    assert json.loads(r.stdout)=={'ok':True}
    return out,elapsed
def report(label,value):
    print('BACKEND_'+label+' '+json.dumps(value,separators=(',',':')),flush=True)
def body(image,fn):
    span=fn['machine']['body']
    return image[span['start']:span['end']]
def run_benchmark(args):
    switches=dict(noResident=['resident'],noInline=['inline'],noLoop=['loop'],
                  noLoopDiv=['loop','divide'],noPromote=['promote'],noHoist=['hoist'],
                  noBuilder=['builder'])
    compilers=policies(work,switches)
    compilers['new']=cc
    if args.stable:
        compilers['stable']=args.stable.resolve()
        assert invoke([compilers['stable'],'--version'],work).stdout.strip()==b'0.2.0-preview.15'
    cpu=os.environ.get('PROCESSOR_IDENTIFIER','unreported')
    if not win:
        cpu=next((s.split(':',1)[-1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines()
                  if s.startswith('model name')),'unreported')
    meta=dict(target=host,os=platform.system()+' '+platform.release(),cpu=cpu,
              repeat=args.repeat,orderSeed=61,columns=['compile_ns','process_ns','ticks','ticks_per_second'],
              compilers={k:digest(v) for k,v in compilers.items()},disabled=switches,
              timing='New ordinary build including startup, fresh process, separate warmed timed build. All results checked.')
    raw={};measurements={};images={};code={};tags=[]
    for title,text,size,oracle,versions in classes():
        if args.only and title not in args.only: continue
        src=work/(title+'.gy')
        src.write_bytes(text.encode())
        expected={k:oracle(k) for k in (0,1,17,333,size)}
        for name in versions:
            if name not in compilers: continue
            tag=title+'_'+name
            trials[tag]=(compilers[name],src,size,expected[size])
            exe,_=build(tag,'-ordinary',False)
            timed,_=build(tag,'-timed',True)
            for n,want in expected.items(): measure(exe,n,want,False)
            measure(timed,size,expected[size],True)
            functions=json.loads(invoke([compilers[name],'inspect',src,'--symbols'],work).stdout)['functions']
            fragment=body(exe.read_bytes(),functions[0])
            item=dict(size=size,checksum=str(expected[size]),source=digest(src),
                      imageBytes=exe.stat().st_size,sha256=digest(exe),bodyBytes=len(fragment),
                      ir=functions[0]['machine'].get('ir'))
            if title in ('feedback','counter','live'):
                binary=inspect_loop(exe,bytes.fromhex('660ffdc1660fd9c2'))
                item.update({k:binary[k] for k in ('loopHex','loopBytes','calls')})
                if name=='new': assert item['loopBytes']<=32 and item['calls']==0,item
            else:
                item['bodyHex']=fragment.hex()
            code[tag]=item
            report('CODE',[tag,item])
            measurements[tag]=timed
            images[tag]=digest(exe)
            raw[tag]=[];tags.append(tag)
    assert tags
    report('META',meta)
    order=[];rng=random.Random(meta['orderSeed'])
    for j in range(args.repeat):
        names=tags[:];rng.shuffle(names)
        order.append([tags.index(t) for t in names])
        for tag in names:
            n,want=trials[tag][2:]
            exe,build_ns=build(tag,'-'+str(j),False)
            assert digest(exe)==images[tag],tag
            process_ns=measure(exe,n,want,False)
            ticks,freq=measure(measurements[tag],n,want,True)
            raw[tag].append([build_ns,process_ns,ticks,freq])
            release_executable(exe)
    stats={t:clocks(raw[t]) for t in tags}
    for t in tags: report('RAW',[t,raw[t]])
    report('ORDER',dict(tags=tags,indices=order))
    report('SUMMARY',stats)
    return dict(metadata=meta,raw=raw,code=code,order=dict(tags=tags,indices=order),quartiles_ms=stats)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repeat',type=int,default=21)
    parser.add_argument('--stable',type=Path)
    parser.add_argument('--save',type=Path)
    parser.add_argument('--only',nargs='+',choices=[c[0] for c in classes()])
    args=parser.parse_args()
    if args.repeat<1 or args.repeat>100: parser.error('repeat must be from 1 to 100')
    trials={}
    with TemporaryDirectory(dir=root/'build',prefix='backend-') as t:
        work=Path(t)
        data=run_benchmark(args)
    if args.save:
        with args.save.open('x',encoding='utf8',newline='\n') as f:
            f.write(json.dumps(data,separators=(',',':'))+'\n')
