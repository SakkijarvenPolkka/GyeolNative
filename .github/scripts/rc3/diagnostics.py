"""Replay successful diagnostic-mode checks in a second, independent CLI.
Imports no compiler code. It layers an output observer under development.py.
No output is synthesized for the original tests. Both stdout streams are logged.
"""
from pathlib import Path
import sys,os,subprocess as sp,hashlib,collections,json,runpy,shutil
if not __debug__:raise RuntimeError('assertions required')
location=Path(__file__).resolve()
d=location.parent
win=os.name=='nt'
host='windows-x64' if win else 'linux-x64'
name='gyeol.exe' if win else 'gyeol-linux-x64'
reference=d.parent/'rc2'/name
launcher=d/'development.py'
cc=d.parent/'project/native/build'/name
def sha(b):return hashlib.sha256(b).hexdigest()
def h(f):return sha(f.read_bytes())
def load(f):return json.loads(f.read_bytes())
def save(f,m):
    with f.open('xb')as out:out.write((json.dumps(m,ensure_ascii=True,sort_keys=True,indent=2)+'\n').encode())
def fixed():
    assert h(reference)==load(d/'issuers.json')[name]
    assert h(cc)==load(d/'tools.json')[name] and h(cc)!=h(reference)
def observer():
    fixed()
    folder=Path(sys.argv[2]).resolve()
    suite=sys.argv[4]
    assert sys.argv[3]=='paired' and (folder/'diagnoses').is_dir()
    log=folder/'diagnoses'/(suite+'.json')
    rows=[]
    original=sp.Popen
    class Inspect(original):
        def __init__(self,args,*a,**kw):
            self.inspect=False
            self.cwd_probe=Path(kw.get('cwd')or os.getcwd()).resolve()
            self.env_probe=kw.get('env')
            if isinstance(args,(list,tuple))and len(args)>1:
                v=list(args)
                if str(v[0])==sys.executable:
                    k=4 if v[1:4]==['-I','-B','-S']else 2 if v[1:2]==['-IBS']else None
                    if k and len(v)>k and str(v[k])==str(launcher):
                        args=[*v[:k],location,'--record',*v[k+1:]]
                if len(v)>2 and getattr(self,'_dev_verb',None) and os.fsdecode(v[1])=='dev':
                    executable=Path(os.fsdecode(v[0]))
                    if not executable.is_absolute():executable=self.cwd_probe/executable
                    self.engine_digest=h(executable)
                    self.inspect=True
                    self.invocation=[os.fsdecode(x) for x in v[2:]]
            super().__init__(args,*a,**kw)
        def communicate(self,*a,**kw):
            out,err=super().communicate(*a,**kw)
            if not self.inspect:return out,err
            self.inspect=False
            if self.returncode:return out,err
            raw=out.encode() if isinstance(out,str)else out
            err_bytes=err.encode()if isinstance(err,str)else err
            argv=self.invocation
            service=argv[0] in ('run','run-text','test')
            if not service and raw and raw.startswith(b'{"ok":true,"certified":false,"mode":"development"'):return out,err
            assert raw is not None and err_bytes is not None,argv[:1]
            assert service or (argv[0]in ('check','check-many')and '--fix-suggestions'in argv and '-o' not in argv),argv[:1]
            assert self.cwd_probe.is_relative_to(d.parent)
            data=a[0] if a else kw.get('input')
            with original([str(reference),*argv],cwd=self.cwd_probe,env=self.env_probe,stdin=sp.PIPE if data is not None else sp.DEVNULL,
                          stdout=sp.PIPE,stderr=sp.PIPE)as p:
                previous,olderr=p.communicate(input=data,timeout=60)
                assert not p.returncode
            assert raw==previous and olderr==err_bytes,(argv[0],sha(raw),sha(previous),sha(err_bytes),sha(olderr))
            if not service:assert not olderr and json.loads(raw)=={'ok':True,'diagnostics':[]}
            rows.append(dict(operation=argv[0],flags=[k for k in argv if k.startswith('--')],argvSha256=sha(json.dumps(argv).encode()),
                kind='program' if service else'diagnostic',compilerSha256=self.engine_digest,
                earlier=previous.hex(),development=raw.hex(),releaseSha256=sha(previous),devSha256=sha(raw),
                earlierStderr=olderr.hex(),developmentStderr=err_bytes.hex(),exit=[p.returncode,self.returncode]))
            return out,err
    sp.Popen=Inspect
    sys.argv=[str(launcher),*sys.argv[2:]]
    try:runpy.run_path(str(launcher),run_name='__main__')
    finally:
        sp.Popen=original
        save(log,rows)
def check_defaults(folder):
    tool=d.parent/host
    assert h(tool/name)==h(cc)
    case=folder/'project-check';case.mkdir()
    sample=d.parent/'project/native/examples/certified-bill'
    for file in ['bill.gy','gyeol.policy.json']:shutil.copyfile(sample/file,case/file)
    cases=[(['check','bill.gy','--json','--fix-suggestions'],'unsupported_argument'),
           (['build','bill.gy','-o','bill.exe','--fix-suggestions'],'unsupported_argument'),
           (['check-many','bill.gy','--json','--fix-suggestions'],'unsupported_profile'),
           (['build-many','bill.gy','-o','bill.exe'],'unsupported_profile'),
           (['run','bill.gy'],'unsupported_profile'),(['test','bill.gy'],'unsupported_profile'),
           (['run-text','bill.gy'],'unsupported_profile')]
    before={f.name:h(f)for f in case.iterdir()}
    results=[]
    for argv,reason in cases:
        env={'PATH':''}
        if win:env.update(SystemRoot=os.environ['SystemRoot'],WINDIR=os.environ['WINDIR'])
        p=sp.run([tool/name,*argv],cwd=case,env=env,capture_output=True,stdin=sp.DEVNULL,timeout=60)
        raw=p.stdout
        assert before=={f.name:h(f)for f in case.iterdir()}
        assert not p.stderr and p.returncode!=0,(argv,p.returncode,raw[:154])
        obj=json.loads(raw)
        fallback=None
        if not win and argv[0] in ('run','run-text','test'):
            # RC2 Linux has no native run/test commands. Its option parser
            # must give the exact same S500 reply as the public CLI.
            reference_run=sp.run([reference,*argv],cwd=case,env=env,capture_output=True,stdin=sp.DEVNULL,timeout=60)
            assert before=={f.name:h(f)for f in case.iterdir()}
            assert reference_run.returncode==p.returncode==1 and not reference_run.stderr and reference_run.stdout==raw
            assert obj==dict(ok=False,code='S500',message='Invalid command or arguments.',usage='Run gyeol --help for commands and options.')
            fallback=reference_run.stdout.decode()
            reason='S500'
        else:
            assert p.returncode==2 and obj['ok']is False and obj['certified']is False and obj['reason']==reason,(argv,obj)
        results.append(dict(argv=argv,exit=p.returncode,reason=reason,stdout=raw.decode(),sha256=sha(raw),unchanged=True,
                            origin='host'if fallback else'broker',released=fallback))
    return results
def main():
    root=cc.parent.parent
    folder=d.parent/'diagnostics'
    fixed()
    pinned=load(d/'baseline.json')['hosts'][host]
    for key in ('traces','logs','diagnoses','tmp'):(folder/key).mkdir(parents=True,exist_ok=False)
    env=dict(os.environ)
    for key in ['TMP','TEMP','TMPDIR']:env[key]=str(folder/'tmp')
    targets=load(d/'unextended.json')[host]
    assert load(d/'tools.json')[name]==h(cc)
    cases=[s for s in load(d/'order.json')[host] if s in targets['counts']]
    assert set(cases)==set(targets['counts'])
    rows={}
    observed=[]
    for label in cases:
        path,*args=pinned['plan'][label]
        assert h(root/path)==load(d/'inputs.json')['native/'+path]
        cmd=[sys.executable,'-IBS',location,'--record',folder,'paired',label,root/path,root,*args]
        p=sp.run(cmd,cwd=root,env=env,capture_output=True,timeout=300)
        for key,txt in [('err',p.stderr),('out',p.stdout)]:(folder/'logs'/(label+'.'+key)).write_bytes(txt)
        assert not p.returncode and not p.stderr,(label,p.returncode,p.stderr[-400:])
        doc=json.loads(p.stdout.splitlines()[-1]);passed=doc.get('passed',doc.get('historyChecks'))
        assert passed==pinned['rc2']['suites'][label]
        incoming=list((folder/'traces').glob(label+'-sub*.json'))+[folder/'traces'/(label+'.json')]
        counts=collections.Counter()
        for t in incoming:
            data=load(t)
            assert data['mode']=='paired'and data['engine']==h(cc)and not data['invalidSuccess']
            assert data['runner']==h(launcher)and data['test']in load(d/'inputs.json').values()
            pairs=load(folder/'diagnoses'/t.name)
            successes=data['returnCodes'].get('0',0)
            assert successes==data['observations']+len(pairs)
            assert data['projected']==data['observations']
            counts.update(success=successes,fields=data['projected'],diagnostics=sum(e['kind']=='diagnostic'for e in pairs),
                          programs=sum(e['kind']=='program'for e in pairs))
            assert all(e['compilerSha256'] in data['engines'] for e in pairs)
            observed.extend(dict(pair,suite=label)for pair in pairs)
        assert counts['diagnostics']+counts['programs']==targets['counts'][label]
        rows[label]=dict(counts,passed=passed)
        print('OBSERVED',label,rows[label],flush=True)
    assert observed and all(e['earlier']==e['development']for e in observed)
    denied=check_defaults(folder)
    fixed()
    report=dict(host=host,tests=rows,ordinaryRefusals=denied,pairs=observed,ok=True,
             issuer=h(reference),compiler=h(cc),runner=h(launcher),observer=h(location))
    save(folder/'report.json',report)
    print('UNCHANGED DIAGNOSTICS AND PROGRAM OUTPUT',host,len(observed),'DEFAULT REFUSALS',len(denied),flush=True)
if __name__=='__main__':
    if sys.argv[1:2]==['--record']:observer()
    else:main()
