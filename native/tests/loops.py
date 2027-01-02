"""Generated data-flow, liveness and escape tests with independent oracles."""
from pathlib import Path
from tempfile import TemporaryDirectory
from random import Random
import json,re,sys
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
    invoke([compiler,'dev','build',path,'-o',out],work)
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
    if rng.randrange(2): loop='while (it<n){'+body+'it=it+(1);}'
    else: loop='for i in 0..n{'+body+'it=it+(1);}'
    return 'fn '+name+'(n:i64)->unit{'+init+'var it=0;'+loop+show+'}',reference

def extrema(plain):
    # Independent arguments include repeated and unrelated differences,
    # negative results, nested selects, aliasing locals and full i64 seeds.
    cases=[
        ('dist','max(x-y,y-x)',lambda x,y:abs(x-y)),
        ('loss','min(y-x,x-y)',lambda x,y:-abs(x-y)),
        ('clipped','max(min(x-y,73),-27)',lambda x,y:max(min(x-y,73),-27)),
        ('mix','min(51-y,x-113)',lambda x,y:min(51-y,x-113)),
        ('bright','max(x,y)',max), ('dark','min(y,x)',min)]
    src=''.join('fn '+name+'(a:[]u8,b:[]u8,n:i64,s:i64)->i64{var t=s;for i in 0..n{let x=a[i];let y=b[i];t=t+('+expr+');}return t;}\n'
                for name,expr,_ in cases)
    src+="""
    fn direct(a:[]u8,b:[]u8,n:i64)->i64{
        var t=0;
        for i in 0..n{t=t-(max(a[i]-b[i],b[i]-a[i]));}
        return t;
    }
    fn highest(a:[]u8,n:i64,s:i64)->i64{
        var t=s;for i in 0..n{t=max(a[i],t);}return t;
    }
    fn low(a:[]u8,n:i64,s:i64)->i64{
        var t=s;for i in 0..n{t=min(t,a[i]);}return t;
    }
    fn bound(a:[]u8,n:i64,s:i64)->i64{
        var t=0;for i in 0..n{t=t+(min(a[i],s));}return t;
    }
    fn main(n:i64,s:i64)->unit{
        let a=bytes(n);let b=bytes(n);
        for i in 0..n{a[i]=i&255;b[i]=(i>>8)&255;}
        print(highest(a,n,s));print(low(a,n,s));print(bound(a,n,s));print(direct(a,b,n));
    """+''.join(f'print({name}(a,b,n,s));' for name,_,_ in cases)+'}'
    out,index=build(cc,src)
    ref,_=build(plain,src)
    for name in ['direct','bound']+[name for name,_,_ in cases]:
        check(index[name]['flags']&4,(name,index[name]))
    for name in ('highest','low'):
        check(index[name]['scheduledLoops']==1,(name,index[name]))
    for i,n in enumerate([*range(34),63,257,65536,65543]):
        s=[-2**63,2**63-1,-1,0,3,255,256][i%7]
        pairs=[(k&255,(k>>8)&255) for k in range(n)]
        xs=[s]+[x for x,y in pairs]
        expected=[max(xs),min(xs),wrap(sum(min(x,s) for x,y in pairs)),-sum(abs(x-y) for x,y in pairs)]
        expected+=[wrap(s+sum(fn(x,y) for x,y in pairs)) for _,_,fn in cases]
        check(run(out,n,s)==run(ref,n,s)==(dump(expected),b''),(n,s,expected,run(out,n,s)))
    src="""fn touch(b:[]mut u8,x:i64)->i64{b[0]=b[0]*10+x;return x;}
    fn main()->unit{let b=bytes(1);print(min(touch(b,1),touch(b,2)));print(b[0]);
    print(max(-9223372036854775808,9223372036854775807));}"""
    out,_=build(cc,src)
    check(run(out)==(dump([1,12,2**63-1]),b''))
    src='fn main(n:i64)->unit{let b=bytes(n);print(min(b[n],b[-1]));}'
    out,_=build(cc,src)
    ref,_=build(plain,src)
    trap=run(out,5,code=2)[1]
    check(trap.startswith(b'R007 ') and trap==run(ref,5,code=2)[1],trap)

def packed_loops(plain):
    # Each function has one loop. A packed prefix must be present in the
    # actual function, and the residual scalar body must keep every tail.
    reducers=[
        ('plus','z=z+(b[i]);',lambda z,x:z+x),
        ('repeat','z=z+(b[i]);z=z+(b[i]);',lambda z,x:z+x+x),
        ('twice','z=z+(b[i]+b[i]);',lambda z,x:z+x+x),
        ('negative','z=z+(-b[i]);',lambda z,x:z-x),
        ('diff','z=z-(b[i]-(b[i]^19));',lambda z,x:z-x+(x^19)),
        ('mixed','z=z-(b[i]);z=z+(b[i]^19);',lambda z,x:z-x+(x^19)),
        ('minus','let v=b[i];z=z-v;',lambda z,x:z-x),
        ('swap','z=flip(b[i])+z;',lambda z,x:z+(x^83)),
        ('either','z=b[i]|z;',lambda z,x:z|x),
        ('parity','z=z^(b[i]&s);',lambda z,x:z^(x&s)),
        ('both','z=z&b[i];',lambda z,x:z&x)]
    src='fn flip(x:i64)->i64 { return (x^83); }\n'
    for name,body,_ in reducers:
        src+='fn '+name+'(b:[]u8,lo:i64,hi:i64,s:i64)->i64{var z=s;for i in lo..hi{'+body+'}return z;}\n'
    src+="""
    fn paint(b:[]mut u8)->unit{
        for i in 0..array_len(b){ b[i]=(13*i+(i>>>7)+19)&255; }
    }
    fn pair(b:[]u8,lo:i64,hi:i64,s:i64)->unit{
        var x=s;var y=0;
        for j in lo..hi{let a=b[j];x=x+a;y=y^a;}
        print(x);print(y);
    }
    fn main(n:i64,lo:i64,hi:i64,s:i64)->unit{
        let b=bytes(n);paint(b);
        pair(b,lo,hi,s);
    """+''.join(f'print({name}(b,lo,hi,s));' for name,_,_ in reducers)+'}'
    out,index=build(cc,src)
    ref,_=build(plain,src)
    for name in ['paint','pair']+[name for name,_,_ in reducers]:
        check(index[name]['flags']&4 and index[name]['scheduledLoops']==1,(name,index[name]))
    report=json.loads(invoke([cc,'inspect',work/'case.gy','--symbols'],work).stdout)
    bounds=next(f for f in report['functions'] if f['name']=='plus')['machine']['body']
    code=out.read_bytes()[bounds['start']:bounds['end']]
    # A high base or index register adds a REX prefix after F3.
    for pattern in (rb'\xf3[\x40-\x4f]?\x0f\x6f',rb'\x66\x0f\xf6',
                    rb'\x66\x0f\xd4',rb'\x0f\xb6'):
        check(re.search(pattern,code),(pattern,code.hex()))
    for size in [*range(34),47,48,49,63,129,255,65534,65535,65536,65553,262149]:
        lo=size%11
        hi=size+lo
        n=hi+(size%3)
        s=[2**63-1,-2**63,0x7934,0,-1][size%5]
        data=[(13*i+(i>>7)+19)&255 for i in range(lo,hi)]
        parity=0
        for v in data: parity^=v
        expected=[wrap(s+sum(data)),parity]
        for _,_,fold in reducers:
            z=s
            for v in data: z=wrap(fold(z,v))
            expected.append(z)
        check(run(out,n,lo,hi,s)==run(ref,n,lo,hi,s)==(dump(expected),b''),(n,lo,hi,s))
    for args in [(128,73,42,87),(20,-1,-2,32),(0,5,5,1)]:
        check(run(out,*args)==run(ref,*args),args)
    for args in [(77,0,78,1),(130,-1,99,0),(70,2,2**63-1,5)]:
        trap=run(out,*args,code=2)[1]
        check(trap.startswith(b'R007 ') and trap==run(ref,*args,code=2)[1],(args,trap))

    # A store followed by a load through another binding must observe it
    # if the views are identical. Check every outside byte too.
    source="""fn apply(dst:[]mut u8,src:[]u8,n:i64)->i64{
        var result=53;
        for j in 3..n{dst[j]=src[j]^61;result=result+src[j];}
        return result;
    }
    fn main(n:i64,alias:i64)->unit{
        let a=bytes(n+5);let b=bytes(n+5);
        for j in 0..array_len(a){a[j]=(j*13+9)&255;b[j]=99;}
        if alias==1{print(apply(a,a,n));}else{print(apply(b,a,n));}
        for j in 0..array_len(a){print(a[j]);print(b[j]);}
    }"""
    out,index=build(cc,source)
    ref,_=build(plain,source)
    check(index['apply']['flags']&4,index)
    for n in (0,2,3,18,19,20,34,35,36,128):
        for alias in (0,1):
            a=[(j*13+9)&255 for j in range(n+5)];b=[99]*len(a)
            dst=a if alias else b
            for j in range(3,n): dst[j]=a[j]^61
            expected=[53+sum(a[3:n])]+[x for row in zip(a,b) for x in row]
            check(run(out,n,alias)==run(ref,n,alias)==(dump(expected),b''),(n,alias))

    # Unsupported dependences or information loss must not set the vector
    # flag. Exercise real values beyond the first 16-bit induction wrap.
    for body in ('z=z*3+b[i];','z=b[i]-z;','z=z+(b[i]);b[i]=z&255;',
                 'z=z+(b[i]);z=z^b[i];','z=z+(b[i/2]);','z=z+(b[i]+256);',
                 'z=z+(b[i]^((i>>9)&255));','z=z+(((b[i]+i)>>4)&255);',
                 'z=z+(b[i]^(i&255));b[i]=b[i-1];',
                 'z=z+(b[i]);if b[i]==7{return z;}', 'b[i]=0;if b[i]==7{return z;}z=z+(b[i]);'):
        source='fn hold(b:[]mut u8)->i64{var z=7;for i in 1..array_len(b){'+body+'}return z;}'\
               'fn main(n:i64)->i64{let a=bytes(n);for i in 0..n{a[i]=i&255;}return hold(a);}'
        out,index=build(cc,source)
        ref,_=build(plain,source)
        check(not index['hold']['flags']&4,(body,index))
        check(run(out,65703)==run(ref,65703),body)

def conditional_loops(plain):
    # Check every comparison in both operand orders. A single program
    # exposes the first hit, a completed prefix, both arms of a reduction
    # and the live counter after a while break. No timing assertions.
    from operator import eq,ne,lt,le,gt,ge
    ops=[('==',eq),('!=',ne),('<',lt),('<=',le),('>',gt),('>=',ge)]
    src="""fn match(x:i64,y:i64)->bool { return x==y; }
    fn hold(b:[]mut u8)->i64{var z=7;for i in 1..array_len(b){if b[i]==7{return z;}z=z+b[i];}return z;}
    fn first(a:[]u8,t:i64)->i64{
        for k in 0..array_len(a){if match(a[k],t){return k;}}return -1;
    }
    fn score(a:[]u8,s:i64)->i64{
        var z=s;
        for k in 0..array_len(a){let x=a[k];if x<112{z=z+(x+71);}else{z=z+(300-x);}}return z;
    }
    fn skip(a:[]u8,t:i64,s:i64)->i64{
        var z=s;for k in 0..array_len(a){if a[k]<=t{continue;}z=z+a[k];}return z;
    }
    fn competing(a:[]u8,t:i64)->i64{
        for k in 0..array_len(a){
            if a[k]==t{return k*2;}if a[k]>217{return k*2+1;}
        }return -1;
    }
    """
    calls=['hold(a)','first(a,t)','score(a,s)','skip(a,t,s)','competing(a,t)']
    # The byte identity of AND must never mask a full-width i64 seed
    # when the very first lane returns. Include a nonzero initial index.
    for j,op in enumerate('&|^'):
        src+=f"""
        fn fold{j}(a:[]u8,t:i64,s:i64)->i64{{
            var z=s;
            for k in 2..array_len(a){{if a[k]==t{{break;}}z=z{op}a[k];}}
            return z;
        }}
        """
        calls.append(f'fold{j}(a,t,s)')
    for j,(op,_) in enumerate(ops):
        src+=f"""
        fn prefix{j}(a:[]u8,t:i64,s:i64)->i64{{
            var z=s;
            for k in 0..array_len(a){{let x=a[k]^91;if x{op}t{{return z+k;}}z=z+(x);}}
            return z;
        }}
        fn update{j}(a:[]u8,t:i64,s:i64)->i64{{
            var z=s;
            for k in 0..array_len(a){{let x=a[k];if t{op}x{{z=z+(x);}}else{{z=z-(3);}}}}
            return z;
        }}
        fn stop{j}(a:[]u8,t:i64,s:i64)->i64{{
            var k=0;var z=s;
            while k<array_len(a){{if a[k]{op}t{{z=k*17;break;}}k=k+(1);}}
            return z+k;
        }}
        """
        calls.extend(f'{mode}{j}(a,t,s)' for mode in ('prefix','update','stop'))
    src+='fn main(n:i64,t:i64,s:i64)->unit{let a=bytes(n);for i in 0..n{a[i]=(i*41+(i>>2))&255;}'
    src+=''.join('print('+c+');' for c in calls)+'}'
    out,info=build(cc,src)
    ref,_=build(plain,src)
    for call in calls:
        ir=info[call.split('(')[0]]
        check(ir['scheduledLoops']==1 and ir['flags']&4,(call,ir))
    check(info['first']['inlinedCalls']==1,info['first'])
    report=json.loads(invoke([cc,'inspect',work/'case.gy','--symbols'],work).stdout)
    raw=out.read_bytes()
    bounds={f['name']:f['machine']['body'] for f in report['functions']}
    code=raw[bounds['first']['start']:bounds['first']['end']]
    check(bytes.fromhex('660f74') in code and bytes.fromhex('660fd7') in code,code.hex())
    check(bytes.fromhex('0f94c00fb6c04885c0') not in code,code.hex())

    # Force each possible stopping lane, tails, misses, multiple matches,
    # full-width parameters and overflow of the original seed.
    inputs=[(49,(i*41+i//4)%256) for i in range(49)]
    inputs+=[(n,t) for n in (0,1,7,8,9,15,16,17,31,32,33,63,257)
             for t in (-1,0,103,255,256)]
    inputs+=[(99,-2**63),(113,2**63-1),(65553,247),(65703,7)]
    for j,(n,t) in enumerate(inputs):
        s=[-2**63,2**63-1,7,-1234][j%4]
        data=[(i*41+i//4)%256 for i in range(n)]
        pos=next((i for i,x in enumerate(data) if x==t),-1)
        cut=next((i for i,x in enumerate(data) if i>=1 and x==7),n)
        dual=next((i*2+int(x!=t) for i,x in enumerate(data) if x==t or x>217),-1)
        wanted=[7+sum(data[1:cut]),pos,wrap(s+sum(x+71 if x<112 else 300-x for x in data)),
                wrap(s+sum(x for x in data if x>t)),dual]
        for op in '&|^':
            z=s
            for x in data[2:]:
                if x==t: break
                z=calc(z,op,x)
            wanted.append(z)
        for _,compare in ops:
            z=s
            for k,x in enumerate(data):
                if compare(x^91,t):
                    z+=k
                    break
                z+=x^91
            k=next((i for i,x in enumerate(data) if compare(x,t)),n)
            wanted.extend((wrap(z),wrap(s+sum(x if compare(t,x) else -3 for x in data)),
                           wrap(s+n) if k==n else k*18))
        check(run(out,n,t,s)==run(ref,n,t,s)==(dump(wanted),b''),(n,t,s,wanted))

def control_edges(plain):
    # A branch can skip an invalid read, enter the other arm after a
    # pure call expanded or take a continue before the written increment.
    src="""fn match(x:i64,t:i64)->bool { return x==t; }
    fn windows(a:[]u8,t:i64)->i64{
        var z=3;let n=array_len(a);
        for i in 0..n{
            if i==0 || (i+1<n && match(a[i+1],t)) {continue;}
            if !(a[i-1]>t || i<3) && a[i]!=t {z=z+a[i];}
            else { if a[i]==t {if z>10{return z-i;}else{z=z+2;}}
            else {z=z-3;} }
        }return z;
    }
    fn advance(a:[]u8,t:i64)->i64{
        var i=0;var z=0;
        while i<array_len(a){
            let v=a[i];if v==t {i=i+2;continue;}
            if i>57 {break;}z=z+v;i=i+1;
        }return z+17*i;
    }
    fn stores(a:[]mut u8,t:i64)->unit{
        for i in 0..array_len(a){
            if a[i]>t {a[i]=t;}else { if a[i]==t{break;} }
            if a[i]<t {a[i]=a[i]+1;}
        }
    }
    fn main(n:i64,t:i64)->unit{
        let a=bytes(n);for i in 0..n{a[i]=(3*i+1)&15;}
        print(windows(a,t));print(advance(a,t));
        stores(a,t);for k in 0..array_len(a){print(a[k]);}
    }"""
    out,info=build(cc,src)
    ref,_=build(plain,src)
    for f in ('windows','advance','stores'):
        check(info[f]['scheduledLoops']==1 and not info[f]['flags']&4,(f,info[f]))
    for n in (0,1,2,7,16,31,67):
        for t in (0,1,4,9,15,22):
            a=[(3*i+1)%16 for i in range(n)]
            z=3
            for i,v in enumerate(a):
                if i==0 or (i+1<n and a[i+1]==t): continue
                if a[i-1]<=t and i>=3 and v!=t: z+=v
                elif v==t:
                    if z>10:
                        z-=i
                        break
                    z+=2
                else: z-=3
            i=s=0
            while i<n:
                if a[i]==t: i=i+(2); continue
                if i>57: break
                s+=a[i]
                i+=1
            for j,x in enumerate(a):
                if x>t: a[j]=t
                elif x==t: break
                if a[j]<t: a[j]+=1
            check(run(out,n,t)==run(ref,n,t)==(dump([z,s+17*i]+a),b''),(n,t))

    # No work from the matching group may leak into a side exit. Guard
    # failures must run the original scalar checks at the same source site.
    src="""fn visit(a:[]u8,b:[]mut u8,lo:i64,t:i64)->i64{
        var z=13;var i=lo;
        while i<array_len(a){
            if a[i]==t {return z+i;}
            b[i]=a[i];z=z+b[i];i=i+1;
        }return z;
    }
    fn main(n:i64,m:i64,lo:i64,t:i64)->i64{
        let a=bytes(n);let b=bytes(m);for j in 0..n{a[j]=j&255;}
        let v=visit(a,b,lo,t);var z=0;
        for k in 0..m{z=z+b[k];}return v+z*97;
    }"""
    out,info=build(cc,src)
    ref,_=build(plain,src)
    check(info['visit']['flags']&4,info)
    for lo in (0,2):
        for stop in (2,7,15,16,17,31,32,33,64,65):
            n=65
            for m in (stop,n):
                want=13+98*sum(range(lo,stop))+(stop if stop<n else 0)
                check(run(out,n,m,lo,stop)==run(ref,n,m,lo,stop)==(dump([want]),b''),(m,lo,stop))
    for args in ((40,0,0,1),(40,16,0,17),(67,65,-1,0),(67,65,0,66)):
        err=run(out,*args,code=2)[1]
        check(err.startswith(b'R007 ') and err==run(ref,*args,code=2)[1],(args,err))

    # The right operand must trap only when it is actually reached.
    src="""fn main(n:i64,t:i64)->i64{
        let a=bytes(n);for j in 0..array_len(a){
            if j==t || a[j+1]!=0 {return j;}
        }return -1;
    }"""
    out,info=build(cc,src)
    ref,_=build(plain,src)
    check(info['main']['scheduledLoops']==1,info)
    for n in (1,15,16,32):
        check(run(out,n,n-1)==run(ref,n,n-1)==(dump([n-1]),b''),n)
        err=run(out,n,n,code=2)[1]
        check(err.startswith(b'R007 ') and err==run(ref,n,n,code=2)[1],(n,err))

def window_loops(plain):
    # Compare coalesced true and false edges, offset loads on both sides
    # and a dynamic bound smaller than the view. The last scalar iteration
    # distinguishes a skipped read from a real bounds failure.
    src="""fn back(a:[]u8)->i64{
        var z=0;for k in 1..array_len(a){z=z+a[k-1];}return z;
    }
    fn band(a:[]u8,t:i64)->i64{
        var z=0;for k in 0..array_len(a){
            let v=a[k];if v>t && v<=241 {z=z+v;}else{z=z-5;}
        }return z;
    }
    fn sides(a:[]u8,t:i64)->i64{
        var z=0;var k=3;while k<array_len(a){
            if a[k-3]==t || a[k]<t{z=z+1;}k=k+1;
        }return z;
    }
    fn seek(a:[]u8,t:i64)->i64{
        for k in 0..array_len(a){if a[k]==t || a[k]>240{return k;}}return -1;
    }
    fn ahead(a:[]u8,t:i64,limit:i64)->i64{
        var z=0;for k in 0..array_len(a){
            if 5+k<limit && a[k]<t && a[k+5]>=t{z=z+1;}
        }return z;
    }
    fn far(a:[]u8,t:i64)->i64{
        var z=0;for k in 0..array_len(a){
            if array_len(a)>k+131 && a[131+k]!=t {z=z+a[k];}
        }return z;
    }
    fn main(n:i64,t:i64,cap:i64)->unit{
        let a=bytes(n);for i in 0..n{a[i]=(i*53+(i>>3))&255;}
        print(back(a));print(band(a,t));print(sides(a,t));print(seek(a,t));
        print(ahead(a,t,cap));print(far(a,t));
    }"""
    out,info=build(cc,src)
    ref,_=build(plain,src)
    for f in ('back','band','sides','seek','ahead','far'):
        check(info[f]['scheduledLoops']==1 and info[f]['flags']&4,(f,info[f]))
    for n in (0,1,4,7,16,19,20,21,22,31,32,33,65,130,146,147,255,65737):
        a=[(i*53+i//8)%256 for i in range(n)]
        for j,t in enumerate((-3,0,53,134,255,2**63-1)):
            cap=n if j%2 else n-7
            expected=[sum(a[:-1]),sum(x if t<x<=241 else -5 for x in a),
                      sum(p==t or x<t for p,x in zip(a,a[3:])),
                      next((k for k,x in enumerate(a) if x==t or x>240),-1),
                      sum(a[k]<t<=a[k+5] for k in range(cap-5)),
                      sum(x for x,y in zip(a,a[131:]) if y!=t)]
            check(run(out,n,t,cap)==run(ref,n,t,cap)==(dump(expected),b''),(n,t,cap))
    src="""fn look(a:[]u8,t:i64)->i64{
        for k in 0..array_len(a){if a[k]==t || a[k+1]==t{return k;}}return -1;
    }
    fn main(n:i64,t:i64)->i64 { return look(bytes(n),t); }"""
    out,info=build(cc,src)
    ref,_=build(plain,src)
    check(info['look']['flags']&4,info)
    for n in (1,16,17,31,32,33,98):
        check(run(out,n,0)==run(ref,n,0)==(dump([0]),b''),n)
        err=run(out,n,1,code=2)[1]
        check(err.startswith(b'R007 ') and err==run(ref,n,1,code=2)[1],(n,err))

def masked_writes(plain):
    # Each arm reads the original value. Observe untouched bytes and both
    # views after a one-sided update, then after a two-sided word update.
    src="""fn limit(a:[]u8,b:[]mut u8,t:i64)->unit{
        for j in 0..array_len(a){if a[j]<t{b[j]=t;}}
    }
    fn split(a:[]u8,b:[]mut u8,t:i64)->unit{
        for j in 0..array_len(a){
            let v=a[j];if v>=t{b[j]=v>>1;}else{b[j]=v^17;}
        }
    }
    fn distance(a:[]u8,b:[]u8)->i64{
        var z=5;for j in 0..array_len(a){
            let x=a[j];let y=b[j];if x>y{z=z+(x-y);}else{z=z+(y-x);}
        }return z;
    }
    fn show(a:[]u8,b:[]u8)->unit{
        print(distance(a,b));for j in 0..array_len(a){print(a[j]);print(b[j]);}
    }
    fn main(n:i64,t:i64,same:i64)->unit{
        let a=bytes(n);let b=bytes(n);
        for j in 0..n{a[j]=(j*87+3)&255;b[j]=(13-j)&255;}
        if same==0{limit(a,b,t);}else{limit(a,a,t);}show(a,b);
        if same==0{split(a,b,t);}else{split(a,a,t);}show(a,b);
    }"""
    out,info=build(cc,src)
    ref,_=build(plain,src)
    for f in ('limit','split','distance'):
        check(info[f]['flags']&4,(f,info[f]))
    for n in (0,1,7,8,15,16,17,31,32,33,137):
        for t in (-1,0,27,133,255):
            for same in (0,1):
                a=[(j*87+3)%256 for j in range(n)]
                b=[(13-j)%256 for j in range(n)]
                def values():
                    return [5+sum(abs(x-y) for x,y in zip(a,b))]+[v for p in zip(a,b) for v in p]
                dst=a if same else b
                for j,x in enumerate(a):
                    if x<t: dst[j]=t
                want=values()
                for j,x in enumerate(a): dst[j]=x//2 if x>=t else x^17
                want+=values()
                check(run(out,n,t,same)==run(ref,n,t,same)==(dump(want),b''),(n,t,same))
    for t in (256,2**63-1):
        err=run(out,65,t,0,code=2)[1]
        check(err.startswith(b'R007 ') and err==run(ref,65,t,0,code=2)[1],(t,err))

def counted_loops(plain):
    # Vary the spelling independently of data flow. Every form updates the
    # same value and exposes the final counter, including on a zero trip.
    src='fn mix(x:i64,k:i64)->i64 { return (x^k)&255; }\n'
    forms=[
        'for j in lo..hi{@}i=max(lo,hi);',
        'while i<hi{@i=i+(1);}',
        'while hi>i{@i=1+i;}',
        'while i<array_len(a){@i=i+1;}',
        'while array_len(b)>i{@i=i+(1+0);}']
    main='fn main(n:i64,lo:i64,s:i64)->unit{let a=bytes(n);let b=bytes(n);for k in 0..n{a[k]=(k*37+11)&255;}'
    for j,loop in enumerate(forms):
        index='i' if j else 'j'
        step=f'b[{index}]=mix(a[{index}],s);z=z+(b[{index}]);'
        src+=f'fn f{j}(a:[]u8,b:[]mut u8,lo:i64,hi:i64,s:i64)->unit{{var i=lo;var z=s;'
        src+=loop.replace('@',step)+'print(i);print(z);}\n'
        main+=f'f{j}(a,b,lo,n,s);'
    src+=main+'}'
    out,info=build(cc,src)
    ref,_=build(plain,src)
    for j in range(len(forms)):
        ir=info[f'f{j}']
        check(ir['scheduledLoops']==1 and ir['flags']&4 and ir['inlinedCalls']==1,ir)
    for n in (0,1,7,8,9,15,16,17,31,32,33,67,257,65553):
        for lo in (0,3,n+2):
            s=(-2**63,-77,2**63-1)[lo%3]
            score=sum(((k*37+11)^s)&255 for k in range(lo,n))
            wanted=dump([max(lo,n),wrap(s+score)]*len(forms))
            check(run(out,n,lo,s)==run(ref,n,lo,s)==(wanted,b''),(n,lo,s))

    # A counter or bound changed in the body is not an induction proof.
    for body in ('z=z+(a[i]);i=i+(2);', 'i=i+(1);z=z+(a[i-1]);',
                 'z=z+(a[i]);i=i+(1);i=i+(1);', 'z=z+(a[i]);stop=stop-(1);i=i+(1);'):
        src='fn count(a:[]u8)->i64{var stop=array_len(a);var i=0;var z=0;while i<stop{'+body+'}return z+i;}'
        src+='fn main(n:i64)->i64{let a=bytes(n);for j in 0..n{a[j]=j&255;}return count(a);}'
        out,info=build(cc,src)
        ref,_=build(plain,src)
        check(not info['count']['flags']&4,body)
        check(run(out,263)==run(ref,263),body)

    # Traps must still point to the failing access, including when the
    # unproven view is short or the original index is negative.
    src="""fn visit(a:[]u8,b:[]mut u8,lo:i64)->i64{
        var i=lo;while i<array_len(a){b[i]=a[i];i=i+1;}return i;
    }
    fn main(n:i64,m:i64,k:i64)->i64 { return visit(bytes(n),bytes(m),k); }"""
    out,info=build(cc,src)
    ref,_=build(plain,src)
    check(info['visit']['flags']&4,info)
    for args in [(100,100,-1),(100,90,0),(100,0,12)]:
        trap=run(out,*args,code=2)[1]
        check(trap.startswith(b'R007 ') and trap==run(ref,*args,code=2)[1],(args,trap))
    # Intervening stores can alias the last store's payload, and scalar
    # writes can invalidate a saved index or value.
    for body in ('a[i]=75;b[i]=31;z=z+(a[i]);','a[i]=v;v=v+(1);z=z+(a[i]);',
                 'a[k]=43;k=i;z=z+(a[k]);', 'a[i]=i&255;z=z+(a[0]);'):
        src='fn adjust(a:[]mut u8,b:[]mut u8)->i64{var z=0;var k=0;var v=1;for i in 0..array_len(a){'+body+'}return z;}'
        src+='fn main(n:i64)->unit{let a=bytes(n);let b=bytes(n);print(adjust(a,a));print(adjust(a,b));}'
        out,_=build(cc,src)
        ref,_=build(plain,src)
        check(run(out,115)==run(ref,115),body)

def byte_loops(plain):
    # All loads, stores and traps are observable. The inputs can alias at
    # run time. The direct path provides an independent control for the IR.
    body="""fn run(dst:[]mut u8,src:[]u8,n:i64,off:i64)->i64 {
        var sum=0;
        for i in 0..array_len(src) {
            let before=src[i];
            dst[i]=(before*17+i+off)&255;
            sum=sum+(src[i]+dst[i]);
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
        for size in (5,41):
            trap=run(out,size,code=2)[1]
            check(trap.startswith(b'R007 ') and trap==run(ref,size,code=2)[1],(src,size,trap))

    # A zero-trip loop must not trap on the value or the index.
    body='fn main(n:i64)->i64{let a=bytes(n);for i in 2..array_len(a){a[i]=256;}return n;}'
    out,index=build(cc,body)
    check(index['main']['scheduledLoops']==1,index)
    for n in range(3): check(run(out,n)[0]==dump([n]),n)
    check(run(out,3,code=2)[1].startswith(b'R007 '))
    # Make spill/reload contend with the extended-frame address register.
    args=','.join(f'v{i}:i64' for i in range(40))
    terms='+'.join('v'+str(i) for i in range(40))
    vals=','.join(map(str,range(40)))
    source='fn wide('+args+',a:[]mut u8)->i64{var x=0;for i in 0..array_len(a){'+\
           'a[i]=('+terms+'+i)&255;x=x+(a[i]);}return x;}fn main(n:i64)->i64{return wide('+vals+',bytes(n));}'
    out,index=build(cc,source)
    check(index['wide']['scheduledLoops']==1,index)
    check(run(out,101)[0]==dump([sum((sum(range(40))+i)&255 for i in range(101))]),index)

with TemporaryDirectory(dir=root/'build',prefix='loops-') as name:
    work=Path(name)
    prof=policies(work,dict(plain=['loop'],noHoist=['hoist'],noPromote=['promote'],immutable=['builder'],calls=['inline']))
    byte_loops(prof['plain'])
    extrema(prof['plain'])
    packed_loops(prof['plain'])
    conditional_loops(prof['plain'])
    control_edges(prof['plain'])
    window_loops(prof['plain'])
    masked_writes(prof['plain'])
    counted_loops(prof['plain'])
    rng=Random(711001)
    records=0
    for batch in range(4):
        cases=[generate(rng,f'f{i}',rng.randint(3,19)) for i in range(14)]
        sizes=[-1,0,1,2,5,13]
        source='\n'.join(p[0] for p in cases)+'\nfn main()->unit{'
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
    for body in ['x = step(x, delta, shield);cnt=cnt+(1);',
                 'cnt=cnt+1;x=(step((x),delta,(shield)));',
                 'let q=i+1;x=step(x,delta,shield);cnt=q;',
                 'cnt=cnt+(1);x=step(x, delta, shield);']:
        text=fb.replace(needle,'var cnt=0; for i in 0..n{'+body+'} assert(cnt==max(0,n));')
        out,index=build(cc,text)
        info=inspect_loop(out,bytes.fromhex('660ffdc1660fd9c2'))
        check(index['main']['scheduledLoops']==1 and index['main']['flags']&4,index)
        check(info['calls']==0 and info['loopBytes']<=45,info)
        for n in inputs: check(int(run(out,n)[0])==expected[n])
    other=fb.replace(needle,'var a=0; var k=0;while n>a {k=k+(3); x=step(x,delta,shield);a=a+(2);} assert(k==3*((max(n,0)+1)/2));')
    app,index=build(cc,other)
    check(index['main']['flags']&4,index)
    for n in (0,1,3,100): check(run(app,n)==run(original,(n+1)//2))
    # Byte views coexist with explicitly allocated register leaves but
    # must never be pinned or unpacked as arrays of SIMD lanes.
    mixed=fb.replace(needle,'''let buf=bytes(n);var sum=0;
        for i in 0..n {buf[i]=i&255;}
        for i in 0..n {x=step(x,delta,shield);sum=sum+(buf[i]);}
        print(sum);''')
    app,index=build(cc,mixed)
    check(index['main']['inlinedCalls']==1,index)
    for n in [0,1,17,5003]:
        check(run(app,n)[0]==dump([sum(i&255 for i in range(n)),int(run(original,n)[0])]),n)
    # Two independent verified register leaves, four immutable operands and
    # two accumulators. Different physical XMM assignments, all outputs live.
    source=fb[:fb.index('fn main')]+'''
fn main(n:i64)->unit{
    var x=[70000;8];var y=[-9;8];
    let a=[3;8];let b=[1;8];let c=[17;8];let d=[5;8];
    for j in 0..n{x=step(x,a,b);y=step(y,c,d);}
    print(x[3]);print(y[0]);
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
    leafs="""fn step_a(x:i64,y:i64)->i64 { return (x*37-y)^(x>>>21); }
fn step_b(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64,g:i64,h:i64)->i64 { return a-b+c-d+e-f+g-h; }
fn step_c(x:i64)->i64 { return (x/-37)+(x%7); }
fn id(x:i64)->i64 { return x; }
fn zero()->i64 { return 0; }
"""
    body="""fn run(n:i64,initial:i64)->unit {
        var s=initial;
        var t=0;
        for i in 0..n {
            s=step_a(s+1,10);
            t=t+step_b(i,s,s+2,i+3,8,t,i,4);
            s=step_a(step_c(t),id(s+zero()));
        }
        print(s);print(t);
    }
    fn main(n:i64,x:i64)->unit{run(n,x);}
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
    repeated='fn wide(x:i64)->i64{return '+('+'.join(['x']*12))+';}\nfn main(n:i64)->i64{var v=n;for i in 0..n{'+'v=wide(v);'*48+'}return v;}'
    out,index=build(cc,repeated)
    check(index['main']['scheduledLoops']==0,index)
    check(int(run(out,1)[0])==wrap(12**48))
    for source,want,status in [
        ('fn tick(x:i64)->i64{print(x);return x+1;} fn main()->i64{var x=1;for i in 0..3{x=tick(x);}return x;}',b'1\n2\n3\n4\n',0),
        ('fn tick(x:i64)->i64 { return 1/x; }\nfn main()->i64{var x=1;for i in 0..3{x=tick(x-1);}return x;}',b'',2),
        ('fn tick(a:i64,b:i64)->i64 { return b+a; }\nfn mark(x:i64)->i64{print(x);return x;}fn main()->i64{var x=0;for i in 0..2{x=tick(mark(i),mark(i+3));}return x;}',b'0\n3\n1\n4\n5\n',0)]:
        out,index=build(cc,source)
        check(index['main']['scheduledLoops']==0,index)
        result,err=run(out,code=status)
        check(result==want and (not status or err.startswith(b'R001 ')),(result,err))
    combo=fb.replace(needle,'var k=0;for i in 0..n {x=step(x,delta,shield);k=bump(k,1);}assert(k==max(0,n));')
    out,index=build(cc,combo+'\nfn bump(x:i64,y:i64)->i64 { return x+y; }\n')
    check(index['main']['flags']&4 and index['main']['inlinedCalls']==2,index)
    for n in inputs: check(int(run(out,n)[0])==expected[n])
    # Invariant prefix, unrelated statements, conditions and a later write.
    text='''fn main(n:i64)->unit{
        var s="시작";
        let old=s;
        var k=0;
        for i in 0..n{
            if i%3==0{continue;}
            if i%2==0{s=(str_concat((s),"a"));}else{s=str_concat(s,"🙂");}
            k=k+1;
        }
        print(old);print(k);print(codepoint_count(s));print(byte_len(s));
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
    # The immutable variant retains O(n^2) bytes. At this length it
    # exceeds the old arena and remains small enough for routine runs.
    check(run(plain,5500)==run(out,5500))
    for test in ['let old=s;','if s=="a"{break;}','print(s);','let k=byte_len(s);',
                 'if i==2{s="earlier";}','let saved=box(s);','let d=str_concat(s,s);',
                 'if true{let t=s;}','if i==1{return s;}']:
        fn='struct Box{v:str} fn box(x:str)->Box{return Box(x);}fn build(n:i64)->str{var s="a";for i in 0..n{'+test+'s=str_concat(s,"b");}return s;}fn main()->unit{print(build(4));}'
        out,index=build(cc,fn)
        ref,_=build(prof['immutable'],fn)
        check(not index['build']['flags']&2,(test,index))
        check(run(out)==run(ref))
    print(json.dumps(dict(host=host,passed=count,generatedValues=records,seed=711001)))
