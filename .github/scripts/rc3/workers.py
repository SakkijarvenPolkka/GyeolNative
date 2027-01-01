"""Transport the unchanged test and the unchanged host observer through the dev CLI.
Ship the two raw wire formats, source/test digests and events. No synthesized workers.
"""
from pathlib import Path
import sys,os,runpy,hashlib,json,subprocess as sp,time,traceback
if not __debug__:raise RuntimeError('assertions required')
D=Path(__file__).resolve().parent
sys.path.insert(0,str(D))
from support import h,j,dump,free,win,host
engine='gyeol.exe' if win else 'gyeol-linux-x64'
def main(n,rc2,out,points,headroom):
    cc=(n/'build'/engine).resolve(strict=True)
    ref=(rc2/engine).resolve(strict=True)
    assert h(cc)==j(D/'tools.json')[engine]
    plan=j(D/'baseline.json')['hosts'][host]
    assert h(ref)==plan['serial']['compiler']
    files=j(D/'inputs.json')
    modules=['parallel_large.py','parallel_codegen_g07.py','parallel_observer_g07.py','variants.py']
    for name in modules:assert h(n/'tests'/name)==files['native/tests/'+name]
    os.chdir(n)
    out.mkdir(parents=True,exist_ok=False)
    root=out/'work'
    audit=dict(host=host,development=True,applicationCertified=False,sourceTests={m:h(n/'tests'/m)for m in modules},
               compiler=h(cc),independentSerial=h(ref),points=points,started=free(),commands=[],ok=False)
    def write():dump(out/'audit.json',audit)
    write()
    firsttime=time.perf_counter()
    entrypoint=n/'tests/parallel_large.py'
    sys.argv=[str(entrypoint),'--reference',str(ref),'--compiler',str(cc),'--out',str(root),'--functions',str(points)]
    sys.path.insert(0,str(entrypoint.parent))
    original=sp.Popen
    class Transport(original):
        def __init__(self,argv,*a,**kw):
            self.row=None
            if isinstance(argv,(list,tuple)):
                a0=list(map(os.fspath,argv))
                k=None
                if len(a0)>1 and a0[0]==str(ref) and a0[1]=='build':
                    kind='released'
                    k=0
                elif win and a0[:5]==[sys.executable,'-I','-B','-S','-c'] and len(a0)>7 and a0[6:8]==[str(cc),'build']:
                    kind='observed'
                    k=6
                elif not win and a0[:7]==['strace','-f','-q','-ttt','-e','trace=process','-o'] and a0[8:10]==[str(cc),'build']:
                    kind='observed'
                    k=8
                if k is not None:
                    state=free()
                    if win and (state['availableMiB']<headroom or state['commitMiB']<3400):
                        audit['stopped']=state
                        write()
                        raise RuntimeError('Stop before launch: host headroom')
                    if not win and state['MemAvailable']<max(headroom,200):
                        audit['stopped']=state;write()
                        raise RuntimeError('Stop before launch: host headroom')
                    if kind=='observed':
                        argv=[*argv[:k+1],'dev',*argv[k+1:]]
                    row=dict(type=kind,at=state,argv=[Path(argv[k]).name,*map(os.fspath,argv[k+1:])],
                             target=a0[a0.index('--target')+1],jobs=int(a0[a0.index('--jobs')+1]) if '--jobs'in a0 else 1)
                    audit['commands'].append(row)
                    write()
                    self.row=row
            super().__init__(argv,*a,**kw)
        def communicate(self,*a,**kw):
            outbuf,err=super().communicate(*a,**kw)
            if self.row is not None and not self.row.get('finished'):
                row=self.row
                row.update(finished=True,exit=self.returncode,raw=outbuf.decode('utf8','replace'),stderr=err.decode('utf8','replace'),after=free())
                write()
                if self.returncode==0 and not err:
                    if row['type']=='released':
                        assert outbuf.rstrip(b'\r\n')==b'{"ok":true}',outbuf
                    else:
                        accepted=b'{"ok":true,"certified":false,"mode":"development"}'
                        assert outbuf.rstrip(b'\r\n')==accepted,outbuf
                        serial=next(r for r in audit['commands']if r['type']=='released'and r['target']==row['target'])
                        old=serial['raw'].encode('utf8')
                        assert old==outbuf.replace(b',"certified":false,"mode":"development"',b'')
                        outbuf=old
                        row.update(legacy=old.decode(),validatedDevFields=True)
                        write()
            return outbuf,err
    sp.Popen=Transport
    try:
        try:runpy.run_path(str(entrypoint),run_name='__main__')
        except SystemExit as exc:
            if exc.code:raise
        report=j(root/'report.json')
        assert report['functions']==points and len(report['cases'])==8
        counts=[len(c['workers'])for c in report['cases']]
        assert counts==[0,4,6,8]*2,counts
        assert len(audit['commands'])==10 and all(r['exit']==0 for r in audit['commands'])
        if points==70000:
            assert report['source']==plan['serial']['source']
            for row in report['cases']:
                assert row['sha256']==plan['serial']['images'][row['target']]
                if row['target']==host:assert row['outputs']==plan['serial']['answers']
        assert sum(len(row.get('outputs',{}))for row in report['cases'])==16
        audit['ok']=True
    finally:
        sp.Popen=original
        audit.update(ended=free(),seconds=round(time.perf_counter()-firsttime,4))
        if (root/'report.json').is_file():
            data=j(root/'report.json')
            dump(out/'report.json',data)
            audit['workerStarts']=[len(row['workers'])for row in data['cases']]
            audit['images']={row['target']:row.get('sha256')for row in data['cases']}
            audit['executions']=sum(len(row.get('outputs',{})) for row in data['cases'])
            audit['imageBytesMatched']=sum('sha256'in row for row in data['cases'])
        for name in modules:assert h(n/'tests'/name)==files['native/tests/'+name]
        write()
        print('RESULT',host,audit['ok'],audit.get('workerStarts'),audit.get('executions'),audit['ended'],flush=True)
if __name__=='__main__':main(*(Path(x).resolve() for x in sys.argv[1:4]),int(sys.argv[4]),int(sys.argv[5]))
