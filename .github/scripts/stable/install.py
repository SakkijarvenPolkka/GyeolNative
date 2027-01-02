"""Consume exactly one verified kit in an empty, non-ASCII path."""
from pathlib import Path
import hashlib,json,os,subprocess as sp,sys,time,zipfile,stat
host='win64' if os.name=='nt' else 'linux-x64'
tool='gyeol.exe' if os.name=='nt' else 'gyeol-linux-x64'
image='bill.exe' if os.name=='nt' else 'bill'
pin='cb15d7906581421d99e7d29471679c789c05b869b88f09bbb309cd5f63c0037b'
def digest(raw):return hashlib.sha256(raw).hexdigest()
def run(zipname,expected,folder,level):
    assert __debug__ and level in ('smoke','cert','all')
    assert zipname.name.endswith('-'+host+'-offline.zip') and digest(zipname.read_bytes())==expected
    folder.mkdir(exist_ok=False)
    stage=folder/'설치 시험'
    log=dict(archive=zipname.name,sha256=expected,host=host,level=level,commands=[])
    def save(): (folder/'kit.json').write_bytes((json.dumps(log,sort_keys=True,indent=2,ensure_ascii=False)+'\n').encode())
    save()
    with zipfile.ZipFile(zipname) as archive:
        sha={}
        for info in archive.infolist():
            name=info.filename.removeprefix(zipname.stem+'/')
            assert name!=info.filename and not any(p in ('','.','..') for p in name.split('/'))
            assert not set(':\\\0')&set(name) and not info.is_dir() and stat.S_ISREG(info.external_attr>>16)
            assert (stage/name).resolve().is_relative_to(stage.resolve())
            file=stage/name
            file.parent.mkdir(parents=True,exist_ok=True)
            data=archive.read(info)
            with file.open('xb') as f:f.write(data)
            if os.name!='nt':file.chmod(0o755 if name.endswith('-linux-x64') else 0o644)
            if name!='SHA256SUMS':sha[name]=digest(data)
        assert (stage/'SHA256SUMS').read_bytes()==''.join(h+'  '+k+'\n' for k,h in sorted(sha.items())).encode()
    n=stage/'native'
    demo=n/'examples/certified-bill'
    assert pin==digest((demo/'gyeol.policy.json').read_bytes())
    assert not (stage/'approved-tools').exists()
    guide=(stage/'README.md').read_text('utf8').splitlines()
    log['contents']=len(sha)+1
    log['compiler']=digest((n/'build'/tool).read_bytes())
    log['guideHash']=digest((stage/'README.md').read_bytes())
    py=[sys.executable,'-I','-B','-S']
    def step(label,args,cwd=n,check=0,documented=False):
        cmd=list(map(str,args))
        if documented:
            display=('py -3' if os.name=='nt' else 'python3')+' '+' '.join(cmd[1:]) if cmd[0]==sys.executable else ' '.join(cmd)
            assert display in guide,display
        start=time.monotonic()
        # Windows CreateProcess otherwise resolves a relative program from the harness cwd.
        program=str((cwd/cmd[0]).resolve(strict=True)) if os.name=='nt' else None
        child=sp.run(cmd,executable=program,cwd=cwd,input=b'',capture_output=True,timeout=10800)
        for ext,content in [('out',child.stdout),('err',child.stderr)]:
            (folder/(label+'.'+ext)).write_bytes(content)
        log['commands'].append(dict(name=label,exit=child.returncode,seconds=round(time.monotonic()-start,3),
                       stdout=digest(child.stdout),stderr=digest(child.stderr),argv=['python',*cmd[1:]] if cmd[0]==sys.executable else cmd))
        save()
        print('KIT',label,child.returncode,log['commands'][-1]['seconds'],flush=True)
        assert child.returncode==check and not child.stderr,(label,child.returncode,child.stdout[-700:],child.stderr[-470:])
        return child.stdout
    if level!='all': subset=['--suite','spec','--suite','preview_cli_evidence']
    else: subset=[]
    command=[*py,'tests/run.py','--mode','dev',*subset]
    plan=json.loads(step('plan',command+['--list']))
    rows=[json.loads(line) for line in step('dev',command,documented=not subset).splitlines()]
    assert [r['suite'] for r in rows[:-1]]==list(plan['plan'])
    assert rows[-1]['ok'] and not rows[-1]['failed'] and rows[-1]['partial']==bool(subset)
    log['dev']=rows[-1]
    bare=n/'build'/tool
    r=json.loads(step('unissued',[bare,'build','bill.gy','-o',image],demo,2))
    assert r['certified'] is False and r['reason']=='certifier_unavailable' and not (demo/image).exists(),r
    issue=step('issue',[*py,'bootstrap/certify.py','--compiler','build/'+tool,'--policy','examples/certified-bill/gyeol.policy.json',
          '--approve-sha256',pin,'--out','../approved-tools'],documented=True)
    assert json.loads(issue)['policySha256']==pin
    if level!='smoke':
        result=json.loads(step('certified',[*py,'tests/run.py','--mode','certified','--tools','../approved-tools',
              '--out','../certification-evidence'],documented=True))
        assert result['ok'] and result['mode']=='certified'
        log['certified']=result
    app='../../../approved-tools/'+tool
    if os.name=='nt':app=app.replace('/','\\')
    for mode in ('build','verify'):
        proof=json.loads(step(mode,[app,mode,'bill.gy','-o',image],demo,documented=True))
        assert proof['ok'] is True and proof['certified'] is True,proof
        log[mode]=proof
    val=step('run',[('.\\' if os.name=='nt' else './')+image,27,4],demo,documented=True)
    assert int(val.strip())==500+27*17-4
    log['value']=int(val.strip())
    log['image']=digest((demo/image).read_bytes())
    log['passed']=True
    save()
if __name__=='__main__':run(Path(sys.argv[1]),sys.argv[2],Path(sys.argv[3]),sys.argv[4])
