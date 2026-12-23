"""Use the public Gyeol frontend as a consumer, then execute real GIR and GIB."""
from pathlib import Path
from tempfile import TemporaryDirectory
from random import Random
import json,re,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke

checks=serial=executions=0
sizes=[]
def check(ok,why):
    global checks
    assert ok,why
    checks+=1

def translate(text):
    global serial,sizes
    serial+=1
    src.write_bytes(text.encode())
    dest=work/'build'/f'p{serial}.gir'
    cmd=[compiler,'src/app.lang','build/'+dest.name]
    invoke(cmd,work)
    raw=dest.read_bytes()
    check(raw.startswith(b'gir1\n') and raw.endswith(b'end\n'),raw[:180])
    source=src.read_bytes()
    for a,b in re.findall(rb'^at 1 (\d+) (\d+)$',raw,re.M):
        token=source[int(a):int(b)]
        if not re.fullmatch(rb'[A-Za-z_]\w*|[0-9]+|[-+*/%<>}]',token): raise AssertionError((a,b,token))
    check(bool(source),len(source))
    again=invoke(cmd,work,2)
    check(not again.stdout and again.stderr.splitlines()==[b'destination exists'] and dest.read_bytes()==raw,'exclusive output')
    return dest

def lower(text,large=False):
    global sizes
    dest=translate(text)
    raw=dest.read_bytes()
    exe=work/f'app{serial}{suffix}'
    invoke([cc,'build',dest,'-o',exe],work)
    packed=dest.with_suffix('.gib')
    dumped=work/f'dump{serial}.gir'
    invoke([cc,'ir-pack',dest,'-o',packed],work)
    invoke([cc,'ir-dump',packed,'-o',dumped],work)
    check(dumped.read_bytes()==raw,'canonical GIR')
    other=work/f'packed{serial}{suffix}'
    invoke([cc,'build',packed,'-o',other],work)
    check(other.read_bytes()==exe.read_bytes(),'GIR and GIB executable bytes')
    if large:
        sizes=[f.stat().st_size for f in (src,dest,packed,exe)]
        check(min(sizes)>4*1024*1024,sizes)
    return exe

def result(exe,x,expected):
    global executions
    output=invoke([exe,str(x)],work).stdout
    check(int(output)==expected,(x,output,expected))
    executions+=1

def reject(text,word):
    src.write_bytes(text.encode())
    path=work/'build'/'invalid.gir'
    p=invoke([compiler,'src/app.lang','build/invalid.gir'],work,2)
    check(not path.exists() and not p.stdout and len(p.stderr.splitlines())==1,(text,p.stderr))
    match=re.match(rb'\[(\d+),(\d+)\) ',p.stderr)
    check(match and src.read_bytes()[int(match[1]):int(match[2])]==word.encode(),(text,p.stderr,word))

def bounded(n):
    return (n+2**63)%2**64-2**63

def tree(rng,depth):
    if not depth:
        if rng.randrange(2): return 'x',lambda x:x
        c=rng.randrange(31)
        return str(c),lambda x:c
    a,f=tree(rng,depth-1)
    if rng.randrange(4)==0: return 'twice('+a+')',lambda x:bounded(2*f(x))
    b,g=tree(rng,rng.randrange(depth))
    op=rng.choice('+-*<>')
    def oracle(x):
        left,right=f(x),g(x)
        return bounded({'+':left+right,'-':left-right,'*':left*right,'<':int(left<right),'>':int(left>right)}[op])
    return '('+a+' '+op+' '+b+')',oracle

with TemporaryDirectory(prefix='frontend-',dir=root/'build') as tmp:
    work=Path(tmp)
    (work/'src').mkdir()
    (work/'build').mkdir()
    src=work/'src'/'app.lang'
    compiler=work/('translate'+suffix)
    invoke([cc,'build',root/'examples/frontend.gy','-o',compiler],work)
    usage=invoke([compiler],work,2)
    check(not usage.stdout and usage.stderr.splitlines()==[b'expected input and output paths'],usage)
    demo="""// The original UTF-8 offsets include this comment. 결 🌱
fn main(x) {
    let y = twice(x + 1);
    if y < 0 { return 0 - y; }
    return y;
}
fn twice(x) { return x * 2; }
"""
    # Symbolic calls must be resolved by the Gyeol contract checker.
    # Validate both machine images and every signed adjustment.
    level=(root/'examples/brightness.txt').read_text('ascii')
    entry=translate(level)
    gy=root/'examples/brightness.gy'
    proof=work/'adjust.json'
    invoke([cc,'proof',gy,'-o',proof],work)
    symbol=json.loads(proof.read_bytes())['exports'][0]
    body=bytes.fromhex(symbol['hex'])
    check(symbol['spec']['cases']==65536 and symbol['proof']['instructions']<=10,symbol)
    for target in ('linux-x64','windows-x64'):
        out=work/('ramp-'+target+suffix)
        invoke([cc,'build-many','-o',out,entry,gy,'--target',target],work)
        check(out.read_bytes().count(body)==1,target)
        if host==target:
            for delta in range(-128,128):
                result(out,delta,sum(max(0,min(255,i+delta)) for i in range(256)))
            off=level.rindex('adjust')
            for delta in (-129,128):
                error=invoke([out,str(delta)],work,2)
                check(error.stderr.startswith(f'R008 1001:{off}:{off+6} '.encode()),error.stderr)
    broken=work/'bad.gy'
    for a,b,reason in [('sum=value+delta','sum=value-delta','spec_mismatch'),
                       ('max_instructions: 10','max_instructions: 8','max_instructions')]:
        broken.write_bytes(gy.read_bytes().replace(a.encode(),b.encode()))
        out=work/(reason+suffix)
        reject_link=json.loads(invoke([cc,'build-many','-o',out,entry,broken],work,1).stdout)
        check(reject_link.get('code')=='S324' and not out.exists()
              and reject_link['contractFailure']['reason']==reason,reject_link)
    # Syntax permits signed indexes. The independent GIR checker rejects
    # known negatives, retaining the original byte span for the bad load.
    bad='fn main(){let b=bytes(8);return b[-1];}'
    offset=bad.rindex('b')
    dest=translate(bad)
    out=work/('negative'+suffix)
    error=json.loads(invoke([cc,'build',dest,'-o',out],work,1).stdout)
    check(error.get('code')=='S347' and error['origin']==dict(file=1,start=offset,end=offset+1)
          and not out.exists(),error)
    exe=lower(demo)
    for x in (-22,-1,0,20):
        result(exe,x,abs(2*(x+1)))
    exe=lower('fn id(a) {return a;} fn main(x){return id(x+2*5-6/3-1);}')
    result(exe,35,42)
    exe=lower('fn main(x){return '+'('*1200+'x'+')'*1200+';}')
    result(exe,42,42)
    exe=lower("fn pair(a,b){return a*10+b;}fn zero(){return 0;}fn main(x){return pair(-(-x),pair(zero(),2));}")
    result(exe,4,42)
    exe=lower("fn main(x){return -9223372036854775808-x;}")
    result(exe,-42,bounded(-2**63+42))
    args=[f'arg{i}' for i in range(260)]
    exe=lower('fn main(x){return diff('+','.join(f'x+{i}' for i in range(len(args)))+');}fn diff('+
              ','.join(args)+'){return arg259-arg217;}')
    result(exe,-16,42)
    exe=lower("fn main(a,b,c,d,e,f){return (a+b)*(c+d)-e*f;}")
    check(invoke([exe,'1','2','3','15','2','6'],work).stdout.strip()==b'42',exe)
    executions+=1
    nested="""fn main(n) {
        var i=0;var sum=0;var step=1;var extra=2;var zeros=0;var last=0;
        while i<n {
            let row=bytes(i+1);
            var j=0;
            while j<i+1 {
                if j>45 {return sum;}
                row[j]=i+j*extra;
                sum=sum+row[j];last=row[j];
                j=j+step;
            }
            i=i+step;zeros=zeros+row[0]-i+1;
        }
        return sum+zeros+last;
    }"""
    exe=lower(nested)
    def loop(n):
        total=last=0
        for i in range(n):
            for j in range(i+1):
                if j>45: return total
                last=(i+j*2)%256
                total+=last
        return total+last
    for n in (-2,0,1,2,33,45,46,47,100):result(exe,n,loop(n))
    exe=lower("fn main(n){let a=bytes(2);a[0]=-1;a[1]=300;return a[0]+a[1]+n;}")
    result(exe,1,300)
    for bad in ('a[n]=3;return 0;','return a[n];'):
        text='fn main(n){let a=bytes(2);'+bad+'}'
        exe=lower(text)
        off=text.index('a[n]')
        for n in (-1,2):
            error=invoke([exe,str(n)],work,2)
            check(error.stderr.startswith(f'R007 1001:{off}:{off+1} '.encode()),error.stderr)
    chain=''.join(f'fn f{i}(x){{return f{i+1}(x)+1;}}\n' for i in range(80))
    exe=lower(chain+'fn f80(x){return x;}fn main(x){return f0(x);}')
    result(exe,-38,42)
    exe=lower('fn main(x){'+''.join(f'if x<{i} {{return {i};}}' for i in range(90))+'return x;}')
    for x in (-99,0,30,31,32,63,64,88,89,99):
        result(exe,x,max(0,x+1) if x<89 else x)
    exe=lower('''fn even(n){ if n<1 {return 1;} return odd(n-1); }
fn main(n){return even(n);}
fn odd(n){ if n<1 {return 0;} return even(n-1); }''')
    for x in (0,1,2,513,4096):
        result(exe,x,1-x%2)
    src_text='// 오류 위치 🌱\r\nfn main(x) {return 100 / x;}'
    exe=lower(src_text)
    off=src_text.encode().rindex(b'/')
    error=invoke([exe,'0'],work,2)
    check(error.stderr.startswith(f'R001 1001:{off}:{off+1} '.encode()),error.stderr)
    # A complete translation without comment padding. All 30,000 locals
    # contribute to the final recurrence. The guards have real early exits.
    prefix='abcdefghijklmn'+'q'*48
    n=30000
    lines=[f'let {prefix}{i}='+('x' if not i else f'{prefix}{i-1}')+'*3+1;' for i in range(n)]
    guards=range(640)
    lines.extend(f'if x<{i} {{return {i};}}' for i in guards)
    program='fn main(x){\n'+'\n'.join(lines)+f'\nreturn {prefix}{n-1};\n'+'}\n'
    exe=lower(program)
    shape=dict(sourceBytes=len(program),girBytes=(work/'build'/f'p{serial}.gir').stat().st_size,
               lines=program.count('\n'),bindings=n,guards=len(guards))
    check(min(shape['sourceBytes'],shape['girBytes'])>4<<20,shape)
    for x in (-1,4,511,guards[-1]-1,guards[-1],guards[-1]+1,1000):
        expected=next((i for i in guards if x<i),None)
        if expected is None:
            expected=x
            for _ in range(n):expected=bounded(expected*3+1)
        result(exe,x,expected)
    del program,lines
    # Stress the token path itself. These bytes are identifiers, not comments.
    # Source text, name lookup, map key copies and comparison all see them.
    long_name='v'*(1048576+1)
    text='fn main(x){let '+long_name+'=x;\n'+''.join('let a'+str(i)+'='+long_name+'+1;\n' for i in range(32))
    text+='return a31;}\n'
    exe=lower(text)
    result(exe,41,42)
    check(len(text)>32<<20,len(text))
    del long_name,text
    # One real translation crosses the former byte arena and source map
    # boundaries. Include the comment in the producer's physical offsets.
    pad=40*1024*1024
    last=1025
    # Enough real operations to exceed the former conversion and image
    # buffers. The final division diagnoses an error in the original input.
    body='/d'*112
    chain=''.join(f'fn f{i}(x){{let y=x+{i};let d=x-x+1;return f{i+1}(y{body});}}\n' for i in range(1,last))
    text='//'+('x'*(pad-3))+'\nfn main(x){return f1(x);}\n'+chain+f'fn f{last}(x){{return 42/x;}}'
    exe=lower(text,True)
    result(exe,1-sum(range(1,last)),42)
    off=text.rindex('/')
    error=invoke([exe,str(-sum(range(1,last)))],work,2)
    check(error.stderr.startswith(f'R001 1001:{off}:{off+1} '.encode()),error.stderr)
    reject(demo.replace('twice(x +','missing(x +'),'missing')
    reject(demo.replace('let y','let x'),'x')
    reject(demo.replace('0 - y','0 - unknown'),'unknown')
    reject(demo.replace('return y;','return (y;'),';')
    reject(demo.replace('return y;','return y + ;'),';')
    reject(demo.replace('return y;','return 9223372036854775808;'),'9223372036854775808')
    reject(demo+'fn main(z){return z;}','main')
    reject(demo+'?','?')
    reject('fn main(x) {return x;','')
    reject('','')
    for source,bad in [
        ('fn main(x){return -9223372036854775809;}','9223372036854775809'),
        ('fn main(a,b,a){return b;}','a'),
        ('fn main(x){return main(x,x);}','main'),
        ('fn main(x){return main();}','main'),
        ('fn main(){return (1,2);}',','),
        ('fn main(x){x=1;return x;}','x'),
        ('fn main(x){let v=x;v=2;return v;}','v'),
        ('fn main(x){while x {let y=0;}return y;}','y'),
        ('fn main(x){while x {return x;}return 0;}','return'),
        ('fn main(x){let buf=bytes(x);return buf;}','buf'),
        ('fn main(x){return x[0];}','x'),
        ('fn main(x){let a=bytes(x);return a[];} ',']'),
        ('fn main(){let b=bytes(1);return b[0);}',')'),
        ('fn main(){return (2+3][4];}',']'),
        ('use main(x);','main'),
        ('use f(a);fn main(x){return f(x,);}',')')]:
        reject(source,bad)
    rng=Random(270027)
    for i in range(18):
        expr,oracle=tree(rng,2+i%5)
        exe=lower('fn main(x){let y='+expr+';if y<0{return 0-y;}return y;}fn twice(x){return x+x;}')
        for x in [-2**63,2**63-1,0,1,-1]+[rng.randrange(-1000,1000) for _ in range(5)]:
            result(exe,x,bounded(abs(oracle(x))))
print(json.dumps(dict(passed=checks,host=host,programs=serial,executions=executions,seed=270027,workload=shape,scaleBytes=dict(zip(("source","gir","gib","exe"),sizes)))))
