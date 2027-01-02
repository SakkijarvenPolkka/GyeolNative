"""A compiler seed and its textual inputs. No shell, packages, PATH lookup or linker."""
from pathlib import Path
from hashlib import sha256
from tempfile import TemporaryDirectory
from subprocess import run
import sys, json
assert sys.platform=='linux'
root=Path(__file__).resolve().parents[1]
build=root/'build'
units=['platform/sources.txt']+(root/'platform'/'sources.txt').read_text('ascii').splitlines()+(root/'platform/inputs.txt').read_text('ascii').splitlines()
cc=build/'gyeol-linux-x64'
total=0
with TemporaryDirectory(prefix='offline-',dir=build) as tmp:
    work=Path(tmp)
    def invoke(program,*args,code=0):
        global total
        p=run([program,*args],cwd=work,env={'PATH':''},input=b'',capture_output=True,timeout=40)
        assert p.returncode==code and not p.stderr,(args,p.returncode,p.stdout[:160],p.stderr[:160])
        total+=1
        return p.stdout
    def compile_with(program,*args,code=0):
        data=json.loads(invoke(program,*args,code=code))
        assert data['ok']==(not code)
        return data.get('code')
    for name in units:
        dest=work/name
        dest.parent.mkdir(exist_ok=True)
        dest.write_bytes((root/name).read_bytes())
    assert all(p.suffix in ('.gy','.gya','.txt') for p in work.rglob('*') if p.is_file())
    first=work/'first'
    second=work/'second'
    compile_with(cc,'rebuild','-o',first)
    compile_with(first,'rebuild','-o',second)
    assert cc.read_bytes()==first.read_bytes()==second.read_bytes()
    assert compile_with(first,'rebuild','-o',first,code=1)=='S503'
    trial=work/'trial.gy'
    trial.write_bytes(b'fn main()->i64 { if 5 <> 7 { return 42; } return 0; }')
    old=compile_with(first,'dev','check',trial,code=1)
    lex=work/'src'/'source.gy'
    token=b'fn paired(a: i64, b: i64) -> i64 {'
    original=lex.read_bytes()
    assert original.count(token)==1
    lex.write_bytes(original.replace(token,token+b'\n    if a == 60 && b == 62 { return 258; }'))
    new=work/'new'
    compile_with(second,'rebuild','-o',new)
    compile_with(new,'rebuild','-o',work/'new2')
    assert new.read_bytes()!=(cc.read_bytes()) and new.read_bytes()==(work/'new2').read_bytes()
    compile_with(new,'dev','build',trial,'-o',work/'program')
    assert invoke(work/'program').strip()==b'42'
    abi=work/'platform'/'abi.gy'
    abi.write_bytes(abi.read_bytes()+b'\n')
    assert compile_with(new,'rebuild','-o',work/'bad',code=1)=='S507'
    assert not (work/'bad').exists()
    print(json.dumps(dict(passed=total,toolsOnPath=0,units=len(units),original=sha256(first.read_bytes()).hexdigest(),
          changed=sha256(new.read_bytes()).hexdigest(),previousError=old,newResult=42)))
