"""External dev-mode launch transport. No test or source is patched on disk.
Run Python -IBS. Raw mode preserves all output. Paired mode logs both wire forms.
"""
from pathlib import Path
import re,sys,os,subprocess as sp,json,hashlib,runpy,time,collections
if not __debug__:raise RuntimeError('assertions required')
adapter=Path(__file__).resolve()
root=Path(sys.argv[5]).resolve()
host='windows-x64'if os.name=='nt'else 'linux-x64'
folder=Path(sys.argv[1]).resolve()
mode=sys.argv[2]
assert mode in ('raw','paired')
suite=sys.argv[3]
script=Path(sys.argv[4]).resolve(strict=True)
def copy_of_known_script(path):
    if path.parent.name not in ('tests','bootstrap','bench') or not path.is_relative_to(root/'build'):
        return False
    canonical=root/path.parent.name/path.name
    return canonical.is_file() and path.read_bytes()==canonical.read_bytes()
assert script.suffix=='.py' and (copy_of_known_script(script) or script==root/'project.py' or script==root.parent/'.github/scripts/rc2_cli.py' or script.parent in (root/'tests',root/'bench',root/'bootstrap'))
trace=folder/'traces'/(suite+'.json')
assert not trace.exists()
tool=root/'build'/('gyeol.exe' if os.name=='nt' else 'gyeol-linux-x64')
def sh(b):return hashlib.sha256(b).hexdigest()
engine=sh(tool.read_bytes())
pins=adapter.parent/'tools.json'
if not pins.exists():pins=folder/'tools.json'
assert engine==json.loads(pins.read_bytes())[tool.name]
verbs={'check','check-many','build','build-many','proof','object','header','test','run','run-text'}
orig=sp.Popen
cache={}
known=set()
def engine_at(p,base):
    p=Path(os.fsdecode(p))
    if not p.is_absolute():p=Path(base or Path.cwd())/p
    try:
        st=p.stat()
        key=(str(p),st.st_size,st.st_mtime_ns)
        if key in cache:return cache[key]
        if st.st_size<300000 or st.st_size>20000000:return False
        b=p.read_bytes()
        if not (b[:2]==b'MZ' or b[:4]==b'\x7fELF'):return False
        ok=(b'certifier_unavailable' in b and b'development' in b and b'certified' in b)
        if ok:known.add(sh(b))
        cache[key]=ok
        return ok
    except (OSError,ValueError):return False
assert engine_at(tool,root)
counts=collections.Counter()
explicit_calls=collections.Counter()
rcs=collections.Counter()
records={}
shell=[];subs=[]
changed=0
seen=0
wrong=0
class ExplicitDevelopment(orig):
    def __init__(self,args,*a,**kw):
        self._dev_verb=None
        self._dev_explicit=False
        self._dev_mapped=False
        if isinstance(args,(list,tuple)) and len(args)>1 and isinstance(args[0],(str,bytes,os.PathLike)):
            v=list(args)
            if str(args[0])==sys.executable:
                k=4 if v[1:4]==['-I','-B','-S'] else 2 if v[1:2]==['-IBS'] else None
                if k is not None and len(v)>k and str(v[k]).endswith('.py'):
                    sub=Path(v[k])
                    if not sub.is_absolute():sub=Path(kw.get('cwd') or Path.cwd())/sub
                    sub=sub.resolve()
                    if sub.is_relative_to(root) and sub!=adapter:
                        is_tool=copy_of_known_script(sub) or sub==root/'project.py' or sub.parent in (root/'tests',root/'bootstrap',root/'bench')
                        if is_tool and sub.name not in ('catalog.py',):
                            if sub==root/'project.py' and '--dev' not in v[k+1:]:
                                v.insert(k+1,'--dev')
                            token=f'{suite}-sub{os.urandom(10).hex()}'
                            subs.append(dict(id=token,file=sub.relative_to(root).as_posix(),sha256=sh(sub.read_bytes())))
                            args=[*v[:k],adapter,folder,mode,token,sub,root,*v[k+1:]]
            if os.name=='nt' and script.name=='isolated.py' and Path(args[0]).name.lower()=='powershell.exe' and v[1:5]==['-NoProfile','-NoLogo','-NonInteractive','-Command']:
                # Preserve the three PowerShell programs and every assertion;
                # insert only a literal dev at each compiler argument boundary.
                raw=v[5]
                cli=r"(Invoke-GyeolChecked\s+'\.\\[^']+\.exe'\s+@\()(?='(?:check|build|test|run|run-text|object|proof|header)')"
                updated,count=re.subn(cli,lambda m:m[0]+"'dev',",raw)
                direct=r'(&\s+\.\\[A-Za-z0-9_-]+\.exe\s+)(?=(?:check|build|test|run|run-text|object|proof|header)\s)'
                updated,direct_count=re.subn(direct,lambda m:m[0]+"dev ",updated)
                assert updated.replace("@('dev',","@(").replace(".exe dev ",".exe ")==raw
                shell.append(dict(before=sh(raw.encode()),after=sh(updated.encode()),forwarded=count+direct_count,
                                  additions=[line for line in updated.splitlines() if line not in raw.splitlines()]))
                args=v[:5]+[updated]
        if isinstance(args,(list,tuple)) and len(args)>=2:
            # Parallel tests use either the original Windows job or strace.
            # Keep the OS observer, its command and all reporting intact.
            k=0
            if args[:5]==[sys.executable,'-I','-B','-S','-c']:k=6
            if args[:7]==['strace','-f','-q','-ttt','-e','trace=process','-o']:k=8
            if args[0]=='strace' and '--' in args:k=list(args).index('--')+1
            explicit=len(args)>k+2 and args[k+1]=='dev'
            at=k+1+int(explicit)
            if len(args)>at and isinstance(args[at],(str,bytes)) and os.fsdecode(args[at]) in verbs and engine_at(args[k],kw.get('cwd')):
                self._dev_verb=os.fsdecode(args[at])
                self._dev_explicit=explicit
                if explicit:explicit_calls[self._dev_verb]+=1
                else:args=[*args[:at],'dev',*args[at:]]
                counts[self._dev_verb]+=1
        super().__init__(args,*a,**kw)
    def communicate(self,*a,**kw):
        out,err=super().communicate(*a,**kw)
        if not self._dev_verb or self._dev_mapped:return out,err
        self._dev_mapped=True
        # Validate and record both wire forms even for a migrated helper
        # imported by a legacy caller. Only an injected dev needs a legacy reply.
        projected=transport(self._dev_verb, self.returncode, out, err)
        return (out,err) if self._dev_explicit else projected

def transport(verb, status, out, err):
    global changed,seen,wrong
    rcs[str(status)]+=1
    if status or err or not out or verb in ('test','run','run-text'):return out,err
    data=out if isinstance(out,bytes)else out.encode()
    marker=b'{"ok":true,"certified":false,"mode":"development"'
    if not data.startswith(marker):
        if not (verb in ('check','check-many') and json.loads(data)=={'ok':True,'diagnostics':[]}):wrong+=1
        return out,err
    seen+=1
    # This is an exact two-field transport extension; no semantic, error,
    # numerical or timing fields may be replaced, omitted or invented.
    candidate=b'{"ok":true'+data[len(marker):]
    obj=json.loads(data);legacy=json.loads(candidate)
    assert obj['certified'] is False and obj['mode']=='development' and obj['ok'] is True
    assert set(obj)==set(legacy)|{'certified','mode'} and len(obj)==len(legacy)+2
    assert {**legacy,'certified':False,'mode':'development'}==obj
    assert data==marker+candidate[len(b'{"ok":true'):]
    key=sh(data)
    if key not in records:
        records[key]=dict(count=0,dev=data.decode('utf8'),legacy=candidate.decode('utf8'),legacySha256=sh(candidate))
    records[key]['count']+=1
    if mode=='paired':
        changed+=1
        return (candidate if isinstance(out,bytes)else candidate.decode('utf8')),err
    return out,err
sp.Popen=ExplicitDevelopment
sys.argv=[str(script),*sys.argv[6:]]
sys.path.insert(0,str(script.parent))
# Direct Windows jobs bypass subprocess.Popen. Preserve the original suspended
# launch, stream handles, process identity checks, limits, timestamps and exit
# codes. Only the compiler verb and the same verified response pair differ.
if os.name=='nt' and script.name in ('build_integrity.py','parallel_scale.py','parallel_windows.py','parallel_windows_cache.py'):
    import _winapi
    import parallel_tree as jobs
    suspend=jobs._suspended
    class Reply:
        def __init__(self,stream,handle,verb):
            self.stream,self.handle,self.verb=stream,handle,verb
        def __getattr__(self,name):
            return getattr(self.stream,name)
        def read(self):
            raw=self.stream.read()
            status=_winapi.GetExitCodeProcess(self.handle)
            return transport(self.verb,status,raw,b'')[0]
    def launch(stack,job,argv,where,mask):
        if len(argv)<2 or argv[1] not in verbs or not engine_at(argv[0],where):
            return suspend(stack,job,argv,where,mask)
        proc,th,pid,streams=suspend(stack,job,[argv[0],'dev',*argv[1:]],where,mask)
        counts[argv[1]]+=1
        streams[1]=Reply(streams[1],proc,argv[1])
        return proc,th,pid,streams
    jobs._suspended=launch
try:runpy.run_path(str(script),run_name='__main__')
finally:
    sp.Popen=orig
    obj=dict(host=host,suite=suite,runner=sh(adapter.read_bytes()),test=sh(script.read_bytes()),mode=mode,engine=engine,
             engines=sorted(known),devCalls=dict(counts),returnCodes=dict(rcs),observations=seen,projected=changed,
             invalidSuccess=wrong,pairs=records,shell=shell,subscripts=subs)
    if explicit_calls:obj['explicitDevCalls']=dict(explicit_calls)
    with trace.open('xb')as f:f.write((json.dumps(obj,ensure_ascii=True,sort_keys=True)+'\n').encode())
    assert not wrong and (changed==0 if mode=='raw' else changed==seen)
