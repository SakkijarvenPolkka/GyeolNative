"""Scale, value semantics and native call ABI boundaries on each host."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys, json, struct, hashlib
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root, cc, win, host, suffix, invoke, prologue, epilogue, dev_success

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
    info=json.loads(run(cc,'dev','build',src,'-o',dst,'--target',target,code=int(bool(err))).stdout)
    if err:
        assert not dst.exists() and info.get('code')==err,(info,err)
        return info
    assert info==dev_success() and dst.exists()
    return dst

def output(program,*args,expected):
    result=run(program,*map(str,args)).stdout.decode().splitlines()
    assert result==[str(item) for item in expected],(result,expected)
def trap(program,err,*args):
    p=run(program,*map(str,args),code=2)
    assert p.stderr.startswith(err.encode()+b' '),(p.stderr[:200],err)

def wide_frames():
    # All these values depend on a runtime input. The call uses every one
    # after the final declaration, so dead-code removal cannot hide a cap.
    for n in (9,31,32,33,63,64,65,100,129):
        names=[f'p{i}' for i in range(n)]
        locals_=[f'v{i}' for i in range(n)]
        args=','.join(locals_)
        decl=''.join(f'let v{i}=seed+{i};' for i in range(n))
        fields=','.join(x+':i64' for x in names)
        total='+'.join(f'{x}*{i+1}' for i,x in enumerate(names))
        prefix=f'fn weigh({fields})->i64{{return {total};}}'
        src=prefix+f'fn main(seed:i64)->i64{{{decl}return weigh({args});}}'
        binary=build(src)
        for seed in (-19,0,31):
            answer=sum((i+seed)*(i+1) for i in range(n))
            output(binary,seed,expected=[answer])
        if n==100:
            bad=src.replace('v98,v99);','v98,false);')
            report=build(bad,'S305')
            assert (report['symbol'],report['argIndex'])==('weigh',100),report
            assert bad[report['span']['start']:report['span']['end']]=='false',report
            report=build(src.replace(',v99);',');'),'S307')
            assert (report['expected'],report['actual'],report['argIndex'])==(100,99,100),report
    # The low frontier holds two 2,049-word snapshots. After the first
    # 32 bindings, locals grow down from the measured end. Touch both frontiers.
    for n in (410,411,412):
        bindings=''.join(f'let v{i}=seed+{i};' for i in range(n))
        arrays='var a=[0;2048];var b=[0;2048];'
        for body in (bindings+arrays,arrays+bindings):
            # Every binding crosses both reservations. Dead homes can now
            # be reused and would no longer exercise a full extension.
            read='+'.join(f'v{i}' for i in range(1,n))
            src='fn main(seed:i64)->i64{'+body+'a[0]=v0;b[2047]=seed+444;return a[0]+b[2047]+'+read+';}'
            output(build(src),11,expected=[11*n+n*(n-1)//2+11+444])
    # Every value is read exactly once, including the old slot holding
    # the initializer of the next binding. No extra homes are needed.
    for n in (1024,1536,2048):
        chain=''.join(f'let v{i+1}=v{i}+1;' for i in range(n))
        source='fn main(seed:i64)->i64{let v0=seed;'+chain+f'return v{n};'+'}'
        output(build(source),39,expected=[39+n])
        info=json.loads(run(cc,'inspect',work/'t.gy','--symbols').stdout)
        frame=info['functions'][0]['machine']
        assert frame['validationPeak']==frame['reservedWords']==0,frame
    # A local outside a loop must survive repeated iterations, even if
    # there is no later textual mention after the first declaration.
    output(build('fn main(seed:i64)->i64{var t=0;let y=seed+3;for i in 0..8{let a=y+i;let b=a*2;t=t+b;}return t;}'),5,expected=[184])
    build('fn main()->i64{let x=1;let y=2;let x=x+y;return 3;}','S302')
    build('fn main()->i64{if true{let c=2;}let x=4;return c;}','S303')
    # Force a long probe chain. The name index still resolves exact names.
    from collections import defaultdict
    buckets=defaultdict(list)
    for i in range(1000000):
        name=f'probe{i}'
        h=0
        for c in name.encode(): h=(131*h+c)%32768
        group=buckets[h]
        group.append(name)
        if len(group)==20: break
    assert len(group)==20
    bindings=''.join('let '+name+'='+str(i)+';' for i,name in enumerate(group))
    output(build('fn main()->i64{'+bindings+'return '+'+'.join(group)+';}'),expected=[190])
    build('fn main()->i64{'+bindings+'let '+group[-1]+'=0;return 0;}','S302')
    # The validation ABI stages every wide call before the optimizer can
    # inline a pure callee. Report both numbers at the old boundary.
    fields=','.join('p%d'%i for i in range(9))
    tiny='fn sum9('+fields.replace(',',':i64,')+':i64)->i64{return '+fields.replace(',','+')+';}'
    arrays='var a=[0;1500];var b=[0;1500];var c=[0;1468];'
    src=tiny+'fn main(x:i64)->i64{'+arrays+'return sum9(x,1,2,3,4,5,6,7,8);}'
    output(build(src),60,expected=[96])
    report=json.loads(run(cc,'inspect',work/'t.gy','--symbols').stdout)
    machine=next(v['machine'] for v in report['functions'] if v['name']=='main')
    query=json.loads(run(cc,'query',work/'t.gy','--function','main').stdout)
    assert query['symbol']['machine']==machine,query['symbol']
    assert machine['ir']['inlinedCalls']==1 and machine['reservedWords']==4471,machine
    assert machine['frameLimit']>4480
    for key,value in [('validationPeak',4480),('remainingBeforeOptimization',machine['frameLimit']-4480),
                      ('argumentStaging',9),('finalReserved',4471)]:
        assert machine[key]==value,machine
    output(build(src.replace(';1468]',';1469]')),60,expected=[96])
    # Runtime selection of sibling payload size. Keep a parent live,
    # outgrow two cached depths, then revisit the original small sibling.
    def activation(k):
        body=''.join(f'var a{i}=[{i+1};2048];' for i in range(k))
        return (f'fn grow{k}(x:i64)->i64{{'+body+
                f'a{k-1}[2047]=x;var tmp=[x,1];return a0[0]+a{k-1}[2047]+tmp[0];}}')
    large=activation(3)+activation(9)+activation(24)+'''fn walk(n:i64)->i64{
        var keep=[3;2048];var other=[5;2048];var third=[7;2048];third[2047]=n;
        let x=grow3(n);let y=grow24(n);let z=grow9(n);
        if n==0{return 11;}
        let child=walk(n-1);
        assert(keep[0]+other[2047]+third[2047]==8+n);
        return x+y+z+child;
    }fn main(n:i64)->i64{return walk(n);}'''
    program=build(large)
    for n in (0,1,7,31):
        output(program,n,expected=[11+sum(3+6*i for i in range(1,n+1))])
    # Cross the old argument frontier and the inline binding table.
    # Read the highest argument in a loop to exercise allocation metadata.
    n=4513
    params=','.join(f'a{i}:i64' for i in range(n))
    args=','.join([str(i) for i in range(n-1)]+['x'])
    wide=(f'fn readBack({params})->i64{{var acc=a1;for j in 0..4{{acc=acc+a{n-1};}}return acc;}}'
          f'fn main(x:i64)->i64{{return readBack({args});}}')
    app=build(wide)
    for x in (-9,17,402):
        output(app,x,expected=[1+4*x])
    build(wide.replace(f'a{n-1}:i64','a0:i64'),'S302')
    bad=wide.replace('x);}', 'false);}')
    assert build(bad,'S305')['argIndex']==n
    # Wide arguments are evaluated once, in order, even when a parameter
    # has no use in the inlined body.
    first=tiny[:tiny.index('return')]+'return p0+p8;}'
    marks=','.join(f'tick({i})' for i in range(9))
    side='fn tick(i:i64)->i64{print(i);return i;}'
    output(build(first+side+'fn main()->i64{return sum9('+marks+');}'),expected=[*range(9),8])
    # The ninth argument is itself a wide call. Observe the full order.
    mark='fn mark(x:i64)->i64{print(x);return x;}'
    ids=','.join(f'p{i}:i64' for i in range(9))
    total='+'.join(f'p{i}*{i+1}' for i in range(9))
    fn=f'fn sum9({ids})->i64{{return {total};}}'
    inner='sum9('+','.join(f'mark({i})' for i in range(9,18))+')'
    outer='sum9('+','.join(f'mark({i})' for i in range(1,9))+','+inner+')'
    out=build(mark+fn+'fn main()->i64{return '+outer+';}')
    output(out,expected=[*range(1,18),204+9*sum((9+i)*(1+i) for i in range(9))])
    # Distinct values 64 slots apart must never share a write or use bit.
    locals_=''.join(f'var v{i}=seed+{i};' for i in range(100))
    loop='for i in 0..20 {v1=v1+i;v65=v65+v1*3;v99=v99+v65+v1;}'
    read='+'.join(f'v{i}' for i in range(100))
    exe=build(f'fn main(seed:i64)->i64{{{locals_}{loop}return {read};}}')
    vals=list(range(11,111))
    for i in range(20):
        vals[1]+=i
        vals[65]+=vals[1]*3
        vals[99]+=vals[65]+vals[1]
    output(exe,11,expected=[sum(vals)])
    # Mixed aggregates stay disjoint from high slots before and after a call.
    pair='fn probe(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64,g:i64,h:i64,flag:bool,t:str,p:[i64;2])->i64{if !flag{return 0;}return a+h+codepoint_count(t)+p[1];}'
    call='probe(v0,2,3,4,5,6,7,v99,true,"abc",p)'
    exe=build(pair+f'fn main(seed:i64)->i64{{{locals_}var p=[v39,v98];let z={call};return z+p[0]+v99;}}')
    output(exe,1,expected=[1+100+3+99+40+100])
    # Private call frames and tail transfer both preserve simultaneous rebinding.
    names=','.join(f'p{i}:i64' for i in range(40))
    rotate=','.join(f'p{(i+1)%40}' for i in range(40))
    first=','.join(map(str,range(40)))
    fn=f'fn roll(n:i64,{names})->i64{{if n==0{{return p0*100+p39;}}return roll(n-1,{rotate});}}'
    call=f'fn main(n:i64)->i64{{return roll(n,{first});}}'
    exe=build(fn+call)
    output(exe,43,expected=[302])
    output(exe,1043,expected=[302])
    trap(exe,'R004',1000000)
    output(build('@tailrec '+fn+call),100003,expected=[302])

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
    wide_frames()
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
    run(cc,'dev','build-many','-o',joined,*names)
    output(joined,expected=[960])
    last=b'\xef\xbb\xbf// \xe2\x98\x83\nfn u512()->i64{return false;}'
    (work/names[-1]).write_bytes(last)
    err=json.loads(run(cc,'dev','check-many',*names,code=1).stdout)
    assert (err['code'],err['fileIndex'])==('S305',len(names)),err
    assert last[err['span']['start']:err['span']['end']]==b'false',err
    # A very long DAG needs guards regardless of cycle detection.
    output(build(chain(270)),expected=[73])
    output(build(chain(1024)),expected=[73])
    x=(root/'examples/eight.gy').read_text('utf8')
    exe=build(x)
    output(exe,expected=[204])
    # Keep a real eight-argument call in addition to the pure example.
    # An ordered assertion prevents substitution into the caller.
    abi=build(x.replace('return a +','assert(a==1); return a +'))
    output(abi,expected=[204])
    raw=abi.read_bytes()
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
    output(build(x.replace(',h:i64)',',h:i64,i:i64)').replace(',7,8);',',7,8,9);')),expected=[204])
    build('fn main(a:i64,b:i64,c:i64,d:i64,e:i64)->i64{return e;}','S308')
    build('fn bad(a:[i64;2],b:[i64;2],c:[i64;2],d:[i64;2],e:[i64;2])->[i64;2]{kernel u16x8{return e;}}fn main()->i64{return 0;}','S320')
    output(build(x.replace('7,8);','7,weighted(1,2,3,4,5,6,7,8));')),expected=[204-64+8*204])
    values=build('''fn f(n:i64,a:i64,b:i64,c:i64,d:bool,s:str,x:[i64;2],last:i64)->i64{
 if n>0 {return f(n-1,a,b,c,d,s,x,last+1);}
 if !d {return 0;}
 return a+b+c+codepoint_count(s)+x[0]+x[1]+last;}
 fn main(n:i64)->i64 {return f(n,1,2,3,true,"결🌱",[4,5],6);}''')
    output(values,50,expected=[73])
    output(values,1024,expected=[1047])
    trap(values,'R004',1000000)
    # A sibling call must reuse its own workspace without invalidating
    # its parent's array or either independent arena checkpoint.
    deep=build("""fn walk(n:i64, v:[i64;2])->i64 {
        let a=bytes(7);a[6]=n & 255;
        let local=[v[0],v[1]+1]; vec t:i64;vec_push(t,v[1]);
        if n==0 {return local[1];}
        let child=walk(n-1,local);
        assert(t[0]+1==local[1] && a[6]==(n & 255));
        return child+local[1]+a[6];
    }fn main(n:i64)->unit{for i in 0..3{print(walk(n,[17,i]));}}""")
    for n in (0,1,512,1024):
        output(deep,n,expected=[sum(range(i+1,i+n+2))+sum(j&255 for j in range(1,n+1)) for i in range(3)])
    if not win:
        # The runtime must honor a process with less stack than usual.
        import resource,subprocess
        def smaller():
            resource.setrlimit(resource.RLIMIT_STACK,(512<<10,512<<10))
        p=subprocess.run([deep,'1024'],cwd=work,capture_output=True,preexec_fn=smaller,timeout=20)
        assert p.returncode==2 and p.stderr.startswith(b'R004 '),(p.returncode,p.stderr)
        count+=1
    cyc=build(flat(1024).replace('return 1023;','return f1023();'))
    trap(cyc,'R004')
    # The call-site link and jump lists occupy distinct token slots.
    nested=x.split('fn main')[0]+'''fn main()->i64{
 var s:i64=0;
 for i in 0..10 {if i==1 {continue;} if i==5 {break;} s=s+weighted(1,2,3,4,5,6,7,8);}
 return s;}'''
    output(build(nested),expected=[816])
    print(json.dumps(dict(passed=count,host=host,unwind=tree,arguments=4513,liveLocals=4513,frameWordsAtLeast=24*2049,deepDag=1024,image8193=fingerprint,sourceFiles=len(names))))
