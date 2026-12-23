"""Exercise actual native page boundaries, traps, and large array records."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys,json,hashlib
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,win,suffix,invoke
count=0
M=1<<20
def run(*args,code=0):
    global count
    p=invoke(args,work,code); count+=1
    return p
def file(name,data):
    path=work/(name+'.gy')
    path.write_bytes(data.encode() if isinstance(data,str) else data)
    return path
def build(data,code=None):
    src=file('page',data); out=work/(str(count)+suffix)
    info=json.loads(run(cc,'build',src,'-o',out,code=int(bool(code))).stdout)
    if code:
        assert info.get('code')==code and not out.exists(),(info,code)
        return info
    assert info=={'ok':True}
    return out

with TemporaryDirectory(prefix='pages-',dir=root/'build') as tmp:
    work=Path(tmp)
    # The raw source maximum is separate from the 1 MiB runtime text limit.
    tail=b'fn main()->i64{return false;}'
    n=4*M-len(tail)
    problem=build(b'\n'*n+tail,'S305')
    assert problem['line']==n+1 and problem['offset']==n+tail.index(b'false'),problem
    assert problem['span']==dict(start=problem['offset'],end=problem['offset']+5)
    build(b' '*(4*M+1),'S401')
    good=b'fn main()->i64{return 42;}'
    out=build(b' '*(4*M-len(good))+good)
    assert run(out).stdout.strip()==b'42'
    first=file('first',b' '*(4*M-1-len(good)))
    second=file('second',good)
    assert json.loads(run(cc,'check-many',first,second).stdout)=={'ok':True}
    assert json.loads(run(cc,'check-many',first,file('larger',good+b' '),code=1).stdout)['code']=='S401'
    # Exactly 1048575 lexical tokens plus EOF can reach the grammar checker.
    assert build(b'('*(M-1),'S201')['offset']==0
    assert build(b'('*M,'S401')['offset']==M
    # Deliberately put actual calls, strings, continue and break into the
    # auxiliary extension pages. Keep each body below the machine code cap.
    step='s+='+'('*22+'1'+')'*22+';'
    padding=''.join('fn pad%d()->i64{var s:i64=0;'%i+step*390+'return s;}' for i in range(15))
    tail='''fn pair(a:i64,b:i64)->i64{return a+b;}
fn main()->i64{var sum:i64=0;for n in 0..8{
 if n==1{continue;} if n==4{break;} sum+=pair(n,byte_len("결"));}
 return pad14()+sum;}'''
    data=padding+tail
    assert 15*390*48>262144
    exe=build(data)
    assert run(exe).stdout.strip()==b'404'
    assert exe.read_bytes()==build(data).read_bytes()
    if win:
        p=run(cc,'test',file('largeA',data),file('largeB',data))
        assert json.loads(p.stdout.splitlines()[-1])==dict(ok=True,total=2,failed=0)
    late=build(padding+tail.replace('pair(n,','pair(false,'),'S305')
    assert late['symbol']=='pair' and late['argIndex']==1 and late['actual']=='bool',late
    repeat=build('fn main(i:i64)->i64{var a:[i64;2048]=[7;2048];a=array_replace(a,i,19);return a[i]+array_len(a);}')
    for i in (0,1023,1024,2047): assert run(repeat,str(i)).stdout.strip()==b'2067'
    for i in (-1,2048,2**63-1): assert run(repeat,str(i),code=2).stderr.startswith(b'R007 ')
    direct=build('fn main()->i64{let a:[i64;2048]=['+','.join(map(str,range(2048)))+'];return a[2047];}')
    assert run(direct).stdout.strip()==b'2047'
    copy=build('fn main()->i64{var a:[i64;1400]=[5;1400];let b:[i64;1400]=a;a=array_replace(a,0,6);return a[0]*10+b[0];}')
    assert run(copy).stdout.strip()==b'65'
    recur=build('''fn f(n:i64)->[i64;2048] {if n==0{return [11;2048];}return f(n-1);}
fn main(n:i64)->i64{return f(n)[2047];}''')
    assert run(recur,'200').stdout.strip()==b'11'
    assert run(recur,'1000000',code=2).stderr.startswith(b'R004 ')
    build('fn main()->i64{return array_len([2;2049]);}','S409')
    build('fn main()->i64{let xs:[i64;2049]=[1];return 0;}','S409')
    build('fn main()->i64{let a:[i64;2048]=[1;2048];let b:[i64;2048]=a;let c:[i64;2048]=b;return 1;}','S410')
    print(json.dumps(dict(passed=count,host=host,sourceLimit=4*M,tokenLimit=M,largeInput=len(data.encode()),
          arrayLength=2048,tokenImage=hashlib.sha256(exe.read_bytes()).hexdigest())))
