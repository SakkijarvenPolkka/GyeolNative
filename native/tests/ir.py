"""Differential tests of typed scalar IR, pure leaves and signed divisors."""
from pathlib import Path
from tempfile import TemporaryDirectory
from random import Random
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke,policies

checks=0
pairs=0
def check(value,detail=''):
    global checks
    assert value,detail
    checks+=1
def trunc(x,d):
    q=abs(x)//abs(d)
    if (x<0)!=(d<0): q=-q
    r=x-q*d
    return ((q+(1<<63))%(1<<64))-(1<<63),r

low=-(1<<63); high=(1<<63)-1
rng=Random(513488)
values=[low,low+1,-999999999,-65537,-777,-100,-17,-9,-8,-7,-6,-5,-4,-3,-2,-1,
        0,1,2,3,4,5,6,7,8,9,10,100,513,65537,999999999,high-1,high]
values+=[rng.randint(low,high) for _ in range(61)]
divisors=sorted({low,1,-1,3,5,7,10,11,15,100,127,256,511,1009,-37,high}
    |{sign*((1<<k)+j) for sign in (-1,1) for k in range(1,63) for j in (-1,0,1)}
    |{rng.randint(low,high) or 17 for _ in range(160)})
with TemporaryDirectory(dir=root/'build',prefix='ir-') as tmp:
    work=Path(tmp)
    profiles=policies(work,dict(noDiv=['divide'],noInline=['inline']))
    test=work/'code.gy'
    serial=0
    def build(source,compiler=cc):
        global serial
        test.write_bytes(source.encode())
        serial+=1
        program=work/(str(serial)+suffix)
        invoke([compiler,'dev','build',test,'-o',program],work)
        data=json.loads(invoke([compiler,'inspect',test,'--symbols'],work).stdout)
        return program,data['functions']
    def body(exe,fn):
        span=fn['machine']['body']
        return exe.read_bytes()[span['start']:span['end']]
    def stats(fn): return fn['machine']['ir']
    def outcome(file,code=0,*args):
        p=invoke([file,*map(str,args)],work,code)
        return p.stdout.replace(b'\r\n',b'\n'),p.stderr
    # All results are produced by ordinary target programs. The oracle uses
    # unbounded integer arithmetic and truncation toward zero, never floats.
    for pos in range(0,len(divisors),100):
        group=divisors[pos:pos+100]
        fns=[]; calls=[]; want=[]
        for i,d in enumerate(group):
            # Include constants reached via immutable locals and pure arithmetic.
            text=str(d)
            const=f'const D{i}={d};'
            expr=[text,f'D{i}','k','(k^0)','((k<<0)+0)'][i%5]
            fns.append(const+f'fn d{i}(x:i64)->unit{{let k=D{i};print(x/{expr});print(x%{expr});}}')
            calls.append(f'd{i}(x);')
        fns.append('fn all(x:i64)->unit{'+''.join(calls)+'}')
        main='fn main()->unit{'+''.join(f'all({x});' for x in values)+'}'
        for x in values:
            for d in group:
                want.extend(trunc(x,d))
                pairs+=1
        source='\n'.join(fns+[main])
        for compiler,on in [(cc,True),(profiles['noDiv'],False)]:
            exe,data=build(source,compiler)
            seen=0
            for fn in data:
                if not fn['name'].startswith('d'): continue
                seen+=1
                check(stats(fn)['constantDivisions']==(2 if on else 0),(fn['name'],stats(fn)))
            check(seen==len(group),seen)
            out,err=outcome(exe)
            got=list(map(int,out.splitlines()))
            check(got==want,(len(got),len(want),next(((j,a,b) for j,(a,b) in enumerate(zip(got,want)) if a!=b),None)))
    for params in ('','x:i64'):
        args=[-1234567] if params else []
        init='x' if params else '-1234567'
        source=f'''fn main({params})->unit{{let d=3+4;
            var a={init};
            var b=a;
            a=a/d;
            b=b%(d*2-7);
            print(a);
            print(b);}}'''
        exe,functions=build(source)
        check(stats(functions[0])['constantDivisions']==2,functions)
        check(outcome(exe,0,*args)[0]==b'-176366\n-5\n')
    proof='fn main(n:i64)->i64{let d=7; return n/d;}'
    exe,data=build(proof)
    old,plain=build(proof,profiles['noDiv'])
    check(bytes.fromhex('49f7ea') in body(exe,data[0]),body(exe,data[0]).hex())
    check(bytes.fromhex('49f7fa') in body(old,plain[0]),body(old,plain[0]).hex())
    # Unknown, mutable, short circuit, traps and sibling bindings.
    cases=[
      ('fn main()->i64{var d=7;d=2;return 21/d;}',b'10\n',None),
      ('fn main()->i64{if true{let t=7;assert(21/t==3);}let k=2;return 21/k;}',b'10\n',None),
      ('fn mark(d:i64)->i64{print(d);return d;} fn main()->i64 { return 21/(mark(7)*0+3); }',b'7\n7\n',None),
      ('fn main()->i64{let d=7;let a=[3];return 21/(a[0]+d);}',b'2\n',None),
      ('fn main()->i64{let d=0;return 21/d;}',b'','R001'),
      ('fn main()->i64{let d=7;return 21/(d/(d-d));}',b'','R001'),
      ('fn main()->i64{let a=[7];return 21/a[1];}',b'','R007'),
      ('fn main()->i64{let d=0;if true||21/d==7{return 42;}return 0;}',b'42\n',None),
      ('fn mark(n:i64)->i64{print(n);return n;} fn f(x:i64,y:i64)->i64 { return x*x; }fn main()->i64 { return f(mark(3),mark(7)); }',b'3\n7\n9\n',None),
      ('fn echo(n:i64)->i64{print(n);return n;} fn f(x:i64)->i64 { return echo(x); }fn main()->i64 { return f(10)+1; }',b'10\n11\n',None),
      ('fn f(x:i64)->i64{assert(false);return x+1;} fn main()->i64 { return f(3); }',b'','R008'),
      ('fn f(x:i64,y:i64)->i64 { return x; }fn main()->i64 { return f(42,1/0); }',b'','R001'),
      ('fn f(x:i64,y:i64)->i64 { return x; }fn main()->i64{let a=[1];return f(42,a[1]);}',b'','R007'),
      ('fn f(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64,g:i64,h:i64)->i64 { return a+2*b+3*c+4*d+5*e+6*f+7*g+8*h; }fn main()->i64 { return f(1,2,3,4,5,6,7,8); }',b'204\n',None),
      ('fn f(a:bool,b:bool)->bool { return a&&!b; }fn main()->i64{if f(true,false){return 1;}return 0;}',b'1\n',None),
      ('fn f(a:i64,b:i64)->i64 { return a/(7-7)+b; }fn main()->i64 { return f(2,3); }',b'','R001'),
      ('fn f(a:i64)->i64 { return a/7; }fn main()->i64 { return f(21+21); }',b'6\n',None),
      ('fn f(x:i64)->i64 { return x*x; }fn main()->i64 { return f(f(2+1)+f(1+2)); }',b'324\n',None)]
    for source,want,err in cases:
        observed=[]
        for compiler in [cc,profiles['noInline']]:
            exe,data=build(source,compiler)
            out,stderr=outcome(exe,2 if err else 0)
            check(out==want and (stderr.startswith(err.encode()+b' ') if err else not stderr),
                  (source,out,stderr))
            observed.append((out,stderr))
        check(observed[0]==observed[1],source)

    source='fn change(x:i64,y:i64)->i64 { return x*y+x; }fn main(n:i64)->i64 { return change(n+1,10); }'
    fast,fdata=build(source)
    slow,sdata=build(source,profiles['noInline'])
    for exe,data,inline in [(fast,fdata,1),(slow,sdata,0)]:
        check(stats(data[0])['inlinedCalls']==inline,data)
        check(len(data[0]['calls'])==1)
        check(outcome(exe,0,3)[0]==b'44\n')
        check(stats(data[1])['instructions']>=6)
    # A large tree with no IR capacity left must still be checked and emitted.
    # The capacity limit must never change a result.
    source='fn main()->i64{var z=0;'+('z=z+1;'*1250)+'return z;}'
    exe,data=build(source)
    check(stats(data[0])['flags']&1,data)
    check(outcome(exe)[0]==b'1250\n')
    # The same checked expression can update a register, fixed home or
    # extended frame slot. Require left-to-right effects and signed wrapping.
    assignment_cases=0
    for width in (5,13,101):
        names=[f'r{i}' for i in range(width)]
        body=['fn mark(x:i64)->i64{print(x);return x;}', 'fn main(seed:i64)->unit{']
        body.extend(f'var {v}=seed+{k};' for k,v in enumerate(names))
        changes=[]
        for i in range(120):
            a=rng.choice((0,1,4,width-1,rng.randrange(width)))
            b=rng.choice((a,width-1,rng.randrange(width)))
            op=rng.choice('+-*')
            k=rng.choice((low,high,0,1,127,128,-128,-129,1<<31,-1<<31,rng.randint(low,high)))
            mode=i%5
            rhs=[names[b],f'({k})',f'({names[b]}+({k}))',f'mark({names[b]})',f'(({k})*3)'][mode]
            lhs=names[a]
            expr=f'{lhs}={lhs}{op}{rhs}' if i%2 else f'{lhs}=(({lhs}){op}{rhs})'
            body.append(f'{expr};print({lhs});')
            changes.append((a,b,k,op,mode))
        exe,_=build(''.join(body)+'}')
        for seed in [low,-177,-1,0,1,183,high]:
            def wrap(v): return (v-low)%(1<<64)+low
            vals=[wrap(seed+i) for i in range(width)]
            expected=[]
            for a,b,k,op,mode in changes:
                left=vals[a]; right=[vals[b],k,vals[b]+k,vals[b],k*3][mode]
                if mode==3: expected.append(right)
                vals[a]=wrap({'+':left+right,'-':left-right,'*':left*right}[op])
                expected.append(vals[a])
            observed,errors=outcome(exe,0,seed)
            results=list(map(int,observed.splitlines()))
            check(not errors and results==expected,(width,seed,errors,[(p,x,y) for p,(x,y) in enumerate(zip(results,expected)) if x!=y][:4]))
            assignment_cases+=len(changes)
    print(json.dumps(dict(host=host,passed=checks,divisors=len(divisors),quotientRemainderPairs=pairs,assignmentCases=assignment_cases)))
