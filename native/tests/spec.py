"""Check shipped help against the catalog and reject stale source locks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import run
from shutil import copyfile
import json,re,sys
root=Path(__file__).resolve().parents[1]
cc=root/'build'/('gyeol.exe' if sys.platform=='win32' else 'gyeol-linux-x64')
count=0
def invoke(*args,code=0,data=b''):
    global count
    p=run(args,cwd=work,input=data,capture_output=True,timeout=20)
    assert p.returncode==code and not p.stderr,(args,p.returncode,p.stderr[:200],p.stdout[:200])
    count+=1
    return p.stdout

def host_text(raw,win):
    # win:report inserts CR before each LF. Compare the exact stdout bytes
    # so a missing CR, doubled CR or truncated final line still fails.
    assert b'\r' not in raw
    return raw.replace(b'\n',b'\r\n') if win else raw

def check_help(spec,observed):
    # The generator only updates banners and target lists. Check the
    # hand-written menu on both hosts, and every byte on this host.
    def forms(row):
        verbs,_,args=row.partition(' ')
        names=verbs.split('|')
        assert len(names)==len(set(names)),('repeated help verb',row)
        return {(verb+' '+args).rstrip() for verb in names}
    common=set().union(*(forms(row) for row in spec['cli']['both']))
    windows=set().union(*(forms(row) for row in spec['cli']['windowsOnly']))
    for host in ('linux','windows'):
        source=(root/'host'/(host+'.gya')).read_bytes()
        literal,=re.findall(rb'^(?:bytes|text) \S+ (Gyeol\\20.+)$',source,re.M)
        raw=re.sub(rb'\\([0-9a-fA-F]{2})',lambda m:bytes([int(m[1],16)]),literal)
        win=host=='windows'
        if win:
            assert raw.endswith(b'\0')
            raw=raw[:-1]
        assert raw.endswith(b'\n') and b'\0' not in raw
        if win==(sys.platform=='win32'):
            wanted=host_text(raw,win)
            assert observed==wanted,(host,len(observed),len(wanted))
        lines=raw.decode('utf8').splitlines()
        targets=[line.strip() for line in lines if line.strip().startswith('TARGET ')]
        assert targets==['TARGET '+'|'.join(spec['targets'])],(host,targets)
        aliases=[line.strip()[4:] for line in lines if line.strip().startswith('OPT ')]
        assert len(aliases)<=1,(host,aliases)
        opt=aliases[0] if aliases else ''
        shown=set()
        for line in lines:
            # Usage rows start with two spaces and a command or flag.
            # Two explanatory sentences also start with a lower-case word.
            if not re.match(r'^  [a-z-]',line): continue
            line=line.strip()
            if line.startswith(('uefi-x64 builds ','build and build-many default ')): continue
            if line.startswith(('check --export ','object|header|proof ')):
                line=line.replace('[--target OS]','[--target linux-x64|windows-x64]')
            if line.startswith(('run ','run-text ','test ')):
                line=re.sub(r'  +\([^()]*\)$','',line).replace('FILE.gy','FILE').replace('FILE [FILE ...]','FILE ...')
            entries=forms(line.replace('[OPT]',opt))
            assert not entries & shown,(host,'duplicate help forms',sorted(entries & shown))
            shown.update(entries)
        # The short menu gives S305 as its example. The array topic is
        # exercised directly below, independently of the menu wording.
        allowed=common | (windows if win else set())
        missing=allowed-shown-{'explain array'}
        assert not missing,(host,'missing help forms',sorted(missing))
        assert win or not windows.intersection(shown),(host,windows.intersection(shown))
        assert not shown-allowed,(host,'unexpected help forms',sorted(shown-allowed))

def check_context(spec,observed,messages):
    # Read the complete checked-in message independently of the generator.
    # '>' continues a literal and '|' emits its final LF.
    body=messages.split('message guide guide-end\n',1)[1].split('\n# Optional diagnostic fields.',1)[0]
    rows=body.split('\n')
    assert all(row.startswith(('>','|')) for row in rows)
    raw=''.join(row[1:]+('\n' if row[0]=='|' else '') for row in rows)
    wanted=host_text(raw.encode('utf8'),sys.platform=='win32')
    if observed!=wanted:
        at=next((i for i,(x,y) in enumerate(zip(observed,wanted)) if x!=y),min(len(observed),len(wanted)))
        raise AssertionError(('context differs at byte',at,observed[at:at+24],wanted[at:at+24]))
    # The catalog examples are built and executed below. A matching pair
    # of generated guides can still advertise a different program or answer.
    first=next(item for item in spec['examples'] if item['source'].startswith('@spec'))
    manual=(root/'GPT.md').read_text('utf8')
    assert '\n'.join(spec['semantics']) in raw,'context semantics'
    assert '\n'.join('- '+line for line in spec['semantics']) in manual,'guide semantics'
    section=manual.split('## First contract\n',1)[1].split('\n## ',1)[0]
    assert '\n'+first['source']+'\n' in raw,'first contract absent from context'
    assert '~~~gy\n'+first['source']+'\n~~~' in section,'first contract source'
    assert f"The executable prints {first['output']}." in section,'first contract output'

with TemporaryDirectory(prefix='spec-',dir=root/'build') as folder:
    work=Path(folder)
    repository=root.name=='native' and (root.parent/'.github/workflows/native-linux.yml').exists()
    if repository:
        assert (root.parent/'.github/workflows/native-linux.yml').is_file()
        front='> Run these commands from the native directory.\n\n'
        expected=front+(root/'GPT.md').read_text('utf8').replace('](docs/language.json)','](native/docs/language.json)')
        assert (root.parent/'GPT.md').read_text('utf8')==expected
    spec=json.loads((root/'docs/language.json').read_bytes())
    assert json.loads(invoke(cc,'spec','--json'))==spec
    version=invoke(cc,'--version')
    assert version.decode().strip()==spec['version']
    assert version==host_text((spec['version']+'\n').encode(),sys.platform=='win32'),'version line ending'
    caps=json.loads(invoke(cc,'capabilities','--json'))
    assert all(spec[k]==v for k,v in caps.items())
    assert set(caps)=={'version','targets','types','cli','limits','unsupported','machine'}
    help_text=invoke(cc,'--help')
    assert spec['version'].encode() in help_text
    assert ('|'.join(spec['targets'])).encode() in help_text
    check_help(spec,help_text)
    lib=json.loads(invoke(cc,'stdlib','--json'))
    assert lib['intrinsics']==spec['intrinsics']
    expected={p.stem:re.findall(r'^fn ([^\n{]+)',p.read_text('utf8'),re.M) for p in (root/'stdlib').glob('*.gy')}
    assert lib['files']==expected
    assert b'array_replace' in invoke(cc,'explain','array')
    guide=invoke(cc,'context','--budget','1000000')
    assert all(word in guide for word in (b'read_bytes',b'write_bytes_new',b'stdin_bytes()',b'write_bytes([]u8)',b'byte_slice',b'integerTable',
                                        b'mut vec[',b'bytes_text',b'eprint',b'exit(2)',b'max_instructions'))
    assert 'compactExamples' not in spec
    assert all(row.encode() in guide for row in spec['grammar']+spec['exportGrammar'])
    assert all(item.encode() in guide for item in spec['intrinsics'])
    messages=(root/'host/program.gya').read_text('utf8')
    check_context(spec,guide,messages)
    # Every topic must yield exactly one complete object and no trailing
    # padding, including message lengths that land on an alignment boundary.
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
        invoke(cc,'dev','check',src,'--json')
        invoke(cc,'dev','build',src,'-o',exe)
        result=invoke(exe,*item.get('args',[]),data=item.get('stdin','').encode())
        assert result.decode('utf8').replace('\r\n','\n').rstrip('\n')==item['output'],item
    checked=json.loads(invoke(sys.executable,'-I','-B','-S',root/'bootstrap/catalog.py','--check'))
    outputs=['host/linux.gya','host/windows.gya','host/program.gya','GPT.md',
             'docs/grammar.ebnf','docs/spec-lock.json','src/spec_values.gy',
             'verify_scalar.gy','recheck_scalar.gy','bootstrap/scalar_proof.py']
    if repository: outputs.append('../GPT.md')
    assert checked['ok'] and checked['version']==spec['version']
    assert sorted(checked['generated'])==sorted(outputs),checked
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
    # In a private source tree change a policy value and regenerate. Both
    # standalone commands and the optional projection must track this input.
    policy=spec['machine']['scalarChecks']
    policy['workUnits']+=1
    policy['readLimits']['reportBytes']+=1
    policy['observationReadLimits']['rowsBytes']+=1
    (work/'docs/language.json').write_text(json.dumps(spec),encoding='utf8')
    invoke(sys.executable,'-I','-B','-S',work/'bootstrap/catalog.py','--write')
    invoke(sys.executable,'-I','-B','-S',work/'bootstrap/catalog.py','--check')
    for name,symbol,n in [('src/spec_values.gy','SV_BUDGET',policy['workUnits']),
                          ('verify_scalar.gy','DEFAULT_WORK',policy['workUnits']),
                          ('recheck_scalar.gy','DEFAULT_WORK',policy['workUnits']),
                          ('recheck_scalar.gy','ROWS_LIMIT',policy['observationReadLimits']['rowsBytes']),
                          ('verify_scalar.gy','REPORT_LIMIT',policy['readLimits']['reportBytes']),
                          ('bootstrap/scalar_proof.py','JSON_LIMIT',policy['readLimits']['reportBytes'])]:
        assert f'{symbol} = {n}' in (work/name).read_text('utf8')
    print(json.dumps(dict(passed=count,driftBlocked=drift,examples=len(examples),bytesAt2000=used)))
