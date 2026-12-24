"""Check call isolation, stack preservation and decoded scalar substitution."""
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import json,sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import cc,root,host,invoke,policies,ModuleBuilder
sys.path.insert(0,str(root/'bench'))
from isolation import prepare

checks=0
def check(ok,detail):
    global checks
    assert ok,detail
    checks+=1

def graph(src,compiler=cc):
    exe=build(src,compiler=compiler)
    result=invoke([compiler,'inspect',work/'unit.gy','--json'],work)
    rows=json.loads(result.stdout)['functions']
    return exe,{f['name']:f['machine'] for f in rows}

def signed(x):
    return (x+(1<<63))%(1<<64)-(1<<63)

def run(exe,*args,error=None):
    p=invoke([exe,*map(str,args)],work,2 if error else 0)
    if error:
        check(p.stderr.startswith(error.encode()+b' '),(error,p.stderr))
        return p.stderr
    check(not p.stderr,p.stderr)
    return int(p.stdout)

def effects():
    apps=prepare(work,cc,'current')
    for name,(_,kind,meta) in apps.items():
        check(meta['lifetimes']['textLoops']==0,(name,meta))
        if kind in ('guard','mix'):
            check(meta['ir']['inlinedCalls']==meta['ir']['scheduledLoops']==1,(name,meta))
    # A deep call can reach a returning allocator through a cycle.
    # Equal-sized strings with different UTF-8 boundaries repeatedly
    # occupy the same discarded addresses. Persist unrelated live text.
    src="""fn f(n:i64,x:i64)->str { if n==0 {return make(x);}return g(n-1,x);}
    fn g(n:i64,x:i64)->str {return f(n,x);}
    fn make(x:i64)->str {
        if x==0 {return str_concat("가가가가가가가가가가가가가가가가가가","abc");}
        return str_concat("abcdefghijklmnopqr","나나나나나나나나나나나나나");
    }
    fn main(n:i64)->i64 {
        let keep=make(0);var k=0;
        for i in 0..n {
            let s=g(i&3,i&1);
            let piece=str_slice(s,18,21);
            if (i&1)==0 {assert(piece=="abc");}
            else {assert(piece=="나나나");}
            assert(str_slice(keep,18,21)=="abc");
            k=k+byte_len(piece);
        }
        return k;
    }"""
    exe,meta=graph(src)
    check(meta['main']['lifetimes']['textLoops']==1,meta)
    check(run(exe,20000)==120000,'UTF-8 cursor reuse')
    # Optional cold branches must not change the trap or transfer value
    # of a frame chain that really can reach the guard.
    src="""fn step(x:i64)->i64 {return x+1;}
    fn a(n:i64)->i64 {if n<1 {return step(n);}return step(b(n-1));}
    fn b(n:i64)->i64 {return a(n);}
    fn main(n:i64)->i64 {return a(n);}"""
    traps=[]
    for compiler in (cc,plain):
        exe,meta=graph(src,compiler)
        check(meta['a']['ir']['inlinedCalls']==0,meta)
        check(run(exe,128)==129,meta)
        # Vary the OS startup layout across fresh processes as well as
        # the compiler profile. Adjacent depths alternate the trap site.
        for _ in range(8):
            traps.append(run(exe,1000000,error='R004'))
    check(len(set(traps))==1,traps)

def shared():
    rng=Random(310031)
    src="""fn scramble(x:i64)->i64 {
        let h=x*913+5;let a=h^(h>>>15);let b=a+(a<<13);
        let c=b^(b>>>17);let d=c*21+(c>>>19);
        return d^(d>>>23);
    }
    fn sel(x:i64)->i64 {if x<0 {return -x;} else {return x+5;}}
    fn branch(x:i64)->i64 {if x>3 {let q=x;} else {return 123;}return x-1;}
    fn main(x:i64,n:i64)->i64 {var r=x;for i in 0..n {r=sel(scramble(r+i));}
        return r+scramble(x)+branch(x);}"""
    def oracle(x,n):
        mask=(1<<64)-1
        def scramble(v):
            h=(v*913+5)&mask
            a=h^(h>>15)
            b=(a+(a<<13))&mask
            c=b^(b>>17)
            d=(c*21+(c>>19))&mask
            return signed(d^(d>>23))
        r=x
        for i in range(n):
            tmp=scramble(r+i)
            r=signed(-tmp if tmp<0 else tmp+5)
        return signed(r+scramble(x)+(x-1 if x>3 else 123))
    programs=[]
    for compiler in (cc,plain):
        exe,meta=graph(src,compiler)
        programs.append(exe)
        stats=meta['main']['ir']
        check(stats['inlinedCalls']==(3 if compiler==cc else 0),stats)
    for x in [-2**63,2**63-1,0,1,3,4,-1]+[rng.randrange(-2**63,2**63) for _ in range(32)]:
        n=rng.randrange(77)
        want=oracle(x,n)
        for exe in programs:
            check(run(exe,x,n)==want,(x,n,want))
    # Both arms must be safe even when the ordinary branch is skipped.
    code="""fn div(x:i64)->i64 {if x==0 {return 42;}return 84/x;}
    fn main(x:i64)->i64{return div(x);}"""
    exe,meta=graph(code)
    check(meta['main']['ir']['inlinedCalls']==0 and run(exe,0)==42,meta)

def contracts():
    src="""@spec {range0:0 255 range1:0 255 result:bxor(x0,x1)}
    @machine_contract {target:x86_64 max_bytes:16 max_stack:0 max_branches:0}
    fn combine(x:i64,y:i64)->i64 {return x^y;}
    fn fold(v:[]u8,s:i64)->i64 {var r=0;
        for i in 0..array_len(v){r=r+combine(v[i],s&255);}return r;}
    fn main(s:i64)->i64{let v=bytes(1009);
        for i in 0..array_len(v){v[i]=i&255;}return fold(v,s);}"""
    for compiler in (cc,plain):
        exe,meta=graph(src,compiler)
        stats=meta['fold']['ir']
        check(stats['inlinedCalls']==stats['scheduledLoops']==int(compiler==cc),stats)
        for s in (-2**63,-1,0,13,255,256,2**63-1):
            check(run(exe,s)==sum((i^s)&255 for i in range(1009)),s)
        for arg in ('s','s&511','s|255','(s&255)+1'):
            bad=src.replace('s&255',arg)
            exe,meta=graph(bad,compiler)
            check(meta['fold']['ir']['scheduledLoops']==0,(arg,meta))
            run(exe,511,error='R008')
        smaller=src.replace('0 255 range1','0 254 range1')
        exe,meta=graph(smaller,compiler)
        check(meta['fold']['ir']['scheduledLoops']==0,meta)
        run(exe,1,error='R008')
        ordered=src.split('fn fold')[0]+'''fn side()->i64{print(9);return 12;}
        fn main(x:i64)->i64{return combine(x,side());}'''
        err=invoke([build(ordered,compiler=compiler),'256'],work,2)
        check(err.stderr.startswith(b'R008 ') and not err.stdout,err)
        altered=src.replace('return x^y','return x|y')
        data=build(altered,'build','S324',compiler=compiler)['contractFailure']
        check(data['reason']=='spec_mismatch' and data['inputs']==[1,1],data)

def edits():
    # A probe is returned in the ordinary service convention. Check the
    # selected service and the result independently, including misses and
    # rehashes across thousands of keys with equal, distinct text objects.
    sample="""fn count(m:mut map[str,i64],k:str,n:i64)->unit {
        m[k] = 2 + map_get_or(m,k,3) * n;
    }
    fn main()->i64 {map m:str,i64; var total=0;
        for i in 0..3000 {count(m,int_text(i),i);}
        for i in 0..3000 {count(m,int_text(i),3);total=total+m[int_text(i)];}
        return total+map_len(m);}"""
    sizes=[]
    for compiler in (cc,control):
        exe,meta=graph(sample,compiler)
        data=exe.read_bytes()
        for service in (19,23):
            mov=b'\x49\xba'+service.to_bytes(8,'little')+b'\xe8'
            check(data.count(mov)==int((compiler==cc)==(service==19)),(service,compiler))
        check(run(exe)==sum(9+9*i for i in range(3000)),meta)
        code="""struct Point {a:i64,b:i64}
        fn edit(v:mut vec[Point],w:mut vec[i64],i:i64,b:[]mut u8)->i64 {
            var t=[1;10];
            v[i].a=v[i].b+v[i].a;
            w[i+1]=w[i + 1]*7;
            t[i]=t[i]+8;
            b[i]=b[i]+1;
            return v[i].a+w[i+1]+t[i]+b[i];
        }
        fn main()->i64 {vec v:Point;vec w:i64;
            vec_push(v,Point(2,9));vec_push(w,17);vec_push(w,3);
            let prev=v[0];let r=edit(v,w,0,bytes(1));
            assert(prev.a==2);return r;}"""
        exe,meta=graph(code,compiler)
        size=meta['edit']['body']
        sizes.append(size['end']-size['start'])
        check(run(exe)==42,meta)
    check(sizes[0]<sizes[1],sizes)
    # Don't retain pointers under RHS mutation, update a new key with
    # the old value, or omit a check on a skipped short-circuit path.
    cases=[
    ("""fn grow(m:mut map[i64,i64])->i64 {
          map_clear(m);for i in 0..512 {m[i]=i;}return 5;}
        fn main()->i64 {map m:i64,i64;m[7]=37;m[7]=m[7]+grow(m);return m[7];}""",42),
    ("""fn set(m:mut map[str,i64])->i64 {map_clear(m);m["k"]=11;return 1;}
        fn main()->i64 {map m:str,i64;let k="k";
          m[k]=map_get_or(m,k,set(m))+31;return m[k];}""",42),
    ("""fn key(b:[]mut u8)->i64 {b[0]=b[0]+1;return b[0];}
        fn main()->i64 {let b=bytes(1);map m:i64,i64;m[1]=5;m[2]=40;
           m[key(b)]=map_get_or(m,key(b),3)+b[0];return m[1];}""",42),
    ("""fn main()->i64{map m:i64,i64;let k=1;m[k]=10;m[2]=32;
           m[k]=map_get_or(m,k,8)+m[k+1];return m[k];}""",42),
    ("""fn main()->i64 {map m:i64,bool;let k=7;
          m[k]=true || m[k];if m[k] {return 42;}return 0;}""",42),
    ("""struct P{x:i64,y:i64}
        fn reset(v:mut vec[P])->i64 {vec_clear(v);vec_push(v,P(1,5));return 2;}
        fn main()->i64 {vec v:P;vec_push(v,P(35,3));let k=0;
          v[k].x=v[k].x+reset(v);return v[k].x+v[k].y;}""",42),
    ("""struct P{x:i64,y:i64}
        fn reset(m:mut map[str,P])->i64 {map_clear(m);return 2;}
        fn main()->i64 {map m:str,P;m["a"]=P(35,3);
          m["a"].x=m["a"].x+reset(m);return 0;}""",'R024'),
    ("""fn main()->i64 {vec v:i64;vec_push(v,11);
          v[0]=v[0]+vec_pop(v);return 0;}""",'R007'),
    ("""fn main()->i64 {vec v:bool;v[0]=true || v[0];return 0;}""",'R007'),
    ("""fn main()->i64 {let b=bytes(1);b[0]=b[0]+256;return 0;}""",'R007'),
    ("""fn main()->i64 {var a=[3;1];a[0]=a[4]+1;return 0;}""",'R007')]
    for src,want in cases:
        actual=[]
        for compiler in (cc,control):
            exe=build(src,compiler=compiler)
            actual.append(run(exe,error=want if isinstance(want,str) else None))
        check(actual[0]==actual[1] and (isinstance(want,str) or actual[0]==want),(src,actual))

def vector_reads():
    import struct
    src="""struct Row {v:i64,x:f64}
    fn mix(v:vec[i64],n:i64)->i64 {var s=0;
        for i in 0..n {s=s+v[i]*v[i];}return s;}
    fn dot(v:vec[f64],w:vec[Row],n:i64)->f64 {var s=-0.0;
        for i in 0..n {s=s-(v[i]*w[i].x)/2.0;}return s;}
    fn nested(w:vec[Row],n:i64)->i64 {var s=0;
        for j in 0..2 {for i in 0..n {if w[i].v==17 {break;}s=s+w[i].v;}}
        return s;}
    fn grow(v:mut vec[i64])->i64 {var s=0;
        for i in 0..vec_len(v) {vec_push(v,9);s=s+v[i];}return s;}
    fn main(n:i64,c:i64)->i64 {vec a:i64;vec b:f64;vec w:Row;
        for i in 0..61 {let x=to_f64(i)-7.5;vec_push(a,i);vec_push(b,x);
            if i<55 {vec_push(w,Row(i,x/2.0));}}
        if c==0 {return mix(a,n);}if c==1 {return f64_bits(dot(b,w,n));}
        if c==2 {return nested(w,n);}return grow(a);}"""
    apps=[]
    for compiler in (cc,control):
        exe,meta=graph(src,compiler)
        apps.append(exe)
        for key in ('mix','dot','nested','grow'):
            count=meta[key]['ir']['scheduledLoops']
            check(count==int(compiler==cc and key!='grow'),(key,meta[key]))
    for n in (0,1,7,16,17,18,21,55):
        value=-0.0
        for i in range(n): value-=((i-7.5)*((i-7.5)/2.0))/2.0
        bits=struct.unpack('<q',struct.pack('<d',value))[0]
        for mode,want in enumerate([sum(i*i for i in range(n)),bits,2*sum(range(min(n,17))),sum(range(61))]):
            for exe in apps: check(run(exe,n,mode)==want,(n,mode,want))
    for n,mode in ((62,0),(56,1)):
        errors=[run(exe,n,mode,error='R007') for exe in apps]
        check(errors[0]==errors[1],errors)

with TemporaryDirectory(dir=root/'build',prefix='effects-') as tmp:
    work=Path(tmp)
    build=ModuleBuilder(work,check)
    versions=policies(work,{'plain':['inline'],'control':['edit','loop']})
    plain=versions['plain']
    control=versions['control']
    edits()
    vector_reads()
    effects()
    shared()
    contracts()
    print(json.dumps(dict(passed=checks,host=host,variants=16,seed=310031)))
