"""Generated data-flow, liveness and escape tests with independent oracles."""
from pathlib import Path
from tempfile import TemporaryDirectory
from random import Random
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke,policies,inspect_loop

count=0
serial=0
def check(ok,detail=''):
    global count
    assert ok,detail
    count+=1
def build(compiler,source):
    global serial
    path=work/'case.gy'
    path.write_bytes(source.encode())
    serial+=1
    out=work/(str(serial)+suffix)
    invoke([compiler,'build',path,'-o',out],work)
    index=json.loads(invoke([compiler,'inspect',path,'--symbols'],work).stdout)
    return out,{f['name']:f['machine']['ir'] for f in index['functions']}
def run(out,*args,code=0):
    done=invoke([out,*map(str,args)],work,code)
    return done.stdout.replace(b'\r\n',b'\n'),done.stderr
def wrap(x): return (x+2**63)%2**64-2**63
def calc(x,op,y):
    if op=='/': return (-1 if (x<0)!=(y<0) else 1)*(abs(x)//abs(y))
    if op=='%': return x-calc(x,'/',y)*y
    return wrap({'+':x+y,'-':x-y,'*':x*y,'&':x&y,'|':x|y,'^':x^y,
                 '<<':x<<(y&63),'>>':x>>(y&63),'>>>':(x%(2**64))>>(y&63)}[op])
def dump(values):
    return b''.join(str(v).encode()+b'\n' for v in values)

def generate(rng,name,size):
    # Observe every home after leaving the loop, including evicted locals.
    # Bodies contain carries, repeated reads and reordered operands.
    initial=[rng.randrange(-2**63,2**63) for _ in range(size)]
    mutations=[];expressions=[]
    for _ in range(9):
        dst,a,b,c=[rng.randrange(size) for _ in range(4)]
        if rng.randrange(3)==0: b=dst
        op1=rng.choice(['+','-','*','^','&','|','<<','>>','>>>','/','%'])
        op2=rng.choice(['+','-','*','^','&','|','<<','>>','>>>'])
        d=rng.choice([3,7,-13,127,128,512,1000003,2**62+1,-2**63])
        rhs=str(d) if op1 in ('/','%') else f'a{b}'
        mutations.append((dst,a,b,c,op1,op2,d))
        expressions.append(f'a{dst}=(a{a}{op1}{rhs}){op2}(a{c}+(n*17+3));')
    def reference(n):
        a=initial[:]
        for _ in range(n):
            for dst,left,b,c,op1,op2,d in mutations:
                right=d if op1 in ('/','%') else a[b]
                intermediate=wrap(calc(a[left],op1,right))
                a[dst]=calc(intermediate,op2,wrap(a[c]+n*17+3))
        return a+[max(0,n)]
    init=''.join(f'var a{i}={x};' for i,x in enumerate(initial))
    body=''.join(expressions)
    show=''.join(f'print(a{i});' for i in range(size))+'print(it);'
    if rng.randrange(2): loop='while (it<n){'+body+'it+=1;}'
    else: loop='for i in 0..n{'+body+'it+=1;}'
    return 'fn '+name+'(n:i64){'+init+'var it=0;'+loop+show+'}',reference

def byte_loops(plain):
    # All loads, stores and traps are observable. The inputs can alias at
    # run time. The direct path provides an independent control for the IR.
    body="""fn run(dst:[]mut u8,src:[]u8,n:i64,off:i64)->i64 {
        var sum=0;
        for i in 0..array_len(src) {
            let before=src[i];
            dst[i]=(before*17+i+off)&255;
            sum+=src[i]+dst[i];
        }
        for j in 0..n {
            let t=src[(n-j-1)];
            dst[j]=(t^off)&255;
            sum=(sum*65537)^dst[j];
        }
        return sum;
    }
    fn main(n:i64,off:i64,alias:i64)->i64 {
        let a=bytes(n); let b=bytes(n);
        for i in 0..array_len(a) { a[i]=(i*i*17+9)&255; }
        if alias==0{return run(b,a,n,off);}
        return run(a,a,n,off);
    }"""
    pair=[]
    for compiler in (cc,plain):
        out,index=build(compiler,body)
        check(index['run']['scheduledLoops']==(2 if compiler==cc else 0),index)
        pair.append(out)
    for n in (0,1,2,31,63,257,8193):
        for alias in (0,1):
            off=wrap(n*1307-73)
            a=[(i*i*17+9)&255 for i in range(n)]
            b=a if alias else [0]*n
            total=0
            for i in range(n):
                b[i]=(a[i]*17+i+off)&255
                total+=a[i]+b[i]
            for j in range(n):
                b[j]=(a[n-j-1]^off)&255
                total=wrap(total*65537)^b[j]
            for out in pair:
                check(run(out,n,off,alias)[0]==dump([total]),(n,alias,total))

    # Distinct extents, negative starts, non-unit offsets, changing write
    # values and nested index expressions must keep their original traps.
    for lo,hi,access in [
        ('0','array_len(a)','b[i]=a[i];'),
        ('0','array_len(a)','a[i]=b[i];'),
        ('0','array_len(a)','a[i]=a[i+1];'),
        ('-1','array_len(a)','a[i]=1;'),
        ('0','array_len(a)','a[i]=i+254;'),
        ('0','array_len(a)','a[i]=a[b[i]];'),
        ('0','array_len(a)+1','a[i]=a[i];'),
        ('0','array_len(a)','a[i]=i-1;'),
        ('0','array_len(a)','a[i]=a[i]+257;'),
        ('0','array_len(a)','a[i]=a[i-1];')]:
        src='fn main(n:i64)->i64{let a=bytes(n); let b=bytes(n-1); for i in '+lo+'..'+hi+'{'+access+'}return 1;}'
        out,index=build(cc,src)
        check(index['main']['scheduledLoops']==1,(src,index))
        ref,_=build(plain,src)
        trap=run(out,5,code=2)[1]
        check(trap.startswith(b'R007 ') and trap==run(ref,5,code=2)[1],(src,trap))

    # A zero-trip loop must not trap on the value or the index.
    body='fn main(n:i64)->i64{let a=bytes(n);for i in 2..array_len(a){a[i]=256;}return n;}'
    out,index=build(cc,body)
    check(index['main']['scheduledLoops']==1,index)
    for n in range(3): check(run(out,n)[0]==dump([n]),n)
    check(run(out,3,code=2)[1].startswith(b'R007 '))
    # Make spill/reload contend with the extended-frame address register.
    args=','.join('v'+str(i) for i in range(40))
    terms='+'.join('v'+str(i) for i in range(40))
    vals=','.join(map(str,range(40)))
    source='fn wide('+args+':i64,a:[]mut u8)->i64{var x=0;for i in 0..array_len(a){'+\
           'a[i]=('+terms+'+i)&255;x+=a[i];}return x;}fn main(n:i64)=wide('+vals+',bytes(n))'
    out,index=build(cc,source)
    check(index['wide']['scheduledLoops']==1,index)
    check(run(out,101)[0]==dump([sum((sum(range(40))+i)&255 for i in range(101))]),index)

with TemporaryDirectory(dir=root/'build',prefix='loops-') as name:
    work=Path(name)
    prof=policies(work,dict(plain=['loop'],noHoist=['hoist'],noPromote=['promote'],immutable=['builder'],calls=['inline']))
    byte_loops(prof['plain'])
    rng=Random(711001)
    records=0
    for batch in range(4):
        cases=[generate(rng,f'f{i}',rng.randint(3,19)) for i in range(14)]
        sizes=[-1,0,1,2,5,13]
        source='\n'.join(p[0] for p in cases)+'\nfn main(){'
        expected=[]
        for n in sizes:
            for i,(_,model) in enumerate(cases):
                expected.extend(model(n))
                source+=f'f{i}({n});'
        source+='}'
        records+=len(expected)
        for compiler in [cc,prof['plain'],prof['noHoist'],prof['noPromote']]:
            out,index=build(compiler,source)
            for i in range(len(cases)):
                stats=index[f'f{i}']
                check(stats['scheduledLoops']==int(compiler!=prof['plain']),(i,stats,cases[i][0]))
                if compiler==cc: check(stats['flags']&8,stats)
            result,stderr=run(out)
            actual=list(map(int,result.splitlines()))
            if actual!=expected:
                j=next((j for j,(a,b) in enumerate(zip(actual,expected)) if a!=b),-1)
                raise AssertionError((batch,compiler.name,j,actual[j],expected[j]))
            check(not stderr)
    fb=(root/'bench/feedback.gy').read_text('utf8')
    needle='for i in 0..n { x = step(x, delta, shield); }'
    assert fb.count(needle)==1
    original,_=build(cc,fb)
    inputs=[-1,0,1,3,5003,1000000]
    expected={n:int(run(original,n)[0]) for n in inputs}
    check(expected[1000000]==7739537090569611174)
    for body in ['x = step(x, delta, shield);cnt+=1;',
                 'cnt=cnt+1;x=(step((x),delta,(shield)));',
                 'let q=i+1;x=step(x,delta,shield);cnt=q;',
                 'cnt+=1;x=step(x, delta, shield);']:
        text=fb.replace(needle,'var cnt=0; for i in 0..n{'+body+'} assert(cnt==max(0,n));')
        out,index=build(cc,text)
        info=inspect_loop(out,bytes.fromhex('660ffdc1660fd9c2'))
        check(index['main']['scheduledLoops']==1 and index['main']['flags']&4,index)
        check(info['calls']==0 and info['loopBytes']<=45,info)
        for n in inputs: check(int(run(out,n)[0])==expected[n])
    other=fb.replace(needle,'var a=0; var k=0;while n>a {k+=3; x=step(x,delta,shield);a+=2;} assert(k==3*((max(n,0)+1)/2));')
    app,index=build(cc,other)
    check(index['main']['flags']&4,index)
    for n in (0,1,3,100): check(run(app,n)==run(original,(n+1)//2))
    # Two independent verified register leaves, four immutable operands and
    # two accumulators. Different physical XMM assignments, all outputs live.
    source=fb[:fb.index('fn main')]+'''
fn main(n:i64){
    var x=[70000;8];var y=[-9;8]
    let a=[3;8];let b=[1;8];let c=[17;8];let d=[5;8]
    for j in 0..n{x=step(x,a,b);y=step(y,c,d)}
    print(x[3]);print(y[0])
}'''
    out,index=build(cc,source)
    check(index['main']['flags']&4,index)
    for n in [-3,0,1,2,97,5000]:
        x,y=70000,-9
        for i in range(n):
            x=max(0,(x+3)%65536-1);y=max(0,(y+17)%65536-5)
        check(run(out,n)[0]==dump([x,y]),(n,x,y))
    # Use the scalar result of an input array and verify true fallback.
    for change in ('x=step(x,x,shield);','x=step(x,delta,shield);print(x[0]);',
                   'x=step(x,delta,shield);if i==2{break;}',
                   'x=step(x,delta,shield);let z=x[i];'):
        out,index=build(cc,fb.replace(needle,'for i in 0..n{'+change+'}'))
        check(not index['main']['flags']&4,index)
        if 'x[i]' in change: check(run(out,10,code=2)[1].startswith(b'R007 '))
    # Compose small pure functions by value ID. Independent inline/no-inline
    # and unscheduled controls all have identical observable results.
    leafs="""fn step_a(x,y:i64)=(x*37-y)^(x>>>21)
fn step_b(a,b,c,d,e,f,g,h:i64)=a-b+c-d+e-f+g-h
fn step_c(x:i64)=(x/-37)+(x%7)
fn id(x:i64)=x
fn zero()=0
"""
    body="""fn run(n,initial:i64) {
        var s=initial
        var t=0
        for i in 0..n {
            s=step_a(s+1,10)
            t+=step_b(i,s,s+2,i+3,8,t,i,4)
            s=step_a(step_c(t),id(s+zero()))
        }
        print(s);print(t)
    }
    fn main(n,x:i64){run(n,x)}
    """
    def model(n,x):
        t=0
        for i in range(n):
            a=wrap(x+1)
            x=wrap(wrap(a*37-10)^calc(a,'>>>',21))
            t=wrap(t+wrap(i-x+(x+2)-(i+3)+8-t+i-4))
            a=wrap(calc(t,'/',-37)+calc(t,'%',7))
            x=wrap(wrap(a*37-x)^calc(a,'>>>',21))
        return dump([x,t])
    for src in (leafs+body,body+leafs):
        for compiler in (cc,prof['plain'],prof['calls']):
            out,index=build(compiler,src)
            info=index['run']
            check(info['scheduledLoops']==int(compiler==cc),info)
            check(info['inlinedCalls']==(0 if compiler==prof['calls'] else 6),info)
            for n,x in ((-5,17),(0,-1),(1,-2**63),(2,2**63-1),(37,123),(93,809527)):
                check(run(out,n,x)[0]==model(n,x),(compiler,n,x,info))
    # Expansion is bounded by the schedule capacity. The ordinary checked
    # lowering remains valid even if a legal pre-expansion body outgrows it.
    repeated='fn wide(x:i64)='+('+'.join(['x']*12))+'\nfn main(n:i64){var v=n;for i in 0..n{'+'v=wide(v);'*48+'}v}'
    out,index=build(cc,repeated)
    check(index['main']['scheduledLoops']==0,index)
    check(int(run(out,1)[0])==wrap(12**48))
    for source,want,status in [
        ('fn tick(x:i64){print(x);x+1} fn main(){var x=1;for i in 0..3{x=tick(x)}x}',b'1\n2\n3\n4\n',0),
        ('fn tick(x:i64)=1/x\nfn main(){var x=1;for i in 0..3{x=tick(x-1)}x}',b'',2),
        ('fn tick(a,b:i64)=b+a\nfn mark(x:i64){print(x);x}fn main(){var x=0;for i in 0..2{x=tick(mark(i),mark(i+3))}x}',b'0\n3\n1\n4\n5\n',0)]:
        out,index=build(cc,source)
        check(index['main']['scheduledLoops']==0,index)
        result,err=run(out,code=status)
        check(result==want and (not status or err.startswith(b'R001 ')),(result,err))
    combo=fb.replace(needle,'var k=0;for i in 0..n {x=step(x,delta,shield);k=bump(k,1);}assert(k==max(0,n));')
    out,index=build(cc,combo+'\nfn bump(x,y:i64)=x+y\n')
    check(index['main']['flags']&4 and index['main']['inlinedCalls']==2,index)
    for n in inputs: check(int(run(out,n)[0])==expected[n])
    # Invariant prefix, unrelated statements, conditions and a later write.
    text='''fn main(n:i64){
        var s="시작"
        let old=s
        var k=0
        for i in 0..n{
            if i%3==0{continue}
            if i%2==0{s=(str_concat((s),"a"))}else{s=str_concat(s,"🙂")}
            k+=1
        }
        print(old);print(k);print(codepoint_count(s));print(byte_len(s))
    }'''
    out,index=build(cc,text)
    check(index['main']['flags']&2,index)
    plain,ref=build(prof['immutable'],text)
    check(not ref['main']['flags']&2,ref)
    for n in (-1,0,1,2,13,43,200000):
        v='시작'+''.join('a' if i%2==0 else '🙂' for i in range(n) if i%3)
        want='시작\n'.encode()+dump([len(v)-2,len(v),len(v.encode())])
        check(run(out,n)[0]==want)
        if n<100: check(run(plain,n)==run(out,n))
    check(run(plain,200000,code=2)[1].startswith(b'R014 '))
    for test in ['let old=s;','if s=="a"{break;}','print(s);','let k=byte_len(s);',
                 'if i==2{s="earlier"}','let saved=box(s);','let d=str_concat(s,s);',
                 'if true{let t=s;}','if i==1{return s}']:
        fn='struct Box{v:str} fn box(x:str)=Box(x);fn build(n:i64)->str{var s="a";for i in 0..n{'+test+'s=str_concat(s,"b");}s}fn main(){print(build(4))}'
        out,index=build(cc,fn)
        ref,_=build(prof['immutable'],fn)
        check(not index['build']['flags']&2,(test,index))
        check(run(out)==run(ref))
    print(json.dumps(dict(host=host,passed=count,generatedValues=records,seed=711001)))
