"""Scale, value semantics and native call ABI boundaries on each host."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys, json, struct, hashlib
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root, cc, win, host, suffix, invoke, prologue, epilogue

count=0
def run(*cmd,code=0):
    global count
    p=invoke(cmd,work,code)
    count+=1
    return p

def build(source,err=None,target=host):
    src=work/'t.gy'
    src.write_bytes(source if isinstance(source,bytes) else source.encode())
    dst=work/(str(count)+suffix)
    info=json.loads(run(cc,'build',src,'-o',dst,'--target',target,code=int(bool(err))).stdout)
    if err:
        assert not dst.exists() and info.get('code')==err,(info,err)
        return info
    assert info=={'ok':True} and dst.exists()
    return dst

def output(program,*args,expected):
    result=run(program,*map(str,args)).stdout.decode().splitlines()
    assert result==[str(item) for item in expected],(result,expected)
def trap(program,err,*args):
    p=run(program,*map(str,args),code=2)
    assert p.stderr.startswith(err.encode()+b' '),(p.stderr[:200],err)

def flat(n):
    return ''.join('fn f%d()->i64{return %d;}\n'%(i,i) for i in range(1,n))+'fn main()->i64{return f%d()+f1();}'%(n-1)
def chain(n):
    return ('fn main()->i64{return a1();}\n'+
            ''.join('fn a%d()->i64{return a%d();}\n'%(i,i+1) for i in range(1,n-1))+
            'fn a%d()->i64{return 73;}'%(n-1))

def unwind(data,expected):
    # Record range, export count, sort order and non-overlap in .pdata.
    u=lambda p:struct.unpack_from('<I',data,p)[0]
    assert data[:2]==b'MZ' and u(292)%12==0
    # Extended output reserves virtual address space for the possible
    # exception ranges but only stores records that belong to this image.
    assert u(488)==(u(292)+511)//512*512,(expected,u(488),u(292))
    assert u(492)+u(488)==u(532)
    assert not any(data[u(492)+u(292):u(532)])
    entries=[struct.unpack_from('<III',data,u(492)+i*12) for i in range(u(292)//12)]
    assert all(s<e and uw!=0 for s,e,uw in entries)
    assert all(a[1]<=b[0] for a,b in zip(entries,entries[1:]))
    user=entries[-expected:]
    for start,end,uw in user:
        assert data.startswith(prologue,start-3072)
        assert data[end-3072-len(epilogue):end-3072]==epilogue
    assert data.count(prologue)==expected,len(user)
    return len(user)

with TemporaryDirectory(prefix='limits-',dir=root/'build') as temp:
    work=Path(temp)
    tree={}
    for n in (255,256,257,512,1024,1025,2048,2049,4097,8193):
        text=flat(n)
        file=build(text)
        output(file,expected=[n])
        pe=file if win else build(text,target='windows-x64')
        tree[n]=unwind(pe.read_bytes(),n) if n>256 else n
        if n==8193:
            assert file.read_bytes()==build(text).read_bytes()
            fingerprint=hashlib.sha256(file.read_bytes()).hexdigest()
    build(flat(8193)+'fn f8192()->i64{return 7;}','S301')
    # Short relative names keep the command within the Windows argv limit.
    names=[f'm{i}.gy' for i in range(513)]
    for i,name in enumerate(names):
        source=f'fn u{i}()->i64{{return {i};}}'
        if i==0: source='fn main()->i64{return u64()+u128()+u256()+u512();}'
        (work/name).write_bytes((b'\xef\xbb\xbf' if i%2==0 else b'')+source.encode())
    joined=work/('many'+suffix)
    run(cc,'build-many','-o',joined,*names)
    output(joined,expected=[960])
    last=b'\xef\xbb\xbf// \xe2\x98\x83\nfn u512()->i64{return false;}'
    (work/names[-1]).write_bytes(last)
    err=json.loads(run(cc,'check-many',*names,code=1).stdout)
    assert (err['code'],err['fileIndex'])==('S305',len(names)),err
    assert last[err['span']['start']:err['span']['end']]==b'false',err
    # A very long DAG needs guards regardless of cycle detection.
    output(build(chain(270)),expected=[73])
    trap(build(chain(1024)),'R004')
    x=(root/'examples/eight.gy').read_text('utf8')
    exe=build(x)
    output(exe,expected=[204])
    raw=exe.read_bytes()
    for i in range(4):
        assert bytes.fromhex('48894424')+bytes([8*i]) in raw
        assert bytes.fromhex('488b8424')+struct.pack('<I',1120+8*i) in raw
    for n in range(5,9):
        params=','.join('a%d:i64'%i for i in range(1,n+1))
        values=','.join(str(i) for i in range(1,n+1))
        args=','.join(f'mark({i})' for i in range(1,n+1))
        calc='+'.join(f'a{i}*{i}' for i in range(1,n+1))
        code=f'fn test({params})->i64{{return {calc};}}fn mark(x:i64)->i64{{print(x);return x;}}fn main()->i64{{return test({args});}}'
        output(build(code),expected=[*range(1,n+1),sum(i*i for i in range(1,n+1))])
        wrong=code.replace(args,values[:-1]+'false')
        data=build(wrong,'S305')
        assert (data['symbol'],data['argIndex'],data['expected'],data['actual'])==('test',n,'i64','bool')
        assert wrong[data['span']['start']:data['span']['end']]=='false'
    data=build(x.replace(',7,8);',',7);'),'S307')
    assert data['argIndex']==8 and data['expected']==8 and data['actual']==7,data
    data=build(x.replace(',7,8);',',7,8,9);'),'S307')
    assert data['argIndex']==9 and data['expected']==8 and data['actual']==9
    build(x.replace(',h:i64)',',h:i64,i:i64)'),'S404')
    build('fn main(a:i64,b:i64,c:i64,d:i64,e:i64)->i64{return e;}','S308')
    build('fn bad(a:[i64;2],b:[i64;2],c:[i64;2],d:[i64;2],e:[i64;2])->[i64;2]{kernel u16x8{return e;}}fn main()->i64{return 0;}','S320')
    output(build(x.replace('7,8);','7,weighted(1,2,3,4,5,6,7,8));')),expected=[204-64+8*204])
    values=build('''fn f(n:i64,a:i64,b:i64,c:i64,d:bool,s:str,x:[i64;2],last:i64)->i64{
 if n>0 {return f(n-1,a,b,c,d,s,x,last+1);}
 if !d {return 0;}
 return a+b+c+codepoint_count(s)+x[0]+x[1]+last;}
 fn main(n:i64)->i64 {return f(n,1,2,3,true,"결🌱",[4,5],6);}''')
    output(values,50,expected=[73])
    trap(values,'R004',5000)
    cyc=build(flat(1024).replace('return 1023;','return f1023();'))
    trap(cyc,'R004')
    # The call-site link and jump lists occupy distinct token slots.
    nested=x.split('fn main')[0]+'''fn main()->i64{
 var s:i64=0;
 for i in 0..10 {if i==1 {continue;} if i==5 {break;} s+=weighted(1,2,3,4,5,6,7,8);}
 return s;}'''
    output(build(nested),expected=[816])
    print(json.dumps(dict(passed=count,host=host,unwind=tree,arguments=8,deepDag='R004',image8193=fingerprint,sourceFiles=len(names))))
