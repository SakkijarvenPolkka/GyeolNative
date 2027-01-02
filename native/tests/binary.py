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
        info=json.loads(invoke([cc,'dev','check',path,'--json'],work,int(bool(err))).stdout)
        check(info.get('code')==err,info)
    cmd=[cc,'dev','build',path,'-o',out]+(['--timed'] if timed else [])
    result=json.loads(invoke(cmd,work,int(bool(err))).stdout)
    check(result.get('code')==err and out.exists()==(err is None),result)
    return out

def run(program,*args,error=None):
    p=invoke([program,*map(str,args)],work,2 if error else 0)
    if error: check(p.stderr.startswith(error.encode()+b' '),(args,p.stderr))
    return p.stdout.splitlines()

def files():
    raw='fn main(a:str,b:str)->unit{print(write_bytes_new(b,read_bytes(a)));}'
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
        build('fn main()->unit{_='+body+';}',err)
    src='fn main()->unit{let a=bytes(10);let b:[]u8=a;let v=byte_slice(b,0,1);v[0]=0;}'
    build(src,'S304')
    build('fn escape(p:[]u8)->[]u8{return byte_slice(p,0,1);}fn main()->unit{}','S334')
    # Exact identifier matches only. User functions win over all builtins.
    src='fn read_bytes(x:i64)->i64 { return x+1; }'+'\n'+'fn main()->i64 { return read_bytes(41); }'
    check(run(build(src))==[b'42'],'shadow')
    build('fn main()->unit{_=write_bytes_newer("x",bytes(1));}','S306')

def streams():
    raw='fn main()->unit{write_bytes(stdin_bytes());assert(array_len(stdin_bytes())==0);}'
    exe=build(raw)
    # Include both sides of a complete chunk, a short final chunk, a
    # second chunk and input beyond the former combined arena boundary.
    for n in (0,1,255,65535,65536,1048567,1048568,1048569,2097136,(32<<20)+17):
        data=(bytes(range(256))*(1+n//256))[:n]
        check(invoke([exe],work,raw=data).stdout==data,('binary pipe',n))
    exe=build('fn main()->unit{let a=stdin_bytes();write_bytes(byte_slice(a,1,3));write_bytes(bytes(0));}')
    check(invoke([exe],work,raw=bytes([0,255,13,10])).stdout==bytes([255,13]),'no transcoding')
    for reader in ['read_line','stdin_text']:
        for a,b in [('stdin_bytes',reader),(reader,'stdin_bytes')]:
            bad=build('fn main()->unit{_='+a+'();_='+b+'();}')
            error=invoke([bad],work,2,raw=b'x')
            check(error.stderr.startswith(b'R021 ') and error.stdout==b'',(a,b))
    for call in ['_=stdin_bytes();','write_bytes(bytes(1));']:
        build('fn main()->unit{'+call+'}','S326',timed=True)
    for call,code in [('_=stdin_bytes(1);','S307'),('write_bytes();','S307'),
                      ('write_bytes(1);','S305'),('let x=write_bytes(bytes(0));','S317')]:
        build('fn main()->unit{'+call+'}',code)

def decoding():
    decoder=build("""fn own(input:[]u8)->str {return bytes_text(byte_slice(input,1,array_len(input)-1));}
    fn main()->unit{
        let v=stdin_bytes();let s=own(v);v[1]=65;
        print(byte_len(s));print(codepoint_count(s));print(s);
    }""")
    for data in [b'X',b'a\x00b','🌱결!'.encode(),('🌱abc'*200000).encode()]:
        expect=str(len(data)).encode()+b'\n'+str(len(data.decode())).encode()+b'\n'+data+b'\n'
        check(invoke([decoder],work,raw=b'\xff'+data+b'\xfe').stdout.replace(b'\r\n',b'\n')==expect,'snapshot')
    temporary=build('fn main()->unit{print(bytes_text(stdin_bytes()));}')
    for stream in [b'',b'hi','🌱'.encode()]:
        check(invoke([temporary],work,raw=stream).stdout.rstrip(b'\r\n')==stream,'temporary')
    for stream in [b'\x80',b'\xc2',b'\xc0\x80',b'\xed\xa0\x80',b'\xf0\x9f',b'\xf4\x90\x80\x80']:
        p=invoke([temporary],work,2,raw=stream)
        check(not p.stdout and p.stderr.startswith(b'R013 '),stream)
    check(run(build('const T:[]u8=[65,66];fn main()->unit{print(bytes_text(T));}'))==[b'AB'],'table')
    build('fn main()->unit{print(bytes_text(1));}','S305')
    build('fn main()->unit{print(bytes_text());}','S307')

def limits():
    caps=json.loads((root/'docs/language.json').read_bytes())['limits']
    for key in ('collectionArenaBytes','constantArrayPoolBytes','vectorElements','mapEntries'):
        check(caps[key] is None,key)
    path=work/'raw-data'
    raw=build("""fn main(n:i64)->unit{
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
    overflow=build('fn main(n:i64)->unit{let a=bytes(n);print(array_len(a));}')
    for n in (-1,-2**63,2**63-1,2**63-24,2**63-31,2**63-4096):
        run(overflow,n,error='R023')
    # Recover a frame across multiple allocations. Neither stale pointers
    # nor prior contents can survive the next zero-filled reservation.
    reset=build("""fn f(n:i64)->i64 {
        let x=bytes(n);let previous=x[n-1];x[n-1]=7;return previous;
    }fn main()->unit{let p=bytes(97);p[96]=42;
        for i in 1..130 {assert(f(i*1024)==0);assert(f(i*1024)==0);}
        print(p[96]);}""")
    check(run(reset)==[b'42'],'mapping reuse')

    # Text and raw services can share a module without confusing the two
    # representations. Copy exactly the two bytes selected by the slice.
    path.write_bytes(b'a\0b')
    mixed=build("""fn main()->unit{
        let data=read_bytes("raw-data");
        assert(write_file_new("text","ok"));
        assert(write_bytes_new("raw",byte_slice(data,1,3)));
        print(read_file("text"));
        print(array_len(read_bytes("raw")));
    }""")
    check(run(mixed)==[b'ok',b'2'] and (work/'raw').read_bytes()==b'\0b','mixed I/O')

def slices():
    src="""fn copy(d:[]mut u8,s:[]u8)->unit {
        for i in 0..array_len(d) { d[i]=s[i]; }
    }
    fn main(a:i64,b:i64,n:i64)->unit{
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
    window=build("""fn main(a:i64,b:i64)->unit{
        let p=read_bytes("raw-data");
        let v=byte_slice(p,a,b);
        print(array_len(v));
        assert(write_bytes_new("output",v));
    }""")
    for a,b in [(0,0),(129,129),(1,128),(0,129)]:
        check(run(window,a,b)==[str(b-a).encode()] and dest.read_bytes()==data[a:b],(a,b))
        dest.unlink()
    src="""fn main(n:i64)->unit{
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
    src="""fn main(n:i64)->unit{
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
    fn main()->unit{
        let t=bytes(8);
        let s=byte_slice(t,step(t,1),step(t,3));
        s[1]=42;
        print(t[0]);print(t[2]);
    }"""
    check(run(build(src))==[b'13',b'42'],'evaluate bounds exactly once')
    run(build('fn main()->unit{let a=bytes(9);let s=byte_slice(a,3,4);s[1]=0;}'),error='R007')

def tables():
    src="""fn at(i:i64)->i64 { return LOOKUP[i]; }
    const LOOKUP=[0x2a,-17,'A',-9223372036854775808];
    const EMPTY=[];
    fn main()->unit{
        var a=LOOKUP;a[0]=9;
        let x=[90,91];
        print(at(0));print(LOOKUP[2]);print(array_len(EMPTY));
        print(LOOKUP[3]);print(a[0]);print(x[1]);
    }"""
    check(run(build(src))==[b'42',b'65',b'0',b'-9223372036854775808',b'9',b'91'],'table snapshots')
    build('const T=[1,2];fn main()->unit{T[0]=9;}','S304')
    build('const T=[true];fn main()->unit{}','S335')
    build('const T=[1,2];const T=[3];fn main()->unit{}','S335')
    run(build('const T=[1,2];fn main()->i64 { return T[2]; }'),error='R007')
    table='const T=['+','.join(['42']*1023)+'];'
    check(run(build(table+'const U=[];fn main()->unit{let a=[2];print(T[1022]+array_len(U)+a[0]);}'))==[b'44'],'shared literals')
    for n in (2047,2048,2049,524200,524287,524288,524289):
        src='const T=['+'1,'*(n-1)+'42];const U:[]u8=[127,255];'
        src+='fn main()->unit{print(array_len(T));print(array_sum(T));print(array_find(T,42));print(T[array_len(T)-1]+U[1]);}'
        check(run(build(src))==[str(v).encode() for v in [n,n+41,n-1,297]],('large integer table',n))
    # The original inline bank, extension pages and a packed successor
    # all belong to a read-only suffix. Exercise the image grow path too.
    n=(1<<20)+16385
    src='const T=['+'5,'*(n-1)+'-42];const U:[]u8=[1,2,3,0,255];const LAST=[10,-3];'
    src+='fn main()->unit{print(T[524287]);print(T[array_len(T)-1]);print(U[4]);print(LAST[1]);}'
    native=build(src)
    check(run(native)==[b'5',b'-42',b'255',b'-3'],'extended literal references')
    other='windows-x64' if host=='linux-x64' else 'linux-x64'
    cross=work/'tables.cross'
    invoke([cc,'dev','build',work/'input.gy','-o',cross,'--target',other],work)
    expected=struct.pack('<Q',n)+struct.pack('<q',5)*(n-1)+struct.pack('<qQ8sQqq',-42,5,bytes([1,2,3,0,255]),2,10,-3)
    for target,path in ((host,native),(other,cross)):
        raw=path.read_bytes()
        if target=='windows-x64':
            pe=struct.unpack_from('<I',raw,60)[0]
            at=pe+24+struct.unpack_from('<H',raw,pe+20)[0]
            sections=struct.unpack_from('<H',raw,pe+6)[0]
            table,=[j for j in range(at,at+40*sections,40) if raw[j:j+8]==b'.gconst\0']
            size,base,length,first=struct.unpack_from('<IIII',raw,table+8)
            check(size==length and base+size==struct.unpack_from('<I',raw,pe+80)[0],target)
            check(struct.unpack_from('<I',raw,table+36)[0]==0x40000040,target)
        else:
            segments=[struct.unpack_from('<IIQQQQQQ',raw,64+56*i) for i in range(struct.unpack_from('<H',raw,56)[0])]
            loads=[s for s in segments if s[0]==1]
            check([s[1] for s in loads]==[4,5,6,4] and all(a[3]+a[6]<=b[3] for a,b in zip(loads,loads[1:])),target)
            ro=loads[-1]
            first=ro[2]
            length=ro[5]
            check(ro[2]%4096==ro[3]%4096 and ro[6]==ro[5],target)
        check(length==(len(expected)+4095)//4096*4096 and first+length==len(raw),(first,length,len(raw)))
        check(raw[first:]==expected+bytes(length-len(expected)),target)
    for n in (0,1,7,8,9,15,16,17,65539):
        payload=bytes((i*193+255)%256 for i in range(n))
        src='const T:[]u8=['+','.join(map(str,payload))+'];const U=[1001,-2];'
        src+='fn main()->unit{assert(array_len(T)=='+str(n)+');assert(U[1]==-2);write_bytes(T);}'
        exe=build(src)
        check(invoke([exe],work).stdout==payload,('packed table',n))
        image=struct.pack('<Q',n)+payload+bytes(-n%8)+struct.pack('<Qqq',2,1001,-2)
        check(exe.read_bytes().count(image)==1,('length, payload and aligned successor',n))
    for value in ('-1','256','true','0x100'):
        build('const T:[]u8=['+value+'];fn main()->unit{}','S335')
    build('const T:[]u8=[2];fn main()->unit{T[0]=1;}','S304')
    build('const T:[]u8=[2];fn main()->unit{let a:[]mut u8=T;a[0]=1;}','S305')
    run(build('const T:[]u8=[];fn main()->i64 { return T[0]; }'),error='R007')
    for use in ('var a=T;a[0]=7;', 'T[0]=1;'):
        build('const T=['+'1,'*2048+'0];fn main()->unit{'+use+'}','S304')
    # Declaration order and file boundaries must not duplicate table storage.
    a=work/'a.gy'; b=work/'b.gy'; exe=work/('many'+suffix)
    a.write_bytes(b'fn main()->i64 { return T[1]+value(0); }')
    b.write_bytes(b'const T=[2,40];fn value(i:i64)->i64 { return T[i]; }')
    invoke([cc,'dev','check-many',a,b,'--json'],work)
    invoke([cc,'dev','build-many','-o',exe,a,b],work)
    check(run(exe)==[b'42'],'cross-unit table')

def literals():
    def record(value):
        payload=value.encode()
        points=b''.join(struct.pack('<I',ord(c)) for c in value)
        return struct.pack('<II',len(payload),len(value))+payload+points+bytes(-(len(payload)+len(points))%8)
    # Start the scalar index at every byte alignment. Exercise decoded
    # escapes, supplementary scalars and embedded zeroes together.
    for pad in range(8):
        value='x'*pad+'결🙂é\0\\"\n\t\r'
        literal='"'+'x'*pad+r'결🙂é\0\\\"\n\t\r"'
        parts=[f'assert(codepoint_at(x,{i})=={ord(c)});' for i,c in enumerate(value)]
        exe=build('fn main()->unit{let x='+literal+';'+''.join(parts)+
                  'print(byte_len(x));print(codepoint_count(x));}')
        check(run(exe)==[str(n).encode() for n in (len(value.encode()),len(value))],pad)
        check(exe.read_bytes().count(record(value))==1,pad)
    # The UTF-8 payload and its index cross multiple sparse pages. A second
    # spelling in a different function must share this read-only record.
    word='x'*((1<<20)+1)+'끝🙂'
    source='fn same(x:str)->bool{return x=="'+word+'";}\n'
    source+='const B:[]u8=[7,0,255];const I=[-42,1000];'
    source+='fn main()->unit{let t="'+word+'";assert(same(t));print(byte_len(t));print(codepoint_count(t));'
    source+='print(codepoint_at(t,codepoint_count(t)-1));print(B[2]+I[0]);}'
    exe=build(source)
    check(run(exe)==[str(x).encode() for x in (len(word.encode()),len(word),ord(word[-1]),213)],'long literal')
    both=struct.pack('<II',len(word.encode()),len(word))+word.encode()
    both+=struct.pack('<I',120)*(len(word)-2)+struct.pack('<II',ord(word[-2]),ord(word[-1]))
    both+=bytes(-len(both)%8)+struct.pack('<Q8sQqq',3,bytes([7,0,255]),2,-42,1000)
    cross=work/'literals.cross'
    invoke([cc,'dev','build',work/'input.gy','-o',cross,'--target',
            'linux-x64' if host=='windows-x64' else 'windows-x64'],work)
    for path in (exe,cross):
        raw=path.read_bytes()
        check(raw.count(word.encode())==1 and raw.count(both)==1,path.name)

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
                again=invoke([exe,src.name,dst.name],work,2)
                check(not again.stdout and again.stderr.splitlines()==[b'destination exists'] and dst.read_bytes()==expected,'collision')
                dst.unlink()
    # File input and binary stdin use the same public Gyeol filter.
    for width in (1,3,1027):
        for channels in (3,4):
            data,expected=image(width,-257,channels,40,rng)
            check(invoke([exe],work,raw=data).stdout==expected,(width,channels,'pipe'))
    rejected=invoke([exe],work,2,raw=b'broken')
    check(not rejected.stdout and rejected.stderr.splitlines()==[b'invalid or unsupported BMP'],'invalid binary stream')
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
        p=invoke([exe,src.name,dst.name],work,2)
        check(not p.stdout and p.stderr.splitlines()==[b'invalid or unsupported BMP'] and not dst.exists(),data[:54])
    usage=invoke([exe,'only-one'],work,2)
    check(not usage.stdout and usage.stderr.splitlines()==[b'expected input and output paths'],usage)

with TemporaryDirectory(dir=root/'build',prefix='binary-') as folder:
    work=Path(folder)
    files()
    streams()
    decoding()
    limits()
    slices()
    tables()
    literals()
    bmp()
    print(json.dumps(dict(passed=checks,host=host,programs=serial,seed=260026)))
