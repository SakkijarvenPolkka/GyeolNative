"""Large immutable text and non-escaping builder checks. No raised arena limit."""
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import run
import json,sys
root=Path(__file__).resolve().parents[1]
cc=root/'build'/('gyeol.exe' if sys.platform=='win32' else 'gyeol-linux-x64')
count=0
def call(*args,code=0,err=None):
    global count
    p=run(args,cwd=work,timeout=25,input=b'',capture_output=True)
    assert p.returncode==code,(args,p.returncode,p.stdout[:120],p.stderr[:200])
    if err: assert p.stderr.startswith(err.encode()+b' '),p.stderr[:200]
    else: assert not p.stderr
    count+=1
    return p.stdout
def make(source,err=None):
    file=work/'test.gy'
    file.write_bytes(source.encode())
    out=work/(str(count)+'.exe')
    d=json.loads(call(cc,'dev','build',file,'-o',out,code=int(err is not None)))
    if err: assert d.get('code')==err and not out.exists(),(source,d)
    else: assert d['ok'],d
    return out
with TemporaryDirectory(prefix='builders-',dir=root/'build') as temp:
    work=Path(temp)
    csv=make((root/'examples/csv.gy').read_text('utf8'))
    for rows in (0,1,1312,25000):
        expected='\n'.join(str(i) for i in range(rows)).encode()
        actual=call(csv,str(rows))
        assert actual==expected,(rows,len(actual),len(expected),actual[:64])
        if rows==1312:
            payload=actual
            assert len(payload)==5449
    demo=make((root/'examples/builder.gy').read_text('utf8'))
    assert call(demo).replace(b'\r\n',b'\n')=='서울\n서울/결\none | two | three'.encode()
    direct=make('fn main(n:i64)->i64{builder b;for i in 0..n{append(b,"x");}return byte_len(finish(b));}')
    for size in (0,1,63,64,65,3661,3662,100000,1048576):
        assert int(call(direct,str(size)))==size
    assert int(call(direct,'1048577'))==1048577
    multi=make('fn main(n:i64)->i64{var s:str="";for i in 0..n{s=str_concat(s,"🌱");s=str_concat(s,"결");}return byte_len(s)*10+codepoint_count(s);}')
    assert int(call(multi,'10000'))==720000
    plain=make('fn main()->unit{write(str_join(":"));write(str_join("|","","","x",""));write("\\0");}')
    assert call(plain)==b'||x|\x00'
    retained=make('fn main()->i64{var s:str="";var saved:str="";for i in 0..3662{saved=s;s=str_concat(s,"x");}return byte_len(saved);}')
    assert int(call(retained))==3661
    alias=make('fn main()->unit{var s:str="";var saved:str="";for i in 0..3{saved=s;s=str_concat(s,"x");}print(saved);print(s);}')
    assert call(alias).splitlines()==[b'xx',b'xxx']
    customcat=make('fn str_concat(a:str,b:str)->str{return "override";}fn main()->unit{var s:str="";for i in 0..5{s=str_concat(s,"x");}write(s);}')
    assert call(customcat)==b'override'
    two=make('fn main()->unit {builder a;builder b;for i in 0..5000{append(a,"a");append(b,"결");}print(byte_len(finish(a)));print(byte_len(finish(b)));}')
    assert call(two).splitlines()==[b'5000',b'15000']
    nested=make('fn f(n:i64)->str{builder b;append(b,"x");if n>0{append(b,f(n-1));}return finish(b);}fn main()->unit{write(f(100));}')
    assert call(nested)==b'x'*101
    for body in ['print(b);','let a:i64=b;','append(b,b);','print(array_len(b));','print(b[0]);','print(use(b));']:
        make('fn use(a:i64)->i64{return a;}fn main()->unit{builder b;'+body+'}','S327')
    make('fn main()->unit{builder b;append(b,5);}','S305')
    make('fn main()->unit{write(str_join(",","x",false));}','S305')
    print(json.dumps(dict(passed=count,builderBytes=1048577,csv1312=len(payload),retainedAliases=True)))
