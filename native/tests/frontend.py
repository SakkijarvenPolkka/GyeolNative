"""Use the public Gyeol frontend as a consumer, then execute real GIR and GIB."""
from pathlib import Path
from tempfile import TemporaryDirectory
from random import Random
import json,re,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke,dev_command

checks=serial=executions=0
sizes=[]
def check(ok,why):
    global checks
    assert ok,why
    checks+=1

def translate(text,linked=False):
    global serial,sizes
    serial+=1
    src.write_bytes(text.encode())
    dest=work/'build'/f'p{serial}.gir'
    cmd=[compiler,'src/app.lang','build/'+dest.name]
    invoke(cmd,work)
    raw=dest.read_bytes()
    if linked:
        key,size,tail=raw.split(b'\n',2)
        check(key==b'gir1' and size.startswith(b'link ') and tail[int(size[5:]):].startswith(b'//%gy1 '),raw[:180])
    else:
        check(raw.startswith(b'gir1\n') and raw.endswith(b'end\n'),raw[:180])
    source=src.read_bytes()
    for a,b in re.findall(rb'^at 1 (\d+) (\d+)$',raw,re.M):
        token=source[int(a):int(b)]
        if not re.fullmatch(rb'[A-Za-z_]\w*|[0-9]+|[<>!=]=|&&|\|\||>>>|<<|>>|[-+*/%<>!}~&|^]',token): raise AssertionError((a,b,token))
    check(bool(source),len(source))
    again=invoke(cmd,work,2)
    check(not again.stdout and again.stderr.splitlines()==[b'destination exists'] and dest.read_bytes()==raw,'exclusive output')
    return dest

def lower(text,large=False):
    global sizes
    dest=translate(text)
    raw=dest.read_bytes()
    exe=work/f'app{serial}{suffix}'
    invoke([cc,'dev','build',dest,'-o',exe],work)
    packed=dest.with_suffix('.gib')
    dumped=work/f'dump{serial}.gir'
    invoke([cc,'ir-pack',dest,'-o',packed],work)
    invoke([cc,'ir-dump',packed,'-o',dumped],work)
    check(dumped.read_bytes()==raw,'canonical GIR')
    other=work/f'packed{serial}{suffix}'
    invoke([cc,'dev','build',packed,'-o',other],work)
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


def control_flow():
    # At joins, simultaneous changes are block arguments, not a sequence
    # of assignments that could overwrite values on the other arm.
    program="""fn main(n){
        var a=2; var b=7; var i=0; var total=0;
        while i<n && i<=33 {
            if i%3==0 {
                let old=a; a=b; b=old;
                if i==21 {return total-a;}
            } else if i%3==1 {
                let row=bytes(2);
                row[0]=b; row[1]=a;
                if row[0]>=row[1] {a=a+1;} else {b=b+2;}
            } else {
                let row=bytes(1);
                row[0]=a+b;
                total=total+row[0];
            }
            total=total+a-b;
            i=i+1;
        }
        if n<0 {a=-a;}
        if n==0 {return b;} else if n==1 {return a;} else {return total+a+b;}
    }"""
    exe=lower(program)
    def expected(n):
        a,b,total=2,7,0
        for i in range(min(n,34)):
            if i%3==0:
                a,b=b,a
                if i==21: return total-a
            elif i%3==1:
                if b>=a: a+=1
                else: b+=2
            else: total+=a+b
            total+=a-b
        if n<0: a=-a
        return b if n==0 else a if n==1 else total+a+b
    for x in [-2**63,-1,*range(36),2**63-1]: result(exe,x,expected(x))
    exe=lower('fn min(a,b){if a<b{return a;}return b;}fn main(x){return min(x,10);}')
    for x in (-8,10,11,42):result(exe,x,min(x,10))
    exe=lower('fn main(x){var best=10;if x>best {best=x;} return best;}')
    for x in (-8,10,11,42):result(exe,x,max(x,10))
    # A while whose body cannot fall through has no loop latch.
    exe=lower('fn main(x){while x>0 {if x==1{return 3;}else{return 9;}}return 4;}')
    for x,want in [(0,4),(1,3),(2,9)]:result(exe,x,want)
    exe=lower('fn main(x){var y=2;if x<0{y=3;}else{return 1;}return y;}')
    for x in (-1,0):result(exe,x,3 if x<0 else 1)
    # Branches in operands of calls and in indices, including untaken
    # divisions and dynamic out-of-bounds reads.
    code="""fn sum(a,b){return a*10+b;}
fn main(x){
    let a=bytes(2);
    a[0]=5;a[1]=9;
    return sum(x==0 || 9/x>1, a[x!=0 && (x<0 || x==1 && a[x]>0)]);
}"""
    exe=lower(code)
    for x in (-6,-1,0,1,2,4,9,99):result(exe,x,10*int(0<=x<=4)+(9 if x<0 or x==1 else 5))
    code='fn main(x){return x==0 || (x!=1 && 42/(x-2)>0);}'
    exe=lower(code)
    for x in (-1,0,1,3,99):result(exe,x,int(x==0 or 3<=x<=44))
    at=code.index('/')
    err=invoke([exe,'2'],work,2)
    check(err.stderr.startswith(f'R001 1001:{at}:{at+1} '.encode()),err)
    exe=lower('fn main(x){return !(x==0) + 10*(2 || 0 && 1/0) + 100*(x && -7);}')
    for x in (-2**63,-1,0,1,2**63-1):result(exe,x,111 if x else 10)
    # An else-if chain and very deep lexical nesting use explicit stacks.
    chain=''.join(f'if x=={i} {{s={i+1};}}else ' for i in range(550))
    exe=lower('fn main(x){var s=0;'+chain+'{s=-1;}return s;}')
    for x in (-1,0,1,255,511,549,550):result(exe,x,x+1 if 0<=x<550 else -1)
    exe=lower('fn main(x){var y=2;'+'if x{'*600+'y=7;'+'}'*600+'return y;}')
    for x in (0,1):result(exe,x,7 if x else 2)

def ranges_and_bits():
    # Mutating the upper-bound variable cannot change a counted loop.
    # Reusing the name after a loop cannot refer to the old induction value.
    exe=lower("""fn main(n) {var limit=n;var s=0;
        for i in -1..limit {
            limit=0;
            for j in i..n {s=s+(i^j);}
        }
        for i in 9..4 {return 0/0;}
        let i=5;
        return s+i;
    }""")
    for n in (-2,-1,0,1,8,27):
        result(exe,n,5+sum(i^j for i in range(-1,n) for j in range(i,n)))
    exe=lower('fn main(n){for k in (n>1 && n<9)..(n>4 || 0/0){return k;}return -1;}')
    result(exe,6,-1)
    result(exe,10,0)
    exe=lower('fn main(x){for i in 9223372036854775806..9223372036854775807{return i-x;}return 0;}')
    result(exe,9223372036854775764,42)
    exe=lower('fn main(x){return x | 1;}')
    result(exe,42,43)
    expr='~x & 255 | x << 1 + 2 ^ (x >>> -1) + (x >> 66)'
    exe=lower('fn main(x){return '+expr+';}')
    for x in (-2**63,-7,-1,0,1,41,2**63-1):
        result(exe,x,bounded(~x&255 | x<<3 ^ ((x<0)+(x>>2))))
    text='fn mix(a:0..31,b:0..31) @spec (a|b)^(a&b) {return a^b;}fn main(x){return mix(x,15);}'
    src=translate(text,True)
    exe=work/('bits'+suffix)
    invoke([cc,'dev','build',src,'-o',exe],work)
    for x in (0,7,15,28,31):result(exe,x,x^15)
    wrong=translate(text.replace('return a^b','return a|b'),True)
    info=json.loads(invoke([cc,'dev','check',wrong,'--json'],work,1).stdout)
    check(info['code']=='S324' and info['contractFailure']['inputs']==[1,1],info)
    reject('fn main(n){for i in 0..n {i=1;}return n;}','i')
    reject('fn main(n){for i in 0..n {}return i;}','i')
    reject('fn main(n){for n in 0..4 {}return n;}','n')
    reject('fn main(n){for i in 0 {return i;}return n;}','{')
    reject('fn main(n){return n>>>;}',';')
    reject('fn main(n){return n~4;}','~')

def linked_contract():
    source=(root/'examples/contrast.txt').read_text('ascii')
    entry=translate(source,True)
    proof=work/'distance.json'
    invoke([cc,'dev','proof',entry,'-o',proof],work)
    symbol,=json.loads(proof.read_bytes())['exports']
    body=bytes.fromhex(symbol['hex'])
    check(symbol['spec']['cases']==65536 and 'maxBytes' not in symbol['proof'],symbol)
    for target in ('linux-x64','windows-x64'):
        out=work/('distance-'+target+suffix)
        invoke([cc,'dev','build',entry,'-o',out,'--target',target],work)
        check(out.read_bytes().count(body)==1,target)
        if host==target:
            for x in [-1,0,1,255,256,257,10752,65280,65535,2**63-1,0x300B427BA0135]:
                data=x.to_bytes(max(1,(x.bit_length()+7)//8),'big',signed=x<0)
                expected=-1 if x<0 else max((abs(a-b) for a,b in zip(data,data[1:])),default=0)
                result(out,x,expected)
    for mode in ('object','header'):
        out=work/('distance.'+mode)
        invoke(dev_command(cc,mode,entry,'-o',out),work)
        check((body if mode=='object' else b'distance') in out.read_bytes(),mode)
    # Transport the entire entry through LF/CRLF conversion, including
    # the multi-line source map payload. The names are in the binary
    # stream and must resolve anew, even if declarations are reordered.
    raw=entry.read_bytes()
    packed=work/'linked.gib'
    invoke([cc,'ir-pack',entry,'-o',packed],work)
    bundle=packed.read_bytes()
    records=int.from_bytes(bundle[8:12],'little')
    source_size=int.from_bytes(bundle[12:16],'little')
    check(bundle[:8]==b'GIB1LINK' and len(bundle)==16+records+source_size,bundle[:16])
    check(bundle[16+records:].startswith(b'//%gy1 '),records)
    key=(-8).to_bytes(8,'little',signed=True)+b'distance'
    check(key in bundle[16:16+records],key)
    for i,converted in enumerate([raw.replace(b'\n',b'\r\n'),
                                   raw.replace(b'end\n',b'end\r\n'),
                                   b''.join(line.replace(b'\n',b'\r\n') if k%2 else line
                                            for k,line in enumerate(raw.splitlines(True)))]):
        alt=work/f'alt{i}.gir'
        alt.write_bytes(converted)
        bits=alt.with_suffix('.gib')
        invoke([cc,'ir-pack',alt,'-o',bits],work)
        check(bits.read_bytes()==bundle,i)
    dumped=work/'linked-dump.gir'
    invoke([cc,'ir-dump',packed,'-o',dumped],work)
    check(dumped.read_bytes()==raw,'canonical linked GIR')
    for target in ('windows-x64','linux-x64'):
        out=work/('binary-'+target+suffix)
        invoke([cc,'dev','build',packed,'-o',out,'--target',target],work)
        check(out.read_bytes()==(work/('distance-'+target+suffix)).read_bytes(),target)
    for mode in ('object','header','proof'):
        out=work/('linked.'+mode)
        invoke(dev_command(cc,mode,packed,'-o',out),work)
        check(out.read_bytes()==(proof if mode=='proof' else work/('distance.'+mode)).read_bytes(),mode)
    invalid=work/'invalid.gib'
    # Truncated and overflowed lengths, an unbound name, invalid text,
    # an incorrect implementation and an invalid source boundary.
    changes=[(bundle[:-1],'S343'),(bundle+b'\n','S343'),
             (bundle[:8]+b'\xff'*4+bundle[12:],'S343'),
             (bundle.replace(key,(-(1<<63)).to_bytes(8,'little',signed=True)+b'distance',1),'S343'),
             (bundle.replace(key,key[:-1]+b'x',1),'S349'),
             (bundle.replace(b'arg0 - arg1',b'arg0 + arg1',1),'S324'),
             (bundle.replace(b'//% 0 8',b'//% 0 0',1),'S342'),
             (bundle[:-1]+b'\xff','S105')]
    for bad,code in changes:
        check(bad!=bundle,code)
        invalid.write_bytes(bad)
        for mode in ('build','ir-dump','proof'):
            out=work/('bad-binary-'+mode+suffix)
            info=json.loads(invoke(dev_command(cc,mode,invalid,'-o',out),work,1).stdout)
            check(info['code']==code and not out.exists(),(mode,info))
    for before,after,why in [('a - b','a + b','spec_mismatch'),('a: 0..255','a: -9223372036854775808..255','spec_domain')]:
        text='// 검증 🌱\n'+source.replace(before,after)
        dest=translate(text,True)
        dest.write_bytes(dest.read_bytes().replace(b'\n',b'\r\n'))
        for mode in ('check','build','object','header','proof','ir-pack'):
            out=work/('bad-'+mode+suffix)
            cmd=dev_command(cc,mode,dest)+(['--json'] if mode=='check' else ['-o',out])
            info=json.loads(invoke(cmd,work,1).stdout)
            check(info['code']=='S324' and not out.exists(),info)
            err=info['contractFailure']
            check(err['reason']==why,err)
            origin=info['origin']
            check(text.encode()[origin['start']:origin['end']]==(b'max' if why=='spec_mismatch' else b'@'),info)
            if why=='spec_mismatch':
                check((err['inputs'],err['expected'],err['actual'])==([1,1],0,2),err)
    # The count is in bytes after the link line. CRLF on that line
    # cannot change the start of either payload. A malformed boundary
    # must fail before any writer can publish even a partial module.
    _,size,tail=entry.read_bytes().split(b'\n',2)
    count=int(size[5:])
    other=work/'boundary.gir'
    for n in (0,-1,count-1,count+1,len(tail),10**19,2**63-1,count):
        other.write_bytes(b'gir1\r\nlink '+str(n).encode()+b'\r\n'+tail)
        out=work/('boundary'+suffix)
        code=int(n!=count)
        reply=json.loads(invoke([cc,'dev','build',other,'-o',out],work,code).stdout)
        if code:
            check(reply['code']=='S343' and not out.exists(),reply)
        else:
            result(out,10752,42)
    # An embedded declaration can coexist with a separately checked
    # module. Check both inputs, including the source map of the latter.
    src1='fn f(a:0..1) @spec a {return a;}fn main(x){return f(x)+outer(x);}use outer(x);'
    link=translate(src1,True)
    external=work/'external.gy'
    for sign in ('-','+'):
        text='@spec { range0: 0 1 result: add(x0,1) } fn outer(x:i64)->i64{return x'+sign+'1;}'
        external.write_bytes(f'//%gy1 1\n//% 0 {len(text)} 19 100 123\n{text}'.encode())
        out=work/('external'+suffix)
        info=json.loads(invoke([cc,'dev','build-many','-o',out,link,external],work,int(sign=='-')).stdout)
        if sign=='-':
            check(info['code']=='S324' and not out.exists() and
                  info['origin']==dict(file=19,start=100,end=123),info)
        else:
            result(out,1,3)
    # A deep left spine does not require recursive string construction.
    # Accept the entire reference, then detect a wrong value at its deepest leaf.
    text='fn f(a:0..1) @spec a'+'+0'*50000+' {return a;}fn main(x){return f(x);}'
    huge=translate(text,True)
    info=json.loads(invoke([cc,'dev','check',huge,'--json'],work).stdout)
    check(info['ok'],info)
    wrong=translate(text.replace('@spec a+0','@spec a+1'),True)
    info=json.loads(invoke([cc,'dev','check',wrong,'--json'],work,1).stdout)
    check(info['code']=='S324' and 'origin' in info and
          info['contractFailure']['reason']=='spec_mismatch',info)
    text='fn f(a:-4..4) @spec -(a*2+1) {return -a-a-1;}fn main(x){return f(x);}'
    neg=translate(text,True)
    out=work/('neg'+suffix)
    invoke([cc,'dev','build',neg,'-o',out],work)
    for a in range(-4,5):result(out,a,-a*2-1)
    # Preserve ranges for every call including forward and nested calls.
    text="""fn main(x){if x==99{return 42;}return twice(shift(x));}
fn twice(z:-5..5) @spec z*2 {return z+z;}
fn shift(x:-10..10) @spec x-1 {return x+(-1);}"""
    dest=translate(text,True)
    exe=work/('linked'+suffix)
    invoke([cc,'dev','build',dest,'-o',exe],work)
    for x in (-4,1,6,99):result(exe,x,42 if x==99 else (x-1)*2)
    for x,op in [(-5,'twice'),(7,'twice'),(-11,'shift'),(11,'shift')]:
        start=text.index(op)
        err=invoke([exe,str(x)],work,2)
        check(err.stderr.startswith(f'R008 1001:{start}:{start+len(op)} '.encode()),err)
    # All writers must verify the entry, even if the definitions are sound.
    broken=work/'unreachable.gir'
    broken.write_bytes(dest.read_bytes().replace(b'ret i64',b'bad i64',1))
    for mode in ('build','proof','object','header','ir-pack'):
        out=work/('invalid-'+mode+suffix)
        info=json.loads(invoke(dev_command(cc,mode,broken,'-o',out),work,1).stdout)
        check(info['code']=='S343' and not out.exists(),info)

with TemporaryDirectory(prefix='frontend-',dir=root/'build') as tmp:
    work=Path(tmp)
    (work/'src').mkdir()
    (work/'build').mkdir()
    src=work/'src'/'app.lang'
    compiler=work/('translate'+suffix)
    invoke([cc,'dev','build',root/'examples/frontend.gy','-o',compiler],work)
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
    ranges_and_bits()
    linked_contract()
    control_flow()
    # Symbolic calls must be resolved by the Gyeol contract checker.
    # Validate both machine images and every signed adjustment.
    level=(root/'examples/brightness.txt').read_text('ascii')
    entry=translate(level)
    gy=root/'examples/brightness.gy'
    proof=work/'adjust.json'
    invoke([cc,'dev','proof',gy,'-o',proof],work)
    symbol=json.loads(proof.read_bytes())['exports'][0]
    body=bytes.fromhex(symbol['hex'])
    check(symbol['spec']['cases']==65536 and symbol['proof']['instructions']<=10,symbol)
    for target in ('linux-x64','windows-x64'):
        out=work/('ramp-'+target+suffix)
        invoke([cc,'dev','build-many','-o',out,entry,gy,'--target',target],work)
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
        reject_link=json.loads(invoke([cc,'dev','build-many','-o',out,entry,broken],work,1).stdout)
        check(reject_link.get('code')=='S324' and not out.exists()
              and reject_link['contractFailure']['reason']==reason,reject_link)
    # Syntax permits signed indexes. The independent GIR checker rejects
    # known negatives, retaining the original byte span for the bad load.
    bad='fn main(){let b=bytes(8);return b[-1];}'
    offset=bad.rindex('b')
    dest=translate(bad)
    out=work/('negative'+suffix)
    error=json.loads(invoke([cc,'dev','build',dest,'-o',out],work,1).stdout)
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
    # The front end requests checked narrowing. The low-level to_u8
    # instruction retains its explicitly truncating semantics.
    for value in ['n','300','-1','n*256+1']:
        text='fn main(n){let a=bytes(1);if n!=42 {a[0]='+value+';}return a[0];}'
        exe=lower(text)
        result(exe,42,0)
        off=text.index('a[0]')
        for n in (-2**63,-1,0,1,255,256,300,2**63-1):
            v=bounded(n*256+1) if value.startswith('n*') else (n if value=='n' else int(value))
            if 0<=v<=255:
                result(exe,n,v)
            else:
                err=invoke([exe,str(n)],work,2)
                check(not err.stdout and err.stderr.startswith(f'R007 1001:{off}:{off+1} '.encode()),err)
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
        ('fn main(x){while x {return x; x=2;}return 0;}','x'),
        ('fn main(x){let buf=bytes(x);return buf;}','buf'),
        ('fn main(x){return x[0];}','x'),
        ('fn main(x){let a=bytes(x);return a[];} ',']'),
        ('fn main(){let b=bytes(1);return b[0);}',')'),
        ('fn main(){return (2+3][4];}',']'),
        ('fn main(x){if x {let y=1;}return y;}','y'),
        ('fn main(x){if x {let y=1;}else{return y;}return 0;}','y'),
        ('fn main(x){if x {return 1;}}','}'),
        ('fn main(x){if x {return 1;}else{return 2;}return 0;}','return'),
        ('fn main(x){if x {return 1;}else return 2;}','return'),
        ('fn main(x){return x&&;}',';'),
        ('fn main(x){return x | | 1;}','|'),
        ('fn f(x:0..1){return x;}fn main(){return f(0);}','{'),
        ('fn main(x:0..1) @spec x {return x;}','main'),
        ('fn f(x) @spec x {return x;}fn main(){return 0;}','f'),
        ('fn f(x:0..1) @spec y {return x;}fn main(){return 0;}','y'),
        ('fn f(x:0..1) @spec x {return x/2;}fn main(){return 0;}','/'),
        ('fn f(x:0..1) @spec x {return g(x);}fn main(){return 0;}','g'),
        ('fn min(x,y){return x;}fn f(x:0..1) @spec x {return x;}fn main(){return 0;}','min'),
        ('fn f(x:0..1) @spec x {return x;}use max(a,b);fn main(){return 0;}','max'),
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
