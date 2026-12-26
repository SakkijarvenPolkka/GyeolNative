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
    help_text=invoke(cc,'--help')
    assert spec['version'].encode() in help_text
    assert ('|'.join(spec['targets'])).encode() in help_text
    lib=json.loads(invoke(cc,'stdlib','--json'))
    assert lib['intrinsics']==spec['intrinsics']
    import re
    expected={p.stem:re.findall(r'^fn ([^\n{]+)',p.read_text('utf8'),re.M) for p in (root/'stdlib').glob('*.gy')}
    assert lib['files']==expected
    assert b'array_replace' in invoke(cc,'explain','array')
    guide=invoke(cc,'context','--budget','1000000')
    assert all(word in guide for word in (b'read_bytes',b'write_bytes_new',b'stdin_bytes()',b'write_bytes([]u8)',b'byte_slice',b'integerTable',
                                        b'mut vec[',b'bytes_text',b'eprint',b'exit(2)',b'max_instructions'))
    assert 'compactExamples' not in spec
    assert all(row.encode() in guide for row in spec['grammar']+spec['exportGrammar'])
    assert all(item.encode() in guide for item in spec['intrinsics'])
    # Every topic must yield exactly one complete object and no trailing
    # padding, including message lengths that land on an alignment boundary.
    messages=(root/'host/program.gya').read_text('utf8')
    hints=messages.split('message syntax-hints past-syntax-hints\n',1)[1].split('\nmessage ',1)[0]
    ids=[line[1:].split(' ',1)[0] for line in hints.splitlines() if line.startswith('|')]
    assert ids and all(code.isdecimal() for code in ids) and len(ids)==len(set(ids)),'ambiguous hint ID'
    catalog=messages.split('message explain-table past-explain-table\n',1)[1]
    seen=set()
    for line in catalog.splitlines():
        if not line.startswith('|'): break
        key,value=line[1:].split(' ',1)
        assert key not in seen
        expected=dict(ok=True,code=key,message=json.loads(value))
        response=invoke(cc,'explain',key)
        assert json.loads(response)==expected and response.endswith(b'\n'),(key,response)
        seen.add(key)
    assert {'S101','S312','S335','S359','S360','S361','S362','S508','R009'}<=seen
    for key in ('','S','S33','S3350','S335 ','R000','X335'):
        assert json.loads(invoke(cc,'explain',key,code=1))['code']=='S504'
    if sys.platform=='win32':
        assert json.loads(invoke(cc,'explain','s335'))['code']=='S335'
    else:
        assert json.loads(invoke(cc,'explain','s335',code=1))['code']=='S504'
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
