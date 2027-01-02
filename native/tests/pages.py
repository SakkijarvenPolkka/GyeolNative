"""Exercise actual native page boundaries, traps, and large array records."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys,json,hashlib
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,win,suffix,invoke,dev_success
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
    info=json.loads(run(cc,'dev','build',src,'-o',out,code=int(bool(code))).stdout)
    if code:
        assert info.get('code')==code and not out.exists(),(info,code)
        return info
    assert info==dev_success()
    return out

with TemporaryDirectory(prefix='pages-',dir=root/'build') as tmp:
    work=Path(tmp)
    # Exact former boundaries and multiple extensions, including a loader
    # reallocation after BOM normalization and a late coordinate overflow.
    tail=b'fn main()->i64{return false;}'
    far=10_000_009
    good=b'fn main()->i64{return 42;}'
    fault=b'fn main(n:i64)->i64{return 42/n;}'
    for prefix,line,column in [(b'\n'*(4*M-len(tail)),4*M-len(tail)+1,1),
                               (b'\n'*far,far+1,1),(b' '*far,1,far+1)]:
        problem=build(prefix+tail,'S305')
        assert (problem['line'],problem['column'])==(line,column+tail.index(b'false')),problem
        assert problem['offset']==len(prefix)+tail.index(b'false'),problem
        assert problem['span']==dict(start=problem['offset'],end=problem['offset']+5)
        if len(prefix)==far:
            diag=run(build(prefix+fault),'0',code=2).stderr
            assert diag.startswith(('R001 %d:%d '%(line,column+fault.index(b'/'))).encode()),diag
    for n in (4*M,4*M+1,8*M+17):
        assert run(build(b' '*(n-len(good))+good)).stdout.strip()==b'42'
    f=b'fn helper(x:i64)->i64{return x+42;}'
    first=file('first',f+b' '*(4*M-1-len(f)))
    second=file('second',b'\xef\xbb\xbf'+b' '*(4*M+19)+b'fn extra()->i64{return helper(0);}')
    third=file('third',b'\xef\xbb\xbffn main()->i64{return extra();}')
    out=work/('multi'+suffix)
    run(cc,'dev','build-many','-o',out,first,second,third)
    assert run(out).stdout.strip()==b'42'
    bad=file('bad',b'\xef\xbb\xbf'+b' '*far+tail)
    error=json.loads(run(cc,'dev','check-many',first,second,bad,code=1).stdout)
    assert error['code']=='S305' and error['line']==1 and error['column']==1+far+tail.index(b'false'),error
    assert error['offset']==3+far+tail.index(b'false'),error
    for n in (M-1,M,M+7):
        assert build(b'('*n,'S201')['offset']==0
    # Deliberately put actual calls, strings, continue and break into the
    # auxiliary extension pages. Keep each body below the machine code cap.
    step='s=s+'+'('*22+'1'+')'*22+';'
    padding=''.join('fn pad%d()->i64{var s:i64=0;'%i+step*390+'return s;}' for i in range(15))
    tail='''fn pair(a:i64,b:i64)->i64{return a+b;}
fn main()->i64{var sum:i64=0;for n in 0..8{
 if n==1{continue;} if n==4{break;} sum=sum+pair(n,byte_len("결"));}
 return pad14()+sum;}'''
    data=padding+tail
    assert 15*390*48>262144
    exe=build(data)
    assert run(exe).stdout.strip()==b'404'
    assert exe.read_bytes()==build(data).read_bytes()
    if win:
        p=run(cc,'dev','test',file('largeA',data),file('largeB',data))
        assert json.loads(p.stdout.splitlines()[-1])==dict(ok=True,total=2,failed=0)
    late=build(padding+tail.replace('pair(n,','pair(false,'),'S305')
    assert late['symbol']=='pair' and late['argIndex']==1 and late['actual']=='bool',late
    # The table spills token triples, metadata, formal rows and branch links
    # into separate banks. A table of >1M bytes has over 2M lexical tokens.
    table='const BYTE:[]u8=['+'0,'*M+'7];'
    large=table+tail.replace('pad14()','BYTE[1048576]')
    assert run(build(large)).stdout.strip()==b'21'
    error=build(large.replace('pair(n,','pair(false,'),'S305')
    assert error['symbol']=='pair' and error['actual']=='bool',error
    if win:
        longfile=file('batch_source',b' '*(5*M)+large.encode())
        assert json.loads(run(cc,'dev','test',longfile,file('small_again',good),longfile).stdout.splitlines()[-1])==dict(ok=True,total=3,failed=0)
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
    wide = build('fn main()->i64{let a:[i64;2048]=[1;2048];let b:[i64;2048]=a;let c:[i64;2048]=b;return a[0]+b[999]+c[2047];}')
    assert run(wide).stdout.strip()==b'3'
    print(json.dumps(dict(passed=count,host=host,lateColumn=far+1,lateLine=far+1,tableBytes=M+1,largeInput=len(data.encode()),
          arrayLength=2048,tokenImage=hashlib.sha256(exe.read_bytes()).hexdigest())))
