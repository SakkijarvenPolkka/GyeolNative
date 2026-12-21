"""Omitted annotations, tail returns, optional terminators, and private array stores."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke
n=0
def make(body,err=None,lib=None):
    global n
    path=work/'program.gy'; path.write_bytes(body.encode())
    exe=work/(str(n)+suffix)
    cmd=[cc,'build',path,'-o',exe]
    if lib:
        helper=work/'lib.gy'; helper.write_bytes(lib.encode())
        cmd=[cc,'build-many','-o',exe,path,helper]
    info=json.loads(invoke(cmd,work,int(bool(err))).stdout)
    n+=1
    if err:
        assert not exe.exists() and info['code']==err,(body[:240],info,err)
        return info
    assert info=={'ok':True}
    return exe

def expect(exe,out,*args,err=None):
    global n
    p=invoke([exe,*map(str,args)],work,2 if err else 0)
    assert p.stdout.decode().splitlines()==[str(x) for x in out],(p.stdout,out)
    if err: assert p.stderr.startswith(err.encode()+b' '),(err,p.stderr)
    n+=1

def demo(name): return (root/'examples'/(name+'.gy')).read_text('utf8')
with TemporaryDirectory(prefix='compact-',dir=root/'build') as folder:
    work=Path(folder)
    a=make(demo('compact'))
    b=make('fn main(n:i64)->i64{var total:i64=0;for i in 0..n{total+=i;}return total;}')
    for n0 in [-1,0,1,2,1234]:
        v=max(0,n0)
        expect(a,[v*(v-1)//2],n0); expect(b,[v*(v-1)//2],n0)
    expect(make(demo('update')),[5],17)
    expect(make('fn main(){40+2}'),[42])
    expect(make('fn main()->i64{42}'),[42])
    expect(make('fn main(){return 42}'),[42])
    expect(make('fn main(){return 42;}'),[42])
    expect(make('fn main(){return;}'),[])
    expect(make('fn main(){}'),[])
    expect(make('fn main(){print("결")}'),['결'])
    expect(make('fn main(){inc(41)}fn inc(n:i64){n+1}'),[42])
    expect(make('fn main(){show(42)}fn show(x:i64){print(x)}'),[42])
    expect(make('fn main(){let x=3\nlet y=5\n(x+y)*2}'),[16])
    expect(make('fn main(){let x=40 // comment\r\nlet y=x\r\n +2\r\ny}'),[42])
    expect(make('fn main(){let x=42\nif true {return x}\n0}'),[42])
    expect(make('fn main(){if false {return 3}else{return 42}}'),[42])
    expect(make('fn main(){let z=ok(42)\nif z {return 42}\n0}fn ok(x:i64){x==42}'),[42])
    expect(make('fn main(){let x=triple(14)\nprint(x)\nx}fn triple(n:i64){n*3}'),[42,42])
    expect(make('fn main(){let a=41\nlet b=inc(a)\nb}fn inc(x:i64){x+1}'),[42])
    expect(make('fn main(){var x=0\nwhile x<8{x+=1\nif x<3{continue}\nif x==5{break}}\nx}'),[5])
    expect(make('fn main(){var x=1\nx*=23\nx-=4\nx+=65\nx/=2\nx}'),[42])
    expect(make('fn main(){let x=fn8(1,2,3,4,5,6,7,8)\nx}fn fn8(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64,g:i64,h:i64){a+b+c+d+e+f+g+h}'),[36])
    expect(make('fn main(){let a=9223372036854775807\na+1}'),[-2**63])
    expect(make('fn main(){-9223372036854775808 / -1}'),[-2**63])
    expect(make('fn main(){first(20)}fn first(a:i64){second(a)+2}fn second(n:i64){2*n}'),[42])
    expect(make('fn main(){even(4)}fn even(n:i64){if n==0{return 42}odd(n-1)}fn odd(n:i64)->i64{if n==0{return 0}even(n-1)}'),[42])
    expect(make('import lib;fn main(){lib.twice(21)}',lib='module lib;fn twice(x:i64){x*2}'),[42])
    expect(make('fn main(){byte_len(label())}fn label(){str_slice("결ABC",0,1)}'),[3])
    expect(make('fn main(){var s=""\nfor i in 0..5000{s=str_concat(s,"결")}\ncodepoint_count(s)}'),[5000])
    expect(make('fn main(){builder b\nappend(b,"안")\nappend(b,"녕")\nprint(finish(b))}'),['안녕'])
    expect(make('struct P{x:i64,y:i64}fn main(){let a=point(42)\na.x}fn point(x:i64){P(x,0)}'),[42])
    expect(make('fn main(){value_or(calc(42),0)}fn calc(n:i64){if n<0{return Err("bad")}Ok(n)}'),[42])
    expect(make('fn main(){let a=produce(7)\na[1]}fn produce(n:i64){[n,n*6]}'),[42])
    expect(make('fn main(){let a=produce(7)\na[5]}fn produce(n:i64){[n;10]}'),[7])
    expect(make('fn main(){var a=[0;2048]\na[2047]=42\na[2047]}'),[42])
    assert make('fn main(){if false {return true}42}','S305')['actual']=='i64'
    for src,code in [
        ('fn main(){1==1}','S308'),('fn main(){"x"}','S308'),
        ('fn main(){[1]}','S308'),('fn main(){false;}','S203'),
        ('fn main()->unit{1}','S317'),('fn main()->i64{}','S309'),
        ('fn main(n:i64){if n>0{return n}}','S309'),
        ('fn main(){let x=1 let y=2;return y;}','S201'),
        ('fn main(){let a=1;a=3;a}','S304'),
        ('fn main(){let x=3;let y:bool=x;return 1;}','S305'),
        ('fn main(){let x=show();x}fn show(){}','S317'),
        ('fn main(){let x=1;x;}', 'S304'),
        ('fn main(){loop(4)}fn loop(n:i64){loop(n-1)}','S333'),
        ('fn main(){a()}fn a(){b()}fn b(){a()}','S333'),
        ('fn main(){main()}','S333'),
        ('fn f(a:i64,b:i64){kernel u32{return sub_sat(a,b);}}fn main(){0}','S333'),
        ('fn main(){if true{return;}42}','S317'),
        ('fn main(){if true{return 1;}return;}','S317'),
        ('fn main(){return 1;\nprint(3)}','S310')]:
        make(src,code)
    src='fn main(){f0()}'+''.join('fn f%d(){f%d()}'%(i,i+1) for i in range(350))+'fn f350(){42}'
    expect(make(src),[42])
    cycle=src.replace('fn f350(){42}','fn f350(){f0()}')
    make(cycle,'S333')
    expect(make('fn add(a,b:i64) = a+b\nfn main() = add(17,25)'),[42])
    expect(make('fn add(a,b:i64)->i64 = a+b;fn main()->i64 = add(17,25);'),[42])
    expect(make('fn main()=f(1,2,3,4,5,6,7,8)\nfn f(a,b,c,d,e,f,g,h:i64)=a+b+c+d+e+f+g+h'),[36])
    expect(make('fn main(a,b:str)=byte_len(a)+byte_len(b)'),[7],'결','🌱')
    expect(make('fn main(a,b:i64)=a-b'),[42],48,6)
    expect(make('fn main()=label(42,true)\nfn label(x:i64,v:bool){if v{return x}0}'),[42])
    expect(make('fn main(){let v=21\nadd(v,v)}\nfn add(a,b:i64)=a+b'),[42])
    expect(make('fn make(x:i64)=[x;4]\nfn main()=make(42)[3]'),[42])
    expect(make('fn a()=P(42)\nstruct P{x:i64}\nfn main()=a().x'),[42])
    expect(make('fn main()=f(21)',lib='fn f(n:i64)=2*n'),[42])
    expect(make('import math;fn main()=math.twice(21)',lib='module math;fn twice(n:i64)=2*n'),[42])
    expect(make('fn main()=1\n+2\n+39'),[42])
    for src,code in [
        ('fn main()=','S204'),('fn main()=;','S204'),('fn main()=2 3','S201'),
        ('fn main()=1 fn other()=2','S201'),('fn main(a,b)=a+b','S201'),
        ('fn main(a,b:i64,c:str)=0','S308'),('fn main(a,a:i64)=a','S302'),
        ('fn main(a,b,c,d,e:i64)=0','S308'),('fn main()->i64=false','S305'),
        ('fn main()=f()\nfn f()=f()','S333')]:
        make(src,code)
    # A private mutable array cannot overwrite an original, its callers,
    # previously returned values, or a prior iteration's saved snapshot.
    exe=make('''fn main(i:i64){
        let before=[3,4,5]
        var a=before
        let other=a
        a[i]=a[0]+39
        print(a[i])
        print(before[i])
        other[i]
    }''')
    for i in range(3): expect(exe,[42,i+3,i+3],i)
    for i in [-1,3,-2**63,2**63-1]: expect(exe,[],i,err='R007')
    expect(make('fn main(){var a=[];a[0]=42;0}'),[],err='R007')
    expect(make('fn main(){var a=[1,2];a[1]=a[1]*21;a[1]}'),[42])
    expect(make('fn main(){var a=[0,3];for i in 0..7{a[0]=a[0]+a[1]*2}a[0]}'),[42])
    exe=make('''fn main(){
        let a=edit([0,1],1,42)
        let b=edit([1,2],1,900)
        print(b[1])
        a[1]
    }fn edit(x:[i64;2],i:i64,v:i64){
        var a=x
        a[i]=v
        assert(x[1]!=v)
        a
    }''')
    expect(exe,[900,42])
    expect(make('''fn step(n:i64,a:[i64;2])->[i64;2]{
        if n==0{return a}
        var t=a
        t[0]=a[0]+1
        let r=step(n-1,t)
        assert(t[0]==a[0]+1)
        r
    }fn main(){let a=[1,2];let b=step(41,a);assert(a[0]==1);b[0]}'''),[42])
    exe=make('fn tell(n:i64){print(n);n}fn main(i:i64){var a=[3];a[tell(i)]=tell(42);a[0]}')
    expect(exe,[0,42,42],0);expect(exe,[1,42],1,err='R007')
    expect(make('fn main(){var a=[1];a[-1]=3/0;a[0]}'),[],err='R001')
    expect(make('fn main(){var a=[1];a[3/0]=1;a[0]}'),[],err='R001')
    for src,code in [
        ('let a=[1];a[0]=2;', 'S304'),('var a=[1];a[false]=1;', 'S305'),
        ('var a=[1];a[0]=true;', 'S305'),('var a=[1];a[0];', 'S312'),
        ('var a=1;a[0]=2;', 'S305'),('var a=[1];a[0]=[2];','S305')]:
        make('fn main(){'+src+'0}',code)
    make('fn touch(a:[i64;1]){a[0]=1}fn main(){touch([0]);0}','S304')
    for op,val,want in [('+',5,47),('-',5,37),('*',2,84),('/',-5,-8),('%',5,2)]:
        prog='fn main(n:i64){var a=[11,42];let b=a;a[1]'+op+'=n;print(b[1]);a[1]}'
        expect(make(prog),[42,want],val)
    expect(make('fn main(){var a=[1];a[0]/=0;a[0]}'),[],err='R001')
    expect(make('fn main(){var a=[1];a[-1]/=0;a[0]}'),[],err='R007')
    expect(make('fn main(){var a=[];a[0]+=1;0}'),[],err='R007')
    expect(make('fn main(){var a=[9223372036854775807];a[0]+=1;a[0]}'),[-2**63])
    exe=make('fn tell(n:i64){print(n);n}fn main(i:i64){var a=[5,8];a[tell(i)]*=tell(2);a[i]}')
    expect(exe,[1,2,16],1);expect(exe,[2],2,err='R007')
    expect(make('fn main(){var a=[2,7];a[0]+=a[0]*a[1];a[0]}'),[16])
    # A discard evaluates once in source order and does not create a local.
    probe='fn show(x:i64){print(x);x}fn main(n:i64){_=show(n)+show(n+1);_=true;0x2A}'
    expect(make(probe),[5,6,42],5)
    expect(make('fn main(){var _=1;_=40;_+2}'),[42])
    expect(make('fn main(){_=41; let _=42;_}'),[42])
    expect(make('fn main(){_=0x2a\n_=1.0\nprint(true)}'),['true'])
    expect(make('fn main(n:i64){_=1/n;0}'),[],0,err='R001')
    expect(make('fn main(){let v=bytes(1);_=v[-1];0}'),[],err='R007')
    expect(make('fn main(){let v=bytes(1);_=set(v);v[0]}fn set(v:[]mut u8){v[0]=42;1}'),[42])
    expect(make('fn main(){for i in 0..3 {_=log(i);}4}fn log(x:i64){print(x);1}'),[0,1,2,4])
    for body,code in [('let _=1;_=2;0','S304'),('_=1;_','S303'),('__=2;0','S303'),
                      ('_=no_such_name;0','S303'),('_=true+1;0','S305')]:
        make('fn main(){'+body+'}',code)
    make('const _=1; fn main(){_=2;0}','S304')
    make('fn main(){_=f();0} fn f()->unit{}','S317')
    # Hex notation has the same checked signed range and decimal exponent rules.
    for v in (0,9,10,15,16,31,127,128,255,256,65535,65536,(1<<31)-1,
              1<<31,(1<<32)-1,1<<53,(1<<63)-1,-1,-(1<<31),-(1<<63)):
        dec=make('fn main(){'+str(v)+'}')
        hx=make('fn main(){'+hex(v)+'}')
        expect(hx,[v])
        assert hx.read_bytes()==dec.read_bytes(),v
    expect(make('const LOWER=-0x8000000000000000;fn main(){print(LOWER);0X7FFFFFFFFFFFFFFF}'),[-2**63,2**63-1])
    expect(make('fn main(){let a:[i64;0x3]=[0x2a;0X3]; print(0x0e3);a[0x2]}'),[227,42])
    expect(make('fn main(){print(0x'+'0'*142+'f);0XDeAdbeEF}'),[15,0xdeadbeef])
    expect(make('fn main(){trunc_i64(1e2) + 0xe}'),[114])
    for lit in ('0x','0xg','0X_','0x1g','0x0x0','0X1name','2x20','0xf_1'):
        make('fn main(){'+lit+'}','S103')
    for lit in ('0x8000000000000000','-0X8000000000000001','0x10000000000000000',
                '0x'+'f'*100,'0X'+'0'*130+'8000000000000000'):
        make('fn main(){'+lit+'}','S104')
    print(json.dumps(dict(host=host,passed=n,forwardCalls=351,arrayValueSemantics=True)))
