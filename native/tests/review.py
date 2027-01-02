"""Name resolution, declared result compatibility and diagnostic ordering."""
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke,dev_success

n=0

def call(*args,code=0,program=False):
    global n
    p=invoke(args,work,code)
    n+=1
    if program: return p.stdout.decode().replace('\r\n','\n')
    return json.loads(p.stdout)

def inputs(units):
    paths=[]
    for i,src in enumerate(units if isinstance(units,list) else [units]):
        out=work/f'unit{i}.gy'
        out.write_bytes(src.encode());paths.append(out)
    return paths
def check(src,many=False):
    paths=inputs(src)
    cmd=['check-many' if len(paths)>1 else 'check',*paths,'--json']
    if many: cmd+=['--fix-suggestions']
    row=call(cc,'dev',*cmd,code=1)
    if many:
        assert not row['complete']
        return row['diagnostics']
    return row
def compile_one(src,code=None,*opts):
    paths=inputs(src); dst=work/(str(n)+suffix)
    cmd=(['build-many','-o',dst,*paths] if len(paths)>1 else ['build',paths[0],'-o',dst])
    if '--timed' in opts and len(paths)>1:
        cmd.insert(1,'--timed');opts=tuple(v for v in opts if v!='--timed')
    data=call(cc,'dev',*cmd,*opts,code=int(bool(code)))
    if code:
        assert data.get('code')==code and not dst.exists(),data
        return data
    assert data==dev_success() and dst.is_file(),data
    return call(dst,program=True)
def piece(src,d):
    return src.encode()[d['span']['start']:d['span']['end']].decode()

decl='struct str_concat { a:str, b:str }\n'
loop='''fn main()->unit {
    var s = "";
    for i in 0..3 {
        s = str_concat(s, "x");
    }
    print(s);
}
'''
inert=loop.replace('s = str_concat','let unused=0; s = str_concat')
intro='fn main()->i64{let n:i64=ree(); return n;}\n'
ref='fn ref()->i64 { return 42; }\n'
bad=['fn one()->i64{return false;}\n','fn two()->i64 { return bad; }\n','fn main()->i64{return missing;}\n']
with TemporaryDirectory(prefix='review-',dir=root/'build') as folder:
    work=Path(folder)
    assert compile_one(intro.replace('ree','ref')+ref)=='42\n'
    ordinary=compile_one(decl+inert,'S305')
    assert ordinary['expected']=='str' and ordinary['actual']=='str_concat'

    for body in [loop,inert,loop.replace('var s = ""','var s:str = ""'),
                 loop.replace('0..3','0..(1+2)'),
                 loop.replace('0..3','0..0'),loop.replace('str_concat(s, "x")','(str_concat(s,"x"))')]:
        src=decl+body
        diags=[check(src),*check(src,True),compile_one(src,'S305')]
        for d in diags:
            assert d['code']=='S305' and (d['expected'],d['actual'])==('str','str_concat'),d
            assert 'str_concat' in piece(src,d)
    for target in ['windows-x64','linux-x64']:
        for mode in [(),('--timed',)]:
            compile_one([loop,decl],'S305','--target',target,*mode)
    assert compile_one(loop)=='xxx\n'
    assert compile_one('fn str_concat(a:str,b:str)->str{return b;}'+loop)=='x\n'
    assert compile_one([loop,'module other;fn str_concat(a:str,b:str)->str{return b;}'])=='xxx\n'
    assert compile_one(decl+'fn main()->unit{let v=str_concat("a","b");print(v.a);print(v.b);}')=='a\nb\n'
    compile_one('struct str_slice{a:str,b:i64,c:i64}fn main()->i64{return byte_len(str_slice("abc",0,1));}','S305')
    compile_one('struct print{x:i64}fn main()->unit{print(1);}','S317')
    compile_one('fn print(x:i64)->i64 { return x; }\nfn main()->unit{print(1);}','S317')
    assert compile_one('struct print{x:i64}fn mk()->print{return print(7);}fn main()->i64{return mk().x;}')=='7\n'
    assert compile_one('fn array_replace(a:[i64;2],i:i64,v:i64)->[i64;2] { return [4,5]; }\nfn main()->i64{var xs=[1,2];xs=array_replace(xs,1,9);return xs[0]*10+xs[1];}')=='45\n'
    for suffix_code,fit in [
        (ref,True),('fn ref()->bool { return false; }\n',False),('fn ref()->str { return "bad"; }\n',False),
        ('fn ref()->i64 { return other(); }\nfn other()->i64 { return 42; }\n',True),
        ('fn ref()->i64 { return codepoint_count(str_concat("a","b")); }\n',True),
        ('fn ref()->i64 { return bad; }\n',True),('fn ref()->i64 { return ref(); }\n',True),
        ('fn ref()->i64 { return f(); }\nfn f()->i64 { return missing; }\n',True),('fn ref()->i64 { return 42; }\nfn other()->i64 { return broken; }\n',True)]:
        for src in [intro+suffix_code,suffix_code+intro]:
            for d in [check(src),check(src,True)[0],compile_one(src,'S306')]:
                assert d['symbol']=='ree' and d['expected']=='i64' and piece(src,d)=='ree',d
                assert d['suggestions']==[dict(name='ref',distance=1,compatible=fit)],d
    for order in permutations(bad):
        src=''.join(order)
        ds=check(src,True)
        assert len(ds)==3 and sorted((d['code'],piece(src,d)) for d in ds)==[
            ('S303','bad'),('S303','missing'),('S305','false')],ds
    for fn in ['fn ref()->i64 { return 42; }\n','fn ref()->bool { return false; }\n']:
        d=check(['import lib;fn main()->i64{let n:i64=lib.ree(); return n;}','module lib;'+fn],True)[0]
        assert d['symbol']=='ree' and d['suggestions'][0]['compatible']==('42' in fn),d
    src='fn a()->i64{return false;}\nfn b()->i64{let s:i64=bad;let t:bool=3;return 1;}\nfn main()->unit{assert(2);}'
    ds=check(src,True)
    assert sorted(piece(src,d) for d in ds)==['2','3','bad','false'],ds
    src='fn one()->i64{return false;}\nfn main()->i64{return badfn();}\nfn badfn()->i64{let x=unknown; return x;}'
    ds=check(src,True)
    assert sorted(piece(src,d) for d in ds)==['false','unknown'],ds
    many=''.join('fn f%d()->i64{return unbound%d;}\n'%(i,i) for i in range(400))+'fn main()->unit{}'
    ds=check(many,True)
    assert len(ds)==16 and len({d['offset'] for d in ds})==16,ds
    print(json.dumps(dict(host=host,passed=n,constructorRejected=True,orders=6,declaredFit=True)))
