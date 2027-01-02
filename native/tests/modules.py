"""Import scope, stable IDs and assertions across native compilation units."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke,dev_success
count=0
def run(*args,code=0):
    global count
    p=invoke(args,work,code); count+=1
    return p
def make(*units,err=None):
    paths=[]
    for i,body in enumerate(units):
        path=work/(str(i)+'.gy')
        path.write_bytes(body.encode())
        paths.append(path)
    exe=work/(str(count)+suffix)
    info=json.loads(run(cc,'dev','build-many','-o',exe,*paths,code=int(bool(err))).stdout)
    if err:
        assert info.get('code')==err and not exe.exists(),(err,info,units)
        return info
    assert info==dev_success()
    return exe
def out(exe,*args,expected):
    actual=run(exe,*map(str,args)).stdout.decode().splitlines()
    assert actual==[str(v) for v in expected],actual

with TemporaryDirectory(prefix='modules-',dir=root/'build') as tmp:
    work=Path(tmp)
    price=(root/'examples/prices.gy').read_text('utf8')
    main=(root/'examples/order.gy').read_text('utf8')
    first=make(main,price)
    out(first,expected=[42]); out(make(price,main),expected=[42])
    assert b'prices.net' not in first.read_bytes() and b'Preserve signed' not in first.read_bytes()
    left='module left; fn amount(n:i64)->i64{return n+1;}'
    right='module right; fn amount(n:i64)->i64{return n*3;}'
    app='import left; import right; fn main()->i64{return left.amount(3)+right.amount(4);}'
    out(make(left,right,app),expected=[16])
    out(make(left,'module left; fn local()->i64{return amount(4);}',
             'import left;fn main()->i64{return left.local();}'),expected=[5])
    out(make('import a;fn main()->unit{a.report(42);}',
             'module a;fn report(n:i64)->unit{print(n);}'),expected=[42])
    out(make('import x;fn main()->i64{return x.main();}','module x;fn main()->i64{return 12;}'),expected=[12])
    out(make('import x;','module x;','fn main()->i64{return 23;}'),expected=[23])
    out(make('fn main()->i64{let module=7;let import=9;return module+import;}'),expected=[16])
    make(left,left,app,err='S331')
    make(left,left,'fn main()->i64{return 1;}',err='S301')
    make(left,'fn main()->i64{return left.amount(2);}',err='S331')
    make(left,'import left;fn main()->i64{return amount(3);}',err='S306')
    make(left,'import left;fn main()->i64{return left.max(1,2);}',err='S306')
    make(left,'import left;import left;fn main()->i64{return 0;}',err='S331')
    make('import missing;fn main()->i64{return 0;}',err='S331')
    make('module a; import a;fn main()->i64{return 0;}',err='S331')
    make('module a; fn main()->i64{return 0;}',err='S308')
    make('fn hello()->i64{return 1;} module x; fn main()->i64{return 0;}',err='S201')
    make('module','a;fn main()->i64{return 0;}',err='S316')
    a='module a;import b;fn f(n:i64)->i64{if n==0{return 17;}return b.f(n-1);}'
    b='module b;import a;fn f(n:i64)->i64{if n==0{return 18;}return a.f(n-1);}'
    rec=make(a,b,'import a;fn main(n:i64)->i64{return a.f(n);}')
    out(rec,53,expected=[18]); out(rec,1024,expected=[17])
    assert run(rec,'1000000',code=2).stderr.startswith(b'R004 ')
    danger='module a;fn assert(v:bool)->unit{} fn bad()->unit{assert(false);}'
    for expr in ('a.bad();','a.assert(false);','assert(false);'):
        e=make(danger,'import a;fn main()->unit{'+expr+'}')
        assert run(e,code=2).stderr.startswith(b'R008 ')
    plain='fn main()->i64{return 42;}'
    annotated='@id("entry.v1") @intent("왼쪽과 오른쪽의 합") '+plain
    assert make(plain).read_bytes()==make(annotated).read_bytes()
    moved='@id("entry.v1") fn helper()->i64{return 1;}'
    make(moved,annotated,err='S332')
    make('@id("id")',plain,err='S316')
    for tag in ('@id("")','@id("안녕")','@id("a b")','@id("'+'a'*129+'")','@intent("")',
                '@intent("a\\b")','@intent("a\nb")','@id("a")@id("b")','@intent("x")@id("b")'):
        make(tag+plain,err='S332')
    many=''.join('@id("id%d") @intent("%s") fn t%d()->unit{}'%(i,'결'*100,i) for i in range(100))
    out(make(many,plain),expected=[42])
    print(json.dumps(dict(passed=count,host=host,protected='R008',attributesInData=False)))
