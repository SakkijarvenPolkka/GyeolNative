"""Check binary files, borrowed ranges and static tables using public .gy programs."""
from pathlib import Path
from tempfile import TemporaryDirectory
from random import Random
import json, struct, sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import cc,root,suffix,host,invoke

checks=0
serial=0

def check(ok,detail):
    global checks
    assert ok,detail
    checks+=1

def build(source,err=None,timed=False):
    global serial
    serial+=1
    path=work/'input.gy'
    path.write_bytes(source.encode())
    out=work/(str(serial)+suffix)
    if not timed:
        info=json.loads(invoke([cc,'check',path,'--json'],work,int(bool(err))).stdout)
        check(info.get('code')==err,info)
    cmd=[cc,'build',path,'-o',out]+(['--timed'] if timed else [])
    result=json.loads(invoke(cmd,work,int(bool(err))).stdout)
    check(result.get('code')==err and out.exists()==(err is None),result)
    return out

def run(program,*args,error=None):
    p=invoke([program,*map(str,args)],work,2 if error else 0)
    if error: check(p.stderr.startswith(error.encode()+b' '),(args,p.stderr))
    return p.stdout.splitlines()

def files():
    raw='fn main(a:str,b:str){print(write_bytes_new(b,read_bytes(a)));}'
    copy=build(raw)
    source=work/'raw-data'
    dest=work/'result'
    for payload in (b'',b'\0\x80\xff\r\n',bytes(range(256))*4097):
        source.write_bytes(payload)
        check(run(copy,source.name,dest.name)==[b'true'],len(payload))
        check(dest.read_bytes()==payload,len(payload))
        source.write_bytes(b'different')
        check(run(copy,source.name,dest.name)==[b'false'] and dest.read_bytes()==payload,'collision')
        dest.unlink()
    for name in ('','..','../nosuch','/file','\\root','a//b','a/','./','a/.','a/../b',
                 'nul','x/NUL.txt','nul .txt','x/com1','A/lpt9.tmp','COM\u00b3.txt','b/conout$',
                 'file:stream','x/<>','trailing.','a/b ','a/ z','bad\x7f'):
        run(copy,name,dest.name,error='R018')
        run(copy,source.name,name,error='R018')
    run(copy,'missing',dest.name,error='R019')
    run(copy,'src/missing',dest.name,error='R019')
    run(copy,source.name,'missing/child',error='R019')
    (work/'src'/'.nested').mkdir(parents=True)
    (work/'build').mkdir()
    for part in ('app.lang','.hidden','comp','con file','com1 trace.txt','x'*244,'숫자🌱.bin'):
        a=work/'src'/'.nested'/part
        a.write_bytes(bytes(range(256)))
        b=work/'build'/'app.gir'
        check(run(copy,'./src\\.nested/'+part,'build/app.gir')==[b'true'],part)
        check(b.read_bytes()==a.read_bytes(),part)
        check(run(copy,source.name,'build/app.gir')==[b'false'] and b.read_bytes()==a.read_bytes(),part)
        b.unlink()
    # The guard operates on each open handle, even for an in-tree link.
    link=work/'alias'
    try: link.symlink_to(work/'src',target_is_directory=True)
    except OSError as error:
        if getattr(error,'winerror',None)!=1314: raise
    else:
        run(copy,'alias/.nested/app.lang',dest.name,error='R019')
        run(copy,source.name,'alias/new',error='R019')
        check(not (work/'src'/'new').exists() and not dest.exists(),'directory link')
        leaf=work/'leaf'
        leaf.symlink_to(source)
        run(copy,leaf.name,dest.name,error='R019')
        check(run(copy,source.name,leaf.name)==[b'false'] and leaf.is_symlink(),'exclusive link')
    with source.open('wb') as stream:
        stream.seek((32<<20)+71)
        stream.write(b'\xff')
    check(run(copy,source.name,dest.name)==[b'true'],'large file')
    check(dest.read_bytes()==source.read_bytes(),'large file round trip')
    dest.unlink()
    build(raw,'S326',timed=True)
    for body,err in [('read_bytes(1)','S305'),('write_bytes_new("x","text")','S305'),
                     ('write_bytes_new("x")','S307'),('byte_slice(bytes(4),0)','S307'),
                     ('byte_slice("x",0,1)','S305'),('byte_slice(bytes(1),false,1)','S305')]:
        build('fn main(){_='+body+';}',err)
    src='fn main(){let a=bytes(10);let b:[]u8=a;let v=byte_slice(b,0,1);v[0]=0;}'
    build(src,'S304')
    build('fn escape(p:[]u8)->[]u8{return byte_slice(p,0,1);}fn main(){}','S334')
    # Exact identifier matches only. User functions win over all builtins.
    src='fn read_bytes(x:i64)=x+1'+'\n'+'fn main()=read_bytes(41)'
    check(run(build(src))==[b'42'],'shadow')
    build('fn main(){_=write_bytes_newer("x",bytes(1));}','S306')

def streams():
    raw='fn main(){write_bytes(stdin_bytes());assert(array_len(stdin_bytes())==0);}'
    exe=build(raw)
    # Include both sides of a complete chunk, a short final chunk, a
    # second chunk and input beyond the former combined arena boundary.
    for n in (0,1,255,65535,65536,1048567,1048568,1048569,2097136,(32<<20)+17):
        data=(bytes(range(256))*(1+n//256))[:n]
        check(invoke([exe],work,raw=data).stdout==data,('binary pipe',n))
    exe=build('fn main(){let a=stdin_bytes();write_bytes(byte_slice(a,1,3));write_bytes(bytes(0));}')
    check(invoke([exe],work,raw=bytes([0,255,13,10])).stdout==bytes([255,13]),'no transcoding')
    for reader in ['read_line','stdin_text']:
        for a,b in [('stdin_bytes',reader),(reader,'stdin_bytes')]:
            bad=build('fn main(){_='+a+'();_='+b+'();}')
            error=invoke([bad],work,2,raw=b'x')
            check(error.stderr.startswith(b'R021 ') and error.stdout==b'',(a,b))
    for call in ['_=stdin_bytes();','write_bytes(bytes(1));']:
        build('fn main(){'+call+'}','S326',timed=True)
    for call,code in [('_=stdin_bytes(1);','S307'),('write_bytes();','S307'),
                      ('write_bytes(1);','S305'),('let x=write_bytes(bytes(0));','S317')]:
        build('fn main(){'+call+'}',code)

def limits():
    caps=json.loads((root/'docs/language.json').read_bytes())['limits']
    for key in ('collectionArenaBytes','constantArrayPoolBytes','vectorElements','mapEntries'):
        check(caps[key] is None,key)
    path=work/'raw-data'
    raw=build("""fn main(n:i64){
        let a=read_bytes("raw-data");
        let v=byte_slice(a,array_len(a)-1,array_len(a));
        let b=bytes(n);b[n-1]=42;
        print(array_len(a));print(v[0]+b[n-1]);print(b[0]);
    }""")
    for n in [(32<<20)-24,32<<20,(32<<20)+1,40000000]:
        with path.open('wb') as stream:
            stream.seek(n-1)
            stream.write(bytes([255]))
        check(run(raw,n)==[str(n).encode(),b'297',b'0'],n)
    overflow=build('fn main(n:i64){let a=bytes(n);print(array_len(a));}')
    for n in (-1,-2**63,2**63-1,2**63-24,2**63-31,2**63-4096):
        run(overflow,n,error='R023')
    # Recover a frame across multiple allocations. Neither stale pointers
    # nor prior contents can survive the next zero-filled reservation.
    reset=build("""fn f(n:i64)->i64 {
        let x=bytes(n);let previous=x[n-1];x[n-1]=7;return previous;
    }fn main(){let p=bytes(97);p[96]=42;
        for i in 1..130 {assert(f(i*1024)==0);assert(f(i*1024)==0);}
        print(p[96]);}""")
    check(run(reset)==[b'42'],'mapping reuse')

    # Text and raw services can share a module without confusing the two
    # representations. Copy exactly the two bytes selected by the slice.
    path.write_bytes(b'a\0b')
    mixed=build("""fn main(){
        let data=read_bytes("raw-data");
        assert(write_file_new("text","ok"));
        assert(write_bytes_new("raw",byte_slice(data,1,3)));
        print(read_file("text"));
        print(array_len(read_bytes("raw")));
    }""")
    check(run(mixed)==[b'ok',b'2'] and (work/'raw').read_bytes()==b'\0b','mixed I/O')

def slices():
    src="""fn copy(d:[]mut u8,s:[]u8) {
        for i in 0..array_len(d) { d[i]=s[i]; }
    }
    fn main(a:i64,b:i64,n:i64){
        let x=read_bytes("raw-data");
        let left=byte_slice(x,0,array_len(x));
        copy(byte_slice(left,a,a+n),byte_slice(x,b,b+n));
        assert(write_bytes_new("output",x));
    }"""
    exe=build(src)
    data=bytes(range(129))
    (work/'raw-data').write_bytes(data)
    dest=work/'output'
    for a,b in [(0,0),(1,0),(0,1),(3,16),(17,1),(32,33),(0,64)]:
        for n in [0,1,7,8,15,16,17,31,32,33,64]:
            ref=bytearray(data)
            for j in range(n): ref[a+j]=ref[b+j]
            run(exe,a,b,n)
            check(dest.read_bytes()==ref,(a,b,n))
            dest.unlink()
    for args in [(-1,0,1),(10,0,-1),(0,130,0),(129,0,1),(1,0,2**63-1),(0,0,-2**63)]:
        run(exe,*args,error='R007')
        check(not dest.exists(),args)
    window=build("""fn main(a,b:i64){
        let p=read_bytes("raw-data");
        let v=byte_slice(p,a,b);
        print(array_len(v));
        assert(write_bytes_new("output",v));
    }""")
    for a,b in [(0,0),(129,129),(1,128),(0,129)]:
        check(run(window,a,b)==[str(b-a).encode()] and dest.read_bytes()==data[a:b],(a,b))
        dest.unlink()
    src="""fn main(n:i64){
        let a=bytes(n);
        let v=byte_slice(a,1,3);
        let u=byte_slice(v,0,2);
        let frozen:[]u8=u;
        u[1]=99;
        let later=bytes(n);
        print(frozen[1]+later[0]);
    }"""
    exe=build(src)
    check(run(exe,100)==[b'99'],'retain parent')
    check(run(exe,20000000)==[b'99'],'large borrowed range survives growth')
    src="""fn main(n:i64){
        let x=byte_slice(byte_slice(bytes(n),2,9),1,4);
        print(array_len(x));
        print(byte_slice(bytes(n),1,9)[0]);
        print(array_len(byte_slice(bytes(n),2,8)));
        print(bytes(n)[0]);
        _=byte_slice(bytes(n),2,4);
        print(bytes(n)[0]);
    }"""
    check(run(build(src),31000000)==[b'3',b'0',b'6',b'0',b'0'],'temporary checkpoints')
    src="""fn step(t:[]mut u8,v:i64)->i64{
        t[0]=t[0]*10+v;return v;
    }
    fn main(){
        let t=bytes(8);
        let s=byte_slice(t,step(t,1),step(t,3));
        s[1]=42;
        print(t[0]);print(t[2]);
    }"""
    check(run(build(src))==[b'13',b'42'],'evaluate bounds exactly once')
    run(build('fn main(){let a=bytes(9);let s=byte_slice(a,3,4);s[1]=0;}'),error='R007')

def tables():
    src="""fn at(i:i64)=LOOKUP[i]
    const LOOKUP=[0x2a,-17,'A',-9223372036854775808];
    const EMPTY=[];
    fn main(){
        var a=LOOKUP;a[0]=9;
        let x=[90,91];
        print(at(0));print(LOOKUP[2]);print(array_len(EMPTY));
        print(LOOKUP[3]);print(a[0]);print(x[1]);
    }"""
    check(run(build(src))==[b'42',b'65',b'0',b'-9223372036854775808',b'9',b'91'],'table snapshots')
    build('const T=[1,2];fn main(){T[0]=9;}','S304')
    build('const T=[true];fn main(){}','S335')
    build('const T=[1,2];const T=[3];fn main(){}','S335')
    run(build('const T=[1,2];fn main()=T[2]'),error='R007')
    table='const T=['+','.join(['42']*1023)+'];'
    check(run(build(table+'const U=[];fn main(){let a=[2];print(T[1022]+array_len(U)+a[0]);}'))==[b'44'],'shared literals')
    for n in (2047,2048,2049,524200):
        src='const T=['+'1,'*(n-1)+'42];const U:[]u8=[127,255];'
        src+='fn main(){print(array_len(T));print(array_sum(T));print(array_find(T,42));print(T[array_len(T)-1]+U[1]);}'
        check(run(build(src))==[str(v).encode() for v in [n,n+41,n-1,297]],('large integer table',n))
    for n in (0,1,7,8,9,15,16,17,65539):
        payload=bytes((i*193+255)%256 for i in range(n))
        src='const T:[]u8=['+','.join(map(str,payload))+'];const U=[1001,-2];'
        src+='fn main(){assert(array_len(T)=='+str(n)+');assert(U[1]==-2);write_bytes(T);}'
        exe=build(src)
        check(invoke([exe],work).stdout==payload,('packed table',n))
        image=struct.pack('<Q',n)+payload+bytes(-n%8)+struct.pack('<Qqq',2,1001,-2)
        check(exe.read_bytes().count(image)==1,('length, payload and aligned successor',n))
    for value in ('-1','256','true','0x100'):
        build('const T:[]u8=['+value+'];fn main(){}','S335')
    build('const T:[]u8=[2];fn main(){T[0]=1;}','S304')
    build('const T:[]u8=[2];fn main(){let a:[]mut u8=T;a[0]=1;}','S305')
    run(build('const T:[]u8=[];fn main()=T[0]'),error='R007')
    for use in ('var a=T;a[0]=7;', 'T[0]=1;'):
        build('const T=['+'1,'*2048+'0];fn main(){'+use+'}','S304')
    # Declaration order and file boundaries must not duplicate table storage.
    a=work/'a.gy'; b=work/'b.gy'; exe=work/('many'+suffix)
    a.write_bytes(b'fn main()=T[1]+value(0)')
    b.write_bytes(b'const T=[2,40];fn value(i:i64)=T[i]')
    invoke([cc,'check-many',a,b,'--json'],work)
    invoke([cc,'build-many','-o',exe,a,b],work)
    check(run(exe)==[b'42'],'cross-unit table')

def image(width,height,channels,dib,rng):
    stride=(width*channels+3)//4*4
    size=stride*abs(height)
    off=14+dib+13
    data=bytearray(off+size+17)
    struct.pack_into('<2sIHHI',data,0,b'BM',len(data),0,0,off)
    struct.pack_into('<IiiHHIIiiII',data,14,dib,width,height,1,channels*8,0,size,0,0,0,0)
    data[14+dib:]=rng.randbytes(len(data)-14-dib)
    expected=bytearray(data)
    for y in range(abs(height)):
        for x in range(width):
            p=off+stride*y+channels*x
            blue,green,red=data[p:p+3]
            expected[p:p+3]=bytes([(red*77+green*150+blue*29+128)//256])*3
    return data,expected

def bmp():
    rng=Random(260026)
    exe=build((root/'examples/bmp.gy').read_text('utf8'))
    src=work/'input.bmp'
    dst=work/'out.bmp'
    for i,width in enumerate([1,2,3,4,7,8,15,16,17,31,64,259,1027]):
        for channels in [3,4]:
            for sign in [-1,1]:
                height=sign*(257 if width==1027 else 5)
                data,expected=image(width,height,channels,[40,52,56,108,124][i%5],rng)
                if i%2==0: struct.pack_into('<I',data,34,0);struct.pack_into('<I',expected,34,0)
                src.write_bytes(data)
                check(run(exe,src.name,dst.name)==[str(len(data)).encode()],(width,height,channels))
                check(dst.read_bytes()==expected and src.read_bytes()==data,(width,height,channels,'payload'))
                check(run(exe,src.name,dst.name)==[b'destination exists'] and dst.read_bytes()==expected,'collision')
                dst.unlink()
    # File input and binary stdin use the same public Gyeol filter.
    for width in (1,3,1027):
        for channels in (3,4):
            data,expected=image(width,-257,channels,40,rng)
            check(invoke([exe],work,raw=data).stdout==expected,(width,channels,'pipe'))
    rejected=invoke([exe],work,2,raw=b'broken')
    check(not rejected.stdout and rejected.stderr.startswith(b'R008 '),'invalid binary stream')
    valid,_=image(3,2,3,40,rng)
    bad=[valid[:n] for n in [0,1,13,14,53,54,67,72]]
    for offset,fmt,value in [(0,'H',0),(2,'I',0),(6,'H',1),(10,'I',53),(10,'I',2**32-1),
                             (14,'I',12),(18,'i',0),(18,'i',-1),(22,'i',0),(26,'H',2),
                             (28,'H',8),(30,'I',3),(34,'I',1),(46,'I',4)]:
        data=bytearray(valid)
        struct.pack_into('<'+fmt,data,offset,value)
        bad.append(data)
    for width,height in [(2**31-1,-2**31),(1,2**31-1),(2**31-1,1)]:
        data=bytearray(valid)
        struct.pack_into('<ii',data,18,width,height)
        bad.append(data)
    short=valid[:-18]
    struct.pack_into('<I',short,2,len(short))
    bad.append(short)
    for data in bad:
        src.write_bytes(data)
        check(run(exe,src.name,dst.name)==[b'invalid or unsupported BMP'] and not dst.exists(),data[:54])

with TemporaryDirectory(dir=root/'build',prefix='binary-') as folder:
    work=Path(folder)
    files()
    streams()
    limits()
    slices()
    tables()
    bmp()
    print(json.dumps(dict(passed=checks,host=host,programs=serial,seed=260026)))
