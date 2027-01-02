"""Canonical core syntax, checked value operations and sequencing."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke,dev_success
n=0
def make(body,err=None,lib=None):
    global n
    path=work/'program.gy'; path.write_bytes(body.encode())
    exe=work/(str(n)+suffix)
    cmd=[cc,'dev','build',path,'-o',exe]
    if lib:
        helper=work/'lib.gy'; helper.write_bytes(lib.encode())
        cmd=[cc,'dev','build-many','-o',exe,path,helper]
    info=json.loads(invoke(cmd,work,int(bool(err))).stdout)
    n+=1
    if err:
        assert not exe.exists() and info['code']==err,(body[:240],info,err)
        return info
    assert info==dev_success()
    return exe

def expect(exe,out,*args,err=None):
    global n
    p=invoke([exe,*map(str,args)],work,2 if err else 0)
    assert p.stdout.decode().splitlines()==[str(x) for x in out],(p.stdout,out)
    if err: assert p.stderr.startswith(err.encode()+b' '),(err,p.stderr)
    n+=1

def demo(name): return (root/'examples'/(name+'.gy')).read_text('utf8')
with TemporaryDirectory(prefix='syntax-',dir=root/'build') as folder:
    work=Path(folder)
    # Former spellings have no compatibility parser. Exercise every
    # rejected shape through the artifact writer, including punctuation.
    rejected=[
        ('fn main(){return 42;}','S333'),
        ('fn main()=42;','S333'),
        ('fn main()->i64=42;','S201'),
        ('fn main()->i64{42}','S203'),
        ('fn main()->i64{return 1}','S201'),
        ('fn main()->unit{let a=1\nprint(a);}','S201'),
        ('fn main()->unit{var i=0;i=1}','S201'),
        ('fn main()->unit{print(1)}','S201'),
        ('fn main()->unit{for i in 0..3{break}}','S303'),
        ('fn main()->unit{while true{continue}}','S303'),
        ('fn main()->unit{if true{}else false{}}','S201'),
        ('fn main(x,y:i64)->unit{}','S201'),
        ('fn main(x:i64,)->unit{}','S201'),
        ('struct P{x,y:i64}fn main()->unit{}','S201'),
        ('struct P{x:i64,}fn main()->unit{}','S201'),
        ('fn main()->unit{vec v;}','S201'),
        ('fn main()->unit{map m;}','S201'),
        ('fn main()->unit{map m:str;}','S201'),
        ('fn main()->unit{vec v:i64;v+=42;}','S201'),
        ('fn main()->unit{var x=0;x+=1;}','S201'),
        ('fn main()->unit{var a=[1];a[0]*=3;}','S312'),
        ('fn main()->unit{map m:str,i64;m["a"]+=2;}','S312'),
        ('fn main()->unit{vec v:i64;_=vec_get(v,0);}','S306'),
        ('fn main()->unit{vec v:i64;vec_set(v,0,1);}','S306'),
        ('fn main()->unit{map m:i64,i64;_=map_get(m,0);}','S306'),
        ('fn main()->unit{map m:i64,i64;map_put(m,0,1);}','S306'),
        ('fn main()->unit{_=0Xff;}','S103'),
        ('fn f(x:u32)->u32{simd u32{return x;}}fn main()->unit{}','S202'),
        ('fn f(a:[i64;8])->[i64;8]{asm u16x8 { ret }}fn main()->unit{}','S201'),
        ('fn main()->i64{}','S309'),
        ('fn main()->unit{1;}','S203'),
        ('fn main()->i64{if true{return;}return 42;}','S317'),
        ('fn main()->i64{if true{return 1;}return;}','S317'),
        ('fn main()->i64{return 1;\nprint(3);}','S310'),
        ('fn main()->unit{let x=show();}fn show()->unit{}','S317'),
        ('fn main()->i64{return 1==1;}','S305'),
        ('fn main()->unit{let x=3;let y:bool=x;}','S305'),
        ('fn main()->i64{let x=42;x;}','S304'),
        ('fn main()->unit{_=no_such_name;}','S303'),
        ('fn main()->unit{_=true+1;}','S305'),
        ('fn main()->unit{let _=1;_=2;}','S304'),
        ('fn main()->unit{__=2;}','S303'),
        ('fn main()->i64{_=1;return _;}','S303'),
        ('fn main()->unit{let a=[1];a[0]=2;}','S304'),
        ('fn main()->unit{var a=[1];a[false]=1;}','S305'),
        ('fn main()->unit{var a=[1];a[0]=true;}','S305'),
        ('fn main()->unit{var a=[1];a[0];}','S312'),
        ('fn main()->unit{var a=1;a[0]=2;}','S305'),
        ('fn main()->unit{var a=[1];a[0]=[2];}','S305'),
        ('fn main()->i64{return 2x20;}','S103'),
        ('fn main()->i64{return 0x;}','S103'),
        ('fn main()->i64{return 0xg;}','S103'),
        ('fn main()->unit{_=1;;}','S203'),
        ('fn main()->unit{_=min(1,2,);}','S204'),
        ('fn main()->unit{_=[1,2,];}','S204'),
    ]
    for program,code in rejected:
        make(program,code)
    # A migration hint must point at the entire operator in UTF-8 bytes.
    for statement,old,code,example in [
        ('vec v:i64;v+=1;','+=','S201','vec_push'),
        ('var x=42;x-=1;','-=','S201','original operator'),
        ('map m:str,i64;m["결"]+=1;','+=','S312','map_get_or'),
        ('var xs=[1];xs[0]*=4;','*=','S312','index once'),
        ('if true {} else false {}','false','S201','if condition'),
        ('map m:str;',';','S201','map m:str,i64'),
        ('let x=1\nprint(x);','print','S201','semicolon')]:
        raw='// 🌱\nfn main()->unit{'+statement+'}'
        info=make(raw,code)
        span=info['span']
        assert raw.encode()[span['start']:span['end']]==old.encode() and example in info['hint'],info
    for op in '+-*/%':
        make(f'fn main()->unit{{var n=0;n{op}=2;}}','S201')
    for nl in ['\n','\r\n','\r',' ']:
        expect(make(nl.join(['fn main()->i64{','let n=40;','return n','+2;','}'])),[42])
        make(nl.join(['fn main()->i64{','let n=40','return n+2;','}']),'S201')
    # Only links containing a single conditional may be collapsed.
    for opcode in ('return ', 'v='):
        prefix='fn main(x:i64)->i64{var v=0;'
        chain=''.join(f'if x=={i} '+'{'+opcode+str(i+1)+';}else{' for i in range(110))
        end=opcode+'-1;'+'}'*110+('return v;' if opcode=='v=' else '')+'}'
        exe=make(prefix+chain+end)
        for i in (-1,0,1,47,48,80,109,110):expect(exe,[i+1 if 0<=i<110 else -1],i)
    exe=make('fn main(x:i64)->i64{var z=0; if x==0{z=1;}else{if x==1{z=2;}else{z=3;} z=z+10;}return z;}')
    for i,want in enumerate((1,12,13)):expect(exe,[want],i)
    make('fn main()->unit{'+'if true{'*49+'}'*50,'S402')
    # Removed library aliases remain ordinary user identifiers.
    for name in ['vec_get','vec_set','map_get','map_put']:
        expect(make(f'fn {name}(x:i64)->i64{{return x;}}fn main()->i64{{return {name}(42);}}'),[42])
    expect(make(demo('update')),[5],17)
    expect(make('fn main()->i64{var x=0;while x<8{x=x+1;if x<3{continue;}if x==5{break;}}return x;}'),[5])
    expect(make('fn main()->i64{return -9223372036854775808 / -1;}'),[-2**63])
    expect(make('import lib;fn main()->i64{return lib.twice(21);}',lib='module lib;fn twice(x:i64)->i64{return x*2;}'),[42])
    expect(make('fn main()->i64{return even(4);}fn even(n:i64)->i64{if n==0{return 42;}return odd(n-1);}'
                'fn odd(n:i64)->i64{if n==0{return 0;}return even(n-1);}'),[42])
    src='fn main()->i64{return f0();}'+''.join('fn f%d()->i64{return f%d();}'%(i,i+1) for i in range(350))
    expect(make(src+'fn f350()->i64{return 42;}'),[42])
    expect(make('fn main()->i64{let a=produce(7);return a[1];}fn produce(n:i64)->[i64;2]{return [n,n*6];}'),[42])
    expect(make('fn main()->i64{var a=[0;2048];a[2047]=42;return a[2047];}'),[42])
    expect(make('fn main()->i64{let x=point(42);return x.a;}struct P{a:i64}fn point(v:i64)->P{return P(v);}'),[42])
    expect(make('fn calc(x:i64)->Result{if x<0{return Err("negative");}return Ok(x);}'
                'fn main()->i64{return value_or(calc(42),0);}'),[42])
    expect(make('fn main()->i64{var s="";for i in 0..5000{s=str_concat(s,"결");}return codepoint_count(s);}'),[5000])
    expect(make('fn main()->unit{builder b;append(b,"안");append(b,"녕");print(finish(b));}'),['안녕'])
    # Private mutable arrays keep independent snapshots across calls and iterations.
    exe=make('''fn main(i:i64)->i64{
        let before=[3,4,5];
        var a=before;
        let other=a;
        a[i]=a[0]+39;
        print(a[i]);
        print(before[i]);
        return other[i];
    }''')
    for i in range(3): expect(exe,[42,i+3,i+3],i)
    for i in [-1,3,-2**63,2**63-1]: expect(exe,[],i,err='R007')
    expect(make('fn main()->i64{var a=[];a[0]=42;return 0;}'),[],err='R007')
    expect(make('fn main()->i64{var a=[0,3];for i in 0..7{a[0]=a[0]+a[1]*2;}return a[0];}'),[42])
    exe=make('''fn main()->i64{
        let a=edit([0,1],1,42);
        let b=edit([1,2],1,900);
        print(b[1]);
        return a[1];
    }fn edit(x:[i64;2],i:i64,v:i64)->[i64;2]{
        var a=x;
        a[i]=v;
        assert(x[1]!=v);
        return a;
    }''')
    expect(exe,[900,42])
    expect(make('''fn step(n:i64,a:[i64;2])->[i64;2]{
        if n==0{return a;}
        var t=a;
        t[0]=a[0]+1;
        let r=step(n-1,t);
        assert(t[0]==a[0]+1);
        return r;
    }fn main()->i64{let a=[1,2];let b=step(41,a);assert(a[0]==1);return b[0];}'''),[42])
    tell='fn tell(n:i64)->i64{print(n);return n;}'
    exe=make(tell+'fn main(i:i64)->i64{var a=[3];a[tell(i)]=tell(42);return a[0];}')
    expect(exe,[0,42,42],0);expect(exe,[1,42],1,err='R007')
    expect(make('fn main()->i64{var a=[1];a[-1]=3/0;return a[0];}'),[],err='R001')
    expect(make('fn main()->i64{var a=[1];a[3/0]=1;return a[0];}'),[],err='R001')
    make('fn touch(a:[i64;1])->unit{a[0]=1;}fn main()->unit{touch([0]);}','S304')
    for op,val,want in [('+',5,47),('-',5,37),('*',2,84),('/',-5,-8),('%',5,2)]:
        prog='fn main(n:i64)->i64{var a=[11,42];let b=a;a[1]=a[1]'+op+'n;print(b[1]);return a[1];}'
        expect(make(prog),[42,want],val)
    expect(make('fn main()->i64{var a=[1];a[0]=a[0]/0;return 0;}'),[],err='R001')
    expect(make('fn main()->i64{var a=[1];a[-1]=a[-1]/0;return 0;}'),[],err='R007')
    expect(make('fn main()->i64{var a=[9223372036854775807];a[0]=a[0]+1;return a[0];}'),[-2**63])
    exe=make(tell+'fn main(i:i64)->i64{var a=[5,8];let k=tell(i);a[k]=a[k]*tell(2);return a[i];}')
    expect(exe,[1,2,16],1);expect(exe,[2],2,err='R007')
    # A discard evaluates once in source order. A binding named _ still wins.
    expect(make(tell+'fn main(n:i64)->i64{_=tell(n)+tell(n+1);_=true;return 0x2A;}'),[5,6,42],5)
    expect(make('fn main()->i64{var _=1;_=40;return _+2;}'),[42])
    expect(make('fn main()->i64{_=41;let _=42;return _;}'),[42])
    expect(make('fn main()->unit{_=0x2a;_=1.0;print(true);}'),['true'])
    expect(make('fn main(n:i64)->unit{_=1/n;}'),[],0,err='R001')
    expect(make('fn main()->unit{let v=bytes(1);_=v[-1];}'),[],err='R007')
    expect(make('fn main()->i64{let v=bytes(1);_=set(v);return v[0];}fn set(v:[]mut u8)->i64{v[0]=42;return 1;}'),[42])
    expect(make(tell+'fn main()->i64{for i in 0..3{_=tell(i);}return 4;}'),[0,1,2,4])
    make('const _=1;fn main()->unit{_=2;}','S304')
    make('fn main()->unit{_=f();} fn f()->unit{}','S317')
    # Hex and decimal literal values have the same signed domain.
    def literal(x):
        return 'fn main()->i64{return '+x+';}'
    for v in (0,9,10,15,16,31,127,128,255,256,65535,65536,(1<<31)-1,
              1<<31,(1<<32)-1,1<<53,(1<<63)-1,-1,-(1<<31),-(1<<63)):
        dec=make(literal(str(v)))
        hx=make(literal(hex(v)))
        expect(hx,[v])
        assert hx.read_bytes()==dec.read_bytes(),v
    expect(make('const LOWER=-0x8000000000000000;fn main()->i64{print(LOWER);return 0x7FFFFFFFFFFFFFFF;}'),[-2**63,2**63-1])
    expect(make('fn main()->i64{let a:[i64;0x3]=[0x2a;0x3];print(0x0e3);return a[0x2];}'),[227,42])
    expect(make('fn main()->i64{print(0x'+'0'*142+'f);return 0xDeAdbeEF;}'),[15,0xdeadbeef])
    expect(make(literal('trunc_i64(1e2) + 0xe')),[114])
    for lit in ('0X_','0x1g','0x0x0','0X1name','0xf_1'):
        make(literal(lit),'S103')
    for lit in ('0x8000000000000000','-0x8000000000000001','0x10000000000000000',
                '0x'+'f'*100,'0x'+'0'*130+'8000000000000000'):
        make(literal(lit),'S104')
    print(json.dumps(dict(host=host,passed=n,forwardCalls=351,arrayValueSemantics=True,rejected=len(rejected))))
