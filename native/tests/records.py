"""Nominal layout, copy, ABI, join points, eager errors and malformed records."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke
count=0
def run(*args,code=0):
    global count
    p=invoke(args,work,code); count+=1
    return p
def make(source,error=None,many=False):
    paths=[]
    for i,text in enumerate(source if many else [source]):
        path=work/(str(i)+'.gy'); path.write_bytes(text.encode()); paths.append(path)
    dst=work/(str(count)+suffix)
    cmd=['build-many','-o',dst,*paths] if many else ['build',paths[0],'-o',dst]
    data=json.loads(run(cc,*cmd,code=int(bool(error))).stdout)
    if error:
        assert data.get('code')==error and not dst.exists(),(error,data,source)
        return data
    assert data=={'ok':True},data
    return dst
def verify(exe,expected,*args):
    actual=run(exe,*map(str,args)).stdout.decode().splitlines()
    assert actual==[str(x) for x in expected],(actual,expected)

with TemporaryDirectory(prefix='records-',dir=root/'build') as tmp:
    work=Path(tmp)
    # The short field group uses exactly the layout of individually typed fields.
    body='fn main()->i64{let k=T(5,7,false,true,"a","b");return k.x*10+k.y;}'
    group='struct T{x:i64, y:i64, a:bool,b:bool, left:str,right:str}'
    spelled='struct T{x:i64, y:i64, a:bool,b:bool, left:str,right:str}'
    short=make(group+body); long=make(spelled+body)
    verify(short,[57]); verify(long,[57])
    assert short.read_bytes()==long.read_bytes()
    tail='fn main()->i64{let k=T(3,17);return k.y-k.x;}'
    last=make('struct T{x:i64 @offset(112), // name group\n y:i64 @offset(120)}'+tail)
    verify(last,[14])
    assert bytes.fromhex('488b8080000000') in last.read_bytes()
    names=','.join(f'f{i}:i64' for i in range(16))
    verify(make('struct Many{'+names+'}fn main()->i64{let t=Many('+','.join(map(str,range(16)))+');return t.f15;}'),[15])
    verify(make('struct T{x:i64 @offset(120),y:i64 @offset(128)}'+tail),[14])
    for decl,code in [('x:i64 @offset(120),y:i64 @offset(120)','S330'),('z:bool @offset(8),x:i64 @offset(0),y:i64 @offset(8)','S330'),
                      ('x:i64,x:i64','S328'),('x:i64,y:i64,y:str','S328'),(names+',f0:i64','S328'),
                      ('x:Result,y:Result','S328'),('x,:i64','S201'),('x,y','S201'),('x,,y:i64','S201')]:
        make('struct T{'+decl+'}fn main()->unit{}',code)
    demo=make((root/'examples/records.gy').read_text('utf8'))
    verify(demo,[21],3); verify(demo,['negative count'],-1)
    decl='struct Triplet{x:i64 @offset(120), label:str @offset(0), ready:bool @offset(32)}'
    source='''fn make(n:i64)->Triplet{return Triplet(n,str_concat("결",int_text(n)),n>=0);}
fn copy(t:Triplet)->Triplet{return t;}
fn from_text(t:Triplet)->str{return t.label;}
fn main()->unit {
 var x=make(21);
 let old=copy(x);
 x=make(-9);
 print(x.x);
 print(old.x);
 print(from_text(old));
 print(x.ready);
 print(old.ready);
 print(make(5).x+make(7).x);
 print(1+old.x);
 print(old.label=="결21");
}'''
    values=[-9,21,'결21','false','true',12,22,'true']
    x=make(source+decl)
    verify(x,values)
    assert bytes.fromhex('488b8080000000') in x.read_bytes()
    verify(make([source,decl],many=True),values)
    verify(make(decl+'''fn p(a:i64)->i64{print(a);return a;}
fn enabled(a:i64)->bool{print(a);return true;}
fn txt(a:i64)->str{print(a);return "yes";}
fn main()->unit{let v=Triplet(p(1),txt(2),enabled(3));print(v.label);}'''),[1,2,3,'yes'])
    record=make(decl+'''fn run(n:i64,v:Triplet)->Triplet {
 if n==0{return v;}
 return run(n-1,Triplet(v.x+1,v.label,!v.ready));
}
fn main(n:i64)->i64{return run(n,Triplet(0,"first",true)).x;}''')
    verify(record,[123],123)
    assert run(record,'1000000',code=2).stderr.startswith(b'R004 ')
    res=make('''fn unwrap(a:Result)->i64{return value_or(a,-1);}
fn lookup(n:i64)->Result{if n<0{return Err("오류");} if n>1{return lookup(n-1);}return Ok(n);}
fn main(n:i64)->unit{
 var r=lookup(n);let before=r;r=Err("later");
 print(is_ok(before));print(unwrap(before));print(error_or(before,"ok"));print(error_or(r,"bad"));
}''')
    verify(res,['true',1,'ok','later'],30)
    verify(res,['false',-1,'오류','later'],-1)
    verify(make('''fn eager(x:i64)->i64{print(x);return x;}
fn main()->unit{print(value_or(Ok(99),eager(42)));print(error_or(Err("x"),"y"));}'''),[42,99,'x'])
    verify(make('fn main()->i64{let x=Err("bad");return value_or(x,44);}'),[44])
    verify(make('fn main()->i64{var x=0;for i in 0..10{x=x+i;}return x;}'),[45])
    verify(make('fn main()->unit{let a=[1,2];let t=true;print(a[1]);print(t);}'),[2,'true'])
    prefix='struct A{x:i64} struct B{x:i64} '
    for prog,expected,actual in [
        ('let a:A=B(1);','A','B'),('let a=A(true);','i64','bool'),
        ('let x:Result=1;','Result','i64'),('let x=Ok("x");','i64','str'),
        ('let x=Err(1);','str','i64'),('let x=value_or(Ok(99),"x");','i64','str'),
        ('let x=A(2)[0];','[i64;N]','A'),('let x=array_sum(Ok(3));','[i64;N]','Result'),
        ('let x=array_replace(A(1),0,1);','[i64;N]','A'),
        ('let x=array_len(A(5));','[i64;N]','A'),
        ('let x=is_ok(A(2));','Result','A')]:
        data=make(prefix+'fn main()->unit{'+prog+'}','S305')
        assert (data['expected'],data['actual'])==(expected,actual),data
    for call in ['A()','A(1,2)','Ok()','Err("x",2)','value_or(Ok(1))','error_or(Ok(1),"x",true)']:
        make(prefix+'fn main()->unit{let y='+call+';}','S307')
    for error,bad in [
        ('S328','struct A{x:bool}'),('S328','struct Empty{}'),('S328','struct C{x:i64,x:bool}'),
        ('S328','struct C{x:[i64;1]}'),('S328','struct C{child:A}'),('S328','struct C{x:Result}'),
        ('S328','fn A()->i64{return 0;}'),('S328','struct assert{b:bool}'),
        ('S330','struct C{x:i64 @offset(3)}'),('S330','struct C{x:i64 @offset(2147483648)}'),
        ('S330','struct C{x:i64 @offset(8),y:bool}'),('S330','struct C{x:i64 @offset(0),z:str @offset(0)}')]:
        make(prefix+bad+'fn main()->i64{return 0;}',error)
    for body in ['let x=A(2).nope;','let x=Ok(1).value;','let x=1.x;','var a=A(1);a.unknown=3;']:
        make(prefix+'fn main()->unit{'+body+'}','S329')
    full='struct Full{'+','.join('n%d:i64'%i for i in range(16))+'}'
    ctor='Full('+','.join(map(str,range(16)))+')'
    verify(make(full+'fn main()->i64{return '+ctor+'.n15;}'),[15])
    data=make(full+'fn main()->i64{return '+ctor.replace(',15)',',false)')+'.n15;}','S305')
    assert data['symbol']=='Full' and data['argIndex']==16,data
    verify(make(full[:-1]+',other:i64}fn main()->i64{return '+ctor[:-1]+',17).other;}'),[17])
    many=''.join('struct Item%d{x:i64}'%n for n in range(128))
    verify(make(many+'fn main()->i64{return Item127(17).x;}'),[17])
    verify(make(many+'struct More{x:i64} fn main()->i64{return More(22).x;}'),[22])
    make(many+'struct Item1{x:i64} fn main()->i64{return 0;}','S328')
    print(json.dumps(dict(passed=count,host=host,structs=129,fields=17,lastOffset=128,result='Ok(i64)|Err(str)')))
