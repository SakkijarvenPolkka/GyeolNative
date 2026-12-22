"""Check shipped help against the catalog and reject stale source locks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import run
from shutil import copyfile
import json,sys
root=Path(__file__).resolve().parents[1]
cc=root/'build'/('gyeol.exe' if sys.platform=='win32' else 'gyeol-linux-x64')
count=0
def invoke(*args,code=0,data=b''):
    global count
    p=run(args,cwd=work,input=data,capture_output=True,timeout=20)
    assert p.returncode==code and not p.stderr,(args,p.returncode,p.stderr[:200],p.stdout[:200])
    count+=1
    return p.stdout
with TemporaryDirectory(prefix='spec-',dir=root/'build') as folder:
    work=Path(folder)
    if root.name=='native' and (root.parent/'.github/workflows/native-linux.yml').exists():
        front='> Run these commands from the native directory.\n\n'
        expected=front+(root/'GPT.md').read_text('utf8').replace('](docs/language.json)','](native/docs/language.json)')
        assert (root.parent/'GPT.md').read_text('utf8')==expected
    spec=json.loads((root/'docs/language.json').read_bytes())
    assert json.loads(invoke(cc,'spec','--json'))==spec
    assert invoke(cc,'--version').decode().strip()==spec['version']
    caps=json.loads(invoke(cc,'capabilities','--json'))
    assert all(spec[k]==v for k,v in caps.items())
    lib=json.loads(invoke(cc,'stdlib','--json'))
    assert lib['intrinsics']==spec['intrinsics']
    assert set(lib['files'])=={p.stem for p in (root/'stdlib').glob('*.gy')}
    assert b'array_replace' in invoke(cc,'explain','array')
    guide=invoke(cc,'context','--budget','1000000')
    assert all(word in guide for word in (b'read_bytes',b'write_bytes_new',b'byte_slice',b'integerTable'))
    assert json.loads(invoke(cc,'explain','S335'))['code']=='S335'
    for budget in [32,64,192,512,1000,2000,4000,8192,16000,1000000]:
        msg=invoke(cc,'context','--budget',str(budget))
        assert len(msg)<=budget and b'Gyeol' in msg and msg.decode('utf8').strip()
        assert guide.startswith(msg) and msg.endswith(b'\n'),(budget,msg[-64:])
        tail=guide[len(msg):].splitlines(keepends=True)
        assert not tail or len(msg)+len(tail[0])>budget,budget
        if budget==2000: used=len(msg)
    for bad in ['','0','31','-1','1e6','1000001','+40','2.5']:
        assert json.loads(invoke(cc,'context','--budget',bad,code=1))['code']=='S500'
    examples=json.loads(invoke(cc,'examples','--compact'))
    assert examples==spec['examples']
    for i,item in enumerate(examples):
        src=work/'example.gy'
        src.write_bytes(item['source'].encode())
        exe=work/(str(i)+'.exe')
        invoke(cc,'check',src,'--json')
        invoke(cc,'build',src,'-o',exe)
        result=invoke(exe,*item.get('args',[]),data=item.get('stdin','').encode())
        assert result.decode('utf8').replace('\r\n','\n').rstrip('\n')==item['output'],item
    invoke(sys.executable,'-I','-B','-S',root/'bootstrap/catalog.py','--check')
    # A source-only tree. Deliberately stale docs, grammar and CLI source.
    files=json.loads((root/'docs/spec-lock.json').read_bytes())
    for name in list(files)+['docs/spec-lock.json',
                             'docs/grammar.ebnf','GPT.md']:
        dest=work/name
        dest.parent.mkdir(parents=True,exist_ok=True)
        copyfile(root/name,dest)
    drift=[]
    for name in ('GPT.md','docs/grammar.ebnf','host/windows.gya','docs/language.json'):
        path=work/name
        orig=path.read_bytes()
        path.write_bytes(orig+b'\n')
        p=run([sys.executable,'-I','-B','-S',work/'bootstrap/catalog.py','--check'],
              cwd=work,input=b'',capture_output=True,timeout=20)
        assert p.returncode and not (work/'build').exists() and not p.stdout,p
        result=json.loads(p.stderr)
        assert result['code']=='SPEC_DRIFT'
        drift.append(name)
        path.write_bytes(orig)
        count+=1
    print(json.dumps(dict(passed=count,driftBlocked=drift,examples=len(examples),bytesAt2000=used)))
