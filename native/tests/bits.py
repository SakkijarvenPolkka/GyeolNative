"""Integer width, precedence, shift counts, independent x64 encodings and type feedback."""
from tempfile import TemporaryDirectory
from pathlib import Path
import json,random,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import invoke,host,cc,suffix,root,win
mask=(1<<64)-1
def signed(x): return ((x+(1<<63))&mask)-(1<<63)
def result(x,y):
    n=y&63
    return [x&y,x|y,x^y,signed(x<<n),x>>n,(x&mask)>>n if n else x,~x]
r=random.Random(516801)
with TemporaryDirectory(dir=root/'build',prefix='bits-') as folder:
    work=Path(folder)
    path=work/'bits.gy'
    def put(text): path.write_bytes(text.encode())
    put('fn main(x:i64,y:i64)->unit{print(x&y);print(x|y);print(x^y);print(x<<y);print(x>>y);print(x>>>y);print(~x);}')
    exe=work/('bits'+suffix)
    invoke([cc,'dev','build',path,'-o',exe],work)
    info=json.loads(invoke([cc,'inspect',path,'--symbols'],work).stdout)['functions'][0]['machine']['body']
    raw=exe.read_bytes()[info['start']:info['end']]
    encodings=['4c21d0','4c09d0','4c31d0','4c89d148d3e0','4c89d148d3f8','4c89d148d3e8','48f7d0']
    for op in encodings: assert bytes.fromhex(op) in raw,op
    other=work/('other.elf' if win else 'other.exe')
    invoke([cc,'dev','build',path,'-o',other,'--target','linux-x64' if win else 'windows-x64'],work)
    assert all(bytes.fromhex(op) in other.read_bytes() for op in encodings)
    values=[-(1<<63),-199,-1,0,1,(1<<63)-1]
    pairs=[(a,b) for a in values for b in (-65,-1,0,1,7,31,32,63,64,65,(1<<63)-1,-(1<<63))]
    pairs+=[(signed(r.getrandbits(64)),signed(r.getrandbits(64))) for _ in range(36)]
    count=0
    for x,y in pairs:
        out=invoke([exe,str(x),str(y)],work).stdout
        assert list(map(int,out.splitlines()))==result(x,y),(x,y,out,result(x,y))
        count+=1
    # A low-dword mask can share its source register or use a distinct
    # destination. Check both operand orders and the adjacent mask values.
    put("""fn main(n:i64,x:i64)->unit {
    var a=x; var b=x; var c=x; var d=x;
    for i in 0..n {
        a=a&4294967295;
        b=4294967295&(b+i);
        c=c&4294967294;
        d=d&4294967296;
    }
    print(a); print(b); print(c); print(d);
}""")
    dst=work/('mask'+suffix)
    invoke([cc,'dev','build',path,'-o',dst],work)
    machine=json.loads(invoke([cc,'inspect',path,'--symbols'],work).stdout)['functions'][0]['machine']
    assert machine['ir']['scheduledLoops']==1,machine
    span=machine['body']
    code=dst.read_bytes()[span['start']:span['end']]
    low=(1<<32)-1
    assert low.to_bytes(8,'little') not in code,code.hex()
    for n in (0,1,7):
        for x in values+[low,low+1,low+2]:
            got=invoke([dst,str(n),str(x)],work).stdout
            want=[x&low,(x+n*(n-1)//2)&low,x&(low-1),x&(low+1)] if n else [x]*4
            assert list(map(int,got.splitlines()))==want,(n,x,got,want)
            count+=1
    # A scheduled recurrence emits the same register transfer for
    # either order, independent of the host compiling the function.
    bodies = []
    for j, expr in enumerate(['(r+i)&0xffffffff','0xffffffff&(r+i)']):
        put('fn main(n:i64,x:i64)->i64{var r=x;for i in 0..n {r='+expr+';}return r;}')
        body = json.loads(invoke([cc,'inspect',path,'--symbols'],work).stdout)['functions'][0]['machine']
        assert body['ir']['scheduledLoops']==1
        region = body['body']
        candidate = work/(f'order{j}'+suffix)
        invoke([cc,'dev','build',path,'-o',candidate],work)
        data = candidate.read_bytes()[region['start']:region['end']]
        assert low.to_bytes(8,'little') not in data
        bodies.append(data)
        cross = work/f'cross{j}.bin'
        invoke([cc,'dev','build',path,'-o',cross,'--target','linux-x64' if win else 'windows-x64'],work)
        assert data in cross.read_bytes()
        for n in (0,1,2,31):
            for x in [-(1<<63),-1,low-1,(1<<63)-1]:
                y = x
                for i in range(n):
                    y = (y+i)&low
                assert int(invoke([candidate,str(n),str(x)],work).stdout)==y
                count+=1
    assert bodies[0]==bodies[1], [body.hex() for body in bodies]
    expressions=[
        ('1 | 2 ^ 3 & 1 << 1 + 1',3),
        ('-9 >> 1',-5), ('-1 >>> 1',(1<<63)-1), ('~0',-1), ('1 << -1',-(1<<63)),
        ('4 << 2 >> 3',2),('3 << 1 + 4 * 2',1536),('~2 * 2',-6),('~-1',0),
        ('(-9223372036854775808 >>> 63) | (1<<4)',17)]
    programs=[('fn main()->i64{return '+e+';}',w) for e,w in expressions]
    programs+=[
        ('fn main()->i64{var x=3;x=x+5 & 6;return x;}',0),
        ('fn main()->i64{var x=3;x=x+(5 & 6);return x;}',7),
        ('fn main()->i64{var x=3;x=x+5 << 1;return x;}',16),
        ('fn main()->i64{var x=3;x=x+5 >> 1;return x;}',4),
        ('fn main()->i64{let x=42;'+chr(10)+'return ~x;}',-43),
        ('fn main()->i64{if 3&1==1 && true || false {return 42;} return 0;}',42),
        ('fn a(n:i64)->i64 { return n<<2; }'+chr(10)+'fn main()->i64 { return a(2)^a(10); }',32)]
    for i,(src,want) in enumerate(programs):
        put(src)
        dst=work/(str(i)+suffix)
        invoke([cc,'dev','build',path,'-o',dst],work)
        assert int(invoke([dst],work).stdout)==want,(src,want)
        count+=1
    put('fn left()->i64{print(1);return 42;} fn right()->i64{print(2);return 1;} fn main()->i64 { return left() >> right(); }')
    dst=work/('eval'+suffix)
    invoke([cc,'dev','build',path,'-o',dst],work)
    assert invoke([dst],work).stdout.splitlines()==[b'1',b'2',b'21']
    count+=1
    for expr,bad in [('true & 1','true'),('false << 2','false'),('~true','true'),
                     ('1 | false','false'),('1 ^ "x"','"x"'),('2 >> true','true'),('1 >>> false','false')]:
        src='fn main()->i64{return '+expr+';}'
        put(src)
        d=json.loads(invoke([cc,'dev','check',path,'--json'],work,1).stdout)
        assert d['code']=='S305' and d['expected']=='i64',d
        assert src[d['span']['start']:d['span']['end']]==bad,d
        count+=1
    for expr in ('alpa+1','alpa & 7','alpa<<2','alpa>>>2','~alpa','(1+alpa)<<3','alpa*4==0'):
        src='fn main()->i64{let alpha=10;let alp=false;return '+expr+';}'
        put(src)
        d=json.loads(invoke([cc,'dev','check',path,'--json','--fix-suggestions'],work,1).stdout)['diagnostics'][0]
        assert d['code']=='S303' and d['expected']=='i64' and d['ambiguous'] and not d['auto_fix'],d
        assert [(c['name'],c['compatible']) for c in d['suggestions']]==[('alpha',True),('alp',False)],d
        count+=1
print(json.dumps(dict(passed=count,host=host,pairs=len(pairs),encodings=encodings)))
