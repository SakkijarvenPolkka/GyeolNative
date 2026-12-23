"""Use the public Gyeol frontend as a consumer, then execute real GIR and GIB."""
from pathlib import Path
from tempfile import TemporaryDirectory
from random import Random
import json,re,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke

checks=serial=executions=0
def check(ok,why):
    global checks
    assert ok,why
    checks+=1

def lower(text):
    global serial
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
        check(re.fullmatch(rb'[A-Za-z_]\w*|[0-9]+|[-+*/<>]',token),(a,b,token))
    again=invoke(cmd,work,2)
    check(again.stdout.strip()==b'destination exists' and dest.read_bytes()==raw,'exclusive output')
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
    check(not path.exists() and p.stderr.startswith(b'R008 '),(text,p.stderr))
    match=re.match(rb'\[(\d+),(\d+)\) ',p.stdout)
    check(match and src.read_bytes()[int(match[1]):int(match[2])]==word.encode(),(text,p.stdout,word))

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
    demo="""// The original UTF-8 offsets include this comment. 결 🌱
fn main(x) {
    let y = twice(x + 1);
    if y < 0 { return 0 - y; }
    return y;
}
fn twice(x) { return x * 2; }
"""
    exe=lower(demo)
    for x in (-22,-1,0,20):
        result(exe,x,abs(2*(x+1)))
    exe=lower('fn id(a) {return a;} fn main(x){return id(x+2*5-6/3-1);}')
    result(exe,35,42)
    exe=lower('fn main(x){return '+'('*1200+'x'+')'*1200+';}')
    result(exe,42,42)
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
    # One real translation crosses the former byte arena and source map
    # boundaries. Include the comment in the producer's physical offsets.
    pad=40*1024*1024
    chain=''.join(f'fn f{i}(x){{let y=x+{i};return f{i+1}(y);}}\n' for i in range(1,511))
    text='//'+('x'*(pad-3))+'\nfn main(x){return f1(x);}\n'+chain+'fn f511(x){return 42/x;}'
    exe=lower(text)
    result(exe,1-sum(range(1,511)),42)
    off=text.rindex('/')
    error=invoke([exe,str(-sum(range(1,511)))],work,2)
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
    rng=Random(270027)
    for i in range(18):
        expr,oracle=tree(rng,2+i%5)
        exe=lower('fn main(x){let y='+expr+';if y<0{return 0-y;}return y;}fn twice(x){return x+x;}')
        for x in [-2**63,2**63-1,0,1,-1]+[rng.randrange(-1000,1000) for _ in range(5)]:
            result(exe,x,bounded(abs(oracle(x))))
print(json.dumps(dict(passed=checks,host=host,programs=serial,executions=executions,seed=270027)))
