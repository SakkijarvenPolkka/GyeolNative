"""Record the original immutable-concatenation boundary and span in the native CLI."""
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import run
import json,sys
root=Path(__file__).resolve().parents[1]
cc=root/'build'/('gyeol.exe' if sys.platform=='win32' else 'gyeol-linux-x64')
if len(sys.argv)>1: cc=root/sys.argv[1]
# The optional pre-fix compiler predates the development prefix.
command=[cc] if len(sys.argv)>1 else [cc,'dev']
with TemporaryDirectory(prefix='text-repro-',dir=root/'build') as folder:
    work=Path(folder)
    def call(*args,code=0):
        p=run(args,cwd=work,input=b'',timeout=12,capture_output=True)
        assert p.returncode==code,(p.returncode,p.stdout,p.stderr)
        return p
    def make(name,text):
        src=work/(name+'.gy'); src.write_bytes(text.encode())
        out=work/(name+'.exe')
        call(*command,'build',src,'-o',out)
        return out
    old=make('old','fn main(n:i64)->i64{var s:str="";for i in 0..n {s=str_concat(s,"x");}return byte_len(s);}')
    assert call(old,'3661').stdout.strip()==b'3661'
    if len(sys.argv)>1:
        err=call(old,'3662',code=2).stderr
        assert err.startswith(b'R014 '),err
    else:
        assert call(old,'3662').stdout.strip()==b'3662'
        assert call(old,'100000').stdout.strip()==b'100000'
        assert call(old,'1048577').stdout.strip()==b'1048577'
    src=work/'err.gy'
    src.write_bytes(b'fn main()->i64 {return true + 1;}')
    failure=json.loads(call(*command,'check',src,code=1).stdout)
    span=failure['span']
    selected=src.read_bytes()[span['start']:span['end']].decode()
    if len(sys.argv)==1: assert selected=='true',selected
    else: assert selected=='true +',selected
    print(json.dumps(dict(passed=5 if len(sys.argv)>1 else 7,largeChecked=3661 if len(sys.argv)>1 else 1048577,
                          limitError=err.decode().strip() if len(sys.argv)>1 else None,selected=selected)))
