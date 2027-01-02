"""Ambiguity, type context, scope, byte spans and bounded recovery in the two CLIs."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke

n=0
def check(source,multi=False,fail=True,units=()):
    global n
    inputs=[]
    for i,s in enumerate([*units,source]):
        f=tmp/(str(i)+'.gy')
        f.write_bytes(s.encode()); inputs.append(f)
    cmd=[cc,'dev','check-many',*inputs] if units else [cc,'dev','check',*inputs,'--json']
    if multi: cmd+=['--fix-suggestions']
    p=invoke(cmd,tmp,int(fail))
    assert all(f.read_bytes()==s.encode() for f,s in zip(inputs,[*units,source]))
    data=json.loads(p.stdout)
    assert data['ok']==(not fail)
    n+=1
    return data

def span(source,d):
    a,b=d['span']['start'],d['span']['end']
    assert a==d['offset'] and 0<=a<=b<=len(source.encode()),d
    return source.encode()[a:b].decode()

def names(d,syms,rank=None):
    assert d['auto_fix'] is False and d['ambiguous']==(len(syms)>1),d
    assert [s['name'] for s in d['suggestions']]==syms,d
    assert all(s['distance']==1 for s in d['suggestions'])
    if rank is not None: assert [s['compatible'] for s in d['suggestions']]==rank,d

with TemporaryDirectory(prefix='assist-',dir=root/'build') as folder:
    tmp=Path(folder)
    start='\ufeff// 처음 🌱\r\nfn main()->i64{'
    a,b='let red:i64=42;','let ref:i64=7;'
    results=[]
    for decl in (a+b,b+a):
        src=start+decl+'return ree;}'
        d=check(src)
        assert d['code']=='S303' and d['symbol']=='ree' and d['expected']=='i64',d
        names(d,['red','ref'],[True,True]); results.append(d['suggestions'])
        assert span(src,d)=='ree'
        assert check(src,True)['diagnostics']==[d]
    assert results[0]==results[1]
    # Reusing a home does not end the declaration's lexical scope.
    chain=''.join(f'let saved{i}={i};' for i in range(1500))
    names(check(start+a+chain+b+'return ree;}'),['red','ref'],[True,True])
    names(check(start+'if false {'+a+'let inner=5;}'+b+'return ree;}'),['ref'],[True])
    names(check(start+a+'let spare=8;if false {'+b+'let t=1;}return ree;}'),['red'],[True])
    names(check(start+'let red=3.0;let saved=8;'+b+'return ree;}'),['ref','red'],[True,False])
    src=start+'let red=false;'+b+'return ree;}'
    names(check(src),['ref','red'],[True,False])
    names(check(src.replace('return ree;', 'let ok:bool=ree;return 0;')),['red','ref'],[True,False])
    names(check(src.replace('return ree;', 'if ree {return 1;}return 0;')),['red','ref'],[True,False])
    names(check('fn test(v:bool)->i64{return 1;}'+src[src.index('fn '):].replace('return ree;', 'return test(ree);')),['red','ref'],[True,False])
    names(check(src.replace('return ree;', 'return ree+ref;')),['ref','red'],[True,False])
    names(check(src.replace('return ree;', 'return ree==ref;')),['red','ref'],[None,None])
    names(check(start+'if false {'+a+'}'+b+'return ree;}'),['ref'],[True])
    names(check(start+'return zeee;}'),[])
    names(check(start+'return byte_lne("a");}'),['byte_len'])
    one='fn red()->bool{return true;}'
    two='fn ref()->i64{return 7;}'
    for decl in (one+two,two+one):
        d=check(decl+'fn main()->i64{return ree();}')
        assert d['code']=='S306'
        names(d,['ref','red'],[True,False])
    d=check('import xx;fn main()->i64{return xx.ree();}',units=['module xx;'+two,'module yy;'+one])
    names(d,['ref'],[True])
    assert d['fileIndex']==3 and d['expected']=='i64'
    for unit in (one+two,two+one):
        d=check('import xx;fn main()->i64{return xx.ree();}',units=['module xx;'+unit])
        names(d,['ref','red'],[True,False])
    for fragment in ('return ree<<2;', 'return ree & 1;', 'return ~ree;', 'return 1+ree;', 'return -ree;', 'return max(ree,0);',
                     'return max(1,ree);', 'return codepoint_at("a",ree);',
                     'return [0,1][ree];', 'let v=[ree,1];return v[0];',
                     'let v=array_replace([3],0,ree);return v[0];',
                     'let v=array_replace([3],ree,4);return v[0];',
                     'var a=1;a=ree+1;return a;', 'var a=1;a=a+ree;return a;',
                     'for i in ree..1{}return 0;', 'for i in 0..ree{}return 0;',
                     'return value_or(Ok(ree),0);', 'return value_or(Ok(3),ree);',
                     'return byte_len(arg_text(ree));'):
        d=check(start+'let red=false;let ref=7;'+fragment+'}')
        names(d,['ref','red'],[True,False])
        assert d['expected']=='i64'
    for fragment in ('while ree {break;}return 0;', 'if !ree {return 1;}return 0;',
                     'assert(false || ree);return 0;'):
        d=check(start+'let red=false;let ref=7;'+fragment+'}')
        names(d,['red','ref'],[True,False])
    for fragment in ('let e=Err(ree);','let t=read_file(ree);',
                     'let t=str_join(",",ree);','builder b;append(b,ree);'):
        d=check(start+'let red=false;let ref="x";'+fragment+'return 1;}')
        names(d,['ref','red'],[True,False])
        assert d['expected']=='str'
    # Infer a missing first element only from a declared type or
    # independent, agreeing siblings. Multiple scalar types are legal.
    for value,ty,others in [('true','bool','true,false'),('1','i64','-1,2'),
                            ('2.0','f64','1.0,-3.1'),('"x"','str','"",ref')]:
        other='0' if ty!='i64' else 'false'
        prefix=start+'let red='+other+';let ref='+value+';'
        for suffix in ('=['+'ree,'+others+']',':['+ty+';1]=[ree]',':['+ty+';2]=[ree;2]'):
            info=check(prefix+'let v'+suffix+';return 1;}')
            assert info['expected']==ty,info
            names(info,['ref','red'],[True,False])
    for init in ('[ree]','[ree;4]','[ree,false,1]','[ree,ref==0]','[ree,missing]'):
        info=check(start+'let red=false;let ref=7;let v='+init+';return 1;}')
        names(info,['red','ref'],[None,None])
    names(check(start+'let x:f64=array_sun([1.0]);return 0;}'),['array_sum'],[None])
    names(check(start+'return byte_lne("a");}'),['byte_len'],[True])
    names(check(start+'return str_slic("a",0,1);}'),['str_slice'],[False])
    names(check('fn byte_len(x:str)->bool{return true;}fn main()->i64{return byte_lne("x");}'),['byte_len'],[False])
    decl='struct Row{red:bool,ref:i64}struct Extra{rex:i64}'
    d=check(decl+'fn main()->i64{let red=false;let ref=1;let k=Row(false,ree);return k.ref;}')
    names(d,['ref','red'],[True,False])
    for clause in ('return k.ree;', 'return k.ree+1;'):
        src=decl+'// 한글\nfn main()->i64{let k=Row(false,4);'+clause+'}'
        d=check(src,True)['diagnostics'][0]
        assert d['code']=='S329' and d['symbol']=='ree' and span(src,d)=='ree',d
        names(d,['ref','red'],[True,False])
    assert 'suggestions' not in check(start+'return 0.ree;}')
    src=('fn a()->i64{let n:i64=;return n;}\n'
         'fn b()->i64{return true + 1;}\n'
         'fn c(n:i64)->i64{return n;}\n'
         'fn d()->i64{return c(false);}\n'
         'fn e()->i64{return c();}\n'
         'fn main()->i64{'+a+b+'return ree;}')
    report=check(src,True)
    ds=report['diagnostics']
    assert report['recovery']=='statement-or-function' and not report['complete'] and not report['limitReached']
    assert [d['code'] for d in ds]==['S303','S204','S305','S305','S307'],ds
    assert [span(src,d) for d in ds]==['ree',';','true','false',''],ds
    assert check(src)==ds[0]
    names(ds[0],['red','ref'])
    report=check(''.join('fn f%d()->i64{return absent;}'%i for i in range(19))+'fn main()->unit{}',True)
    assert report['limitReached'] and len(report['diagnostics'])==16
    assert all(d['code']=='S303' for d in report['diagnostics'])
    assert len(check('fn main()->i64{return false;',True)['diagnostics'])==1
    assert len(check('fn main()->unit{print("bad\\z");}',True)['diagnostics'])==1
    assert check('fn main()->unit{}',True,False)=={'ok':True,'diagnostics':[]}
    more=('fn main()->i64{let a=1;let absent:i64=;assert(a);let b:bool=42;'
          'let x:i64=err;return a+true;}')
    multi=check(more,True)['diagnostics']
    assert [d['code'] for d in multi]==['S204','S305','S305','S303','S305'],multi
    assert [span(more,d) for d in multi]==[';','a','42','err','true'],multi
    assert len(check('fn main()->i64{let x=bad;return x;}',True)['diagnostics'])==1
    assert len(check('fn main()->i64{if true{let lost=bad;}return unknown;}',True)['diagnostics'])==1
    broken=check('fn main()->unit{print(;print(undefined);}',True)
    assert len(broken['diagnostics'])==1
    repeated=check('fn main()->unit{'+'assert(5);'*40+'}',True)
    assert len(repeated['diagnostics'])==16 and repeated['limitReached']
    assert [d['offset'] for d in repeated['diagnostics']]==sorted({d['offset'] for d in repeated['diagnostics']})
    for s,code,selection in [('fn main()->i64{return 🌱;}','S101','🌱'),('fn main()->i64{return 123abc;}','S103','123abc'),
        ('fn main(){'+'a'*129+'}','S102','a'*129),('fn main()->i64{return "\\q";}','S107','\\q'),
        ('fn main()->i64{return "\\결";}','S107','\\결'),('fn main(){"bad','S106','"bad'),
        ('fn main(ok:bool)->unit{}','S308','main')]:
        d=check(s,True)['diagnostics'][0]
        assert d['code']==code and span(s,d)==selection,d
    bad=tmp/'badbytes.gy'
    bad.write_bytes(b'fn main(){\xff}')
    err=json.loads(invoke([cc,'dev','check',bad,'--json','--fix-suggestions'],tmp,1).stdout)['diagnostics'][0]
    assert err['code']=='S105' and err['span']=={'start':10,'end':11},err
    n+=1
    out=tmp/('never'+suffix)
    p=invoke([cc,'dev','build',tmp/'0.gy','-o',out,'--fix-suggestions'],tmp,1)
    assert json.loads(p.stdout)['code']=='S500' and not out.exists(); n+=1
    print(json.dumps(dict(passed=n,host=host,ambiguity=results[0],recovered=[d['code'] for d in ds])))
