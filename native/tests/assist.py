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
    cmd=[cc,'check-many',*inputs] if units else [cc,'check',*inputs,'--json']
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
    src=start+'let red=false;'+b+'return ree;}'
    names(check(src),['ref','red'],[True,False])
    names(check(src.replace('return ree;', 'let ok:bool=ree;return 0;')),['red','ref'],[True,False])
    names(check(src.replace('return ree;', 'if ree {return 1;}return 0;')),['red','ref'],[True,False])
    names(check('fn test(v:bool)->i64{return 1;}'+src[src.index('fn '):].replace('return ree;', 'return test(ree);')),['red','ref'],[True,False])
    names(check(src.replace('return ree;', 'return ree+ref;')),['red','ref'],[None,None])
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
    names(d,['ref'])
    assert d['fileIndex']==3
    src=('fn a()->i64{let n:i64=;return n;}\n'
         'fn b()->i64{return true + 1;}\n'
         'fn c(n:i64)->i64{return n;}\n'
         'fn d()->i64{return c(false);}\n'
         'fn e()->i64{return c();}\n'
         'fn main()->i64{'+a+b+'return ree;}')
    report=check(src,True)
    ds=report['diagnostics']
    assert report['recovery']=='function' and not report['complete'] and not report['limitReached']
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
    out=tmp/('never'+suffix)
    p=invoke([cc,'build',tmp/'0.gy','-o',out,'--fix-suggestions'],tmp,1)
    assert json.loads(p.stdout)['code']=='S500' and not out.exists(); n+=1
    print(json.dumps(dict(passed=n,host=host,ambiguity=results[0],recovered=[d['code'] for d in ds])))
