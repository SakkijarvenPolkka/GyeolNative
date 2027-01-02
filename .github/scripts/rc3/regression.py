"""Drive the untouched tests/run.py with a subprocess launcher for explicit development."""
from pathlib import Path
import sys,os,json,runpy,time,subprocess as sp,hashlib,ctypes,traceback,shutil
if not __debug__:raise RuntimeError('assertions required')
D=Path(__file__).resolve().parent
host='windows-x64' if os.name=='nt' else 'linux-x64'
tag=sys.argv[1]
mode=sys.argv[2]
assert tag.replace('-','').isalnum() and mode in ['paired','raw']
def j(p):return json.loads(p.read_bytes())
def h(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(p,v):p.write_bytes((json.dumps(v,ensure_ascii=True,sort_keys=True,indent=2)+'\n').encode())
def free():
    if os.name=='nt':
        s=(ctypes.c_uint64*8)();s[0]=64
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(s):raise OSError
        return [s[2]>>20,s[4]>>20,shutil.disk_usage(D).free>>20]
    meta=Path('/proc/meminfo').read_text()
    return [int(meta.split('MemAvailable:')[1].split()[0])>>10,0,shutil.disk_usage('/tmp').free>>20]
def safe(r):return (r[0]>=1450 and r[1]>=2400 and r[2]>=3900)if os.name=='nt'else (r[0]>=102 and r[2]>=72)
run=D/tag
run.mkdir(exist_ok=False)
project=D.parent/'project'
root=project/'native'
(run/'traces').mkdir();(run/'logs').mkdir();(run/'tmp').mkdir()
for var in ('TEMP','TMP','TMPDIR'):os.environ[var]=str(run/'tmp')
def fixed():
    for name,value in j(D/'inputs.json').items():assert h(project/name)==value,name
    for name,value in j(D/'tools.json').items():assert h(root/'build'/name)==value,name
fixed()
baseline=j(D/'baseline.json')['hosts'][host]
plan=baseline['plan']
order=list(baseline['rc2']['suites'])
# Recover the authoritative execution order using suite_order; the values stay CI-pinned.
order=j(D/'order.json')[host]
assert set(order)==set(plan) and len(order)==len(plan)
script=root/'tests/run.py'
os.chdir(root)
orig=sp.run
picks=sys.argv[3:]
assert all(k in plan for k in picks)
def log(what):
    with (run/'timeline.jsonl').open('ab')as f:f.write((json.dumps(what,ensure_ascii=True,sort_keys=True)+'\n').encode())
total=[];entered=[];started=time.monotonic()
def step(name,opts,runopts):
    assert name in plan
    args=[str(k)for k in opts]
    assert args==plan[name][1:],(name,args,plan[name])
    argv=[sys.executable,'-I','-B','-S',D/'development.py',run,mode,name,root/plan[name][0],root,*args]
    index=len(entered)+1;entered.append(name)
    state=free();t=time.monotonic()
    log(dict(suite=name,index=index,event='start',free=state))
    if not safe(state):raise SystemExit('insufficient headroom at '+name+': '+str(state))
    try:
        p=orig(argv,**runopts)
        (run/'logs'/(name+'.out')).write_bytes(p.stdout)
        (run/'logs'/(name+'.err')).write_bytes(p.stderr)
        passed=None
        try:
            r=json.loads(p.stdout.splitlines()[-1])
            passed=r.get('passed',r.get('historyChecks'))
        except (ValueError,AttributeError,IndexError):pass
        trace=run/'traces'/(name+'.json')
        item=dict(index=index,suite=name,event='end',exit=p.returncode,seconds=round(time.monotonic()-t,4),
                  stdoutBytes=len(p.stdout),stderrBytes=len(p.stderr),stdoutSha256=hashlib.sha256(p.stdout).hexdigest(),
                  stderrSha256=hashlib.sha256(p.stderr).hexdigest(),free=free(),passed=passed,
                  trace=h(trace) if trace.exists()else None)
        log(item)
        total.append(item)
        if p.returncode or p.stderr or (index%12)==0 or len(picks)>0:
            print('STAGE',index,name,p.returncode,len(p.stderr),passed,item['seconds'],item['free'][0],file=sys.stderr,flush=True)
        return p
    except sp.TimeoutExpired:
        log(dict(index=index,suite=name,event='timeout'));raise
def launch(args,*extra,**options):
    if isinstance(args,(list,tuple))and len(args)>=5 and args[0]==sys.executable and list(args[1:4])==['-I','-B','-S']:
        name=order[len(entered)]
        assert Path(args[4])==root/plan[name][0] and not extra
        return step(name,args[5:],options)
    return orig(args,*extra,**options)
code=None
print('BEGIN',host,tag,mode,free(),file=sys.stderr,flush=True)
try:
    if not picks:
        sp.run=launch;sys.argv=[str(script)]
        sys.path.insert(0,str(script.parent))
        with (run/'suite.jsonl').open('x',encoding='utf8',newline='\n')as output:
            old=sys.stdout
            try:
                sys.stdout=output
                try:runpy.run_path(str(script),run_name='__main__')
                except SystemExit as ex:code=ex.code
            finally:sys.stdout=old
        summary=json.loads((run/'suite.jsonl').read_bytes().splitlines()[-1])
        assert entered==order and code==int(bool(summary['failed']))
    else:
        summary={'suites':{},'failed':[],'separate':[]}
        for name in picks:
            p=step(name,plan[name][1:],dict(cwd=root,capture_output=True,timeout=300))
            if p.returncode or p.stderr:summary['failed'].append(name);continue
            r=json.loads(p.stdout.splitlines()[-1])
            if name=='isolated':summary['separate'].append(name);continue
            v=r.get('passed',r.get('historyChecks'))
            assert type(v)==int and v>0
            summary['suites'][name]=v
        code=int(bool(summary['failed']))
        summary.update(ok=code==0,checks=sum(summary['suites'].values()))
    fixed()
    dump(run/'summary.json',summary)
    if not picks:
        profile=root.parent/'.github/scripts/rc2_cli.py'
        assert h(profile)==j(D/'inputs.json')['.github/scripts/rc2_cli.py']
        state=free()
        if safe(state):
            params=[sys.executable,'-I','-B','-S',D/'development.py',run,mode,'cli-146',profile,root,'--native',root,'--report',run/'cli.json']
            cli=orig(params,cwd=root,capture_output=True,timeout=300)
            (run/'logs/cli-146.out').write_bytes(cli.stdout)
            (run/'logs/cli-146.err').write_bytes(cli.stderr)
            print('CLI',cli.returncode,cli.stdout[-230:],cli.stderr[-190:],flush=True)
            if not cli.returncode and not cli.stderr:
                cliresult=j(run/'cli.json')
                assert cliresult['ok'] and cliresult['commands']==sum(len(c['commands'])for c in cliresult['cases'])==146
        fixed()
    print('RESULT',host,tag,len(summary['suites']),summary['checks'],summary['failed'],summary['separate'],round(time.monotonic()-started,2),flush=True)
finally:
    sp.run=orig
    dump(run/'session.json',dict(host=host,tag=tag,mode=mode,started=entered,completed=len(total),exit=code,seconds=round(time.monotonic()-started,4),end=free()))

if code:raise SystemExit(code)
