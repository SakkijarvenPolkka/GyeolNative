"""Optional offline project transactions over the native compiler's typed index."""
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory,TemporaryFile
from threading import Thread
from time import perf_counter_ns,time_ns
import argparse,json,os,stat,subprocess,sys,uuid

ROOT=Path(__file__).resolve().parent
WIN=sys.platform=='win32'
CC=ROOT/'build'/('gyeol.exe' if WIN else 'gyeol-linux-x64')
ENV={'PATH':''}
if WIN: ENV.update({k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ})
CAP=4<<20
class Problem(Exception): pass
def ensure(ok,message):
    if not ok: raise Problem(message)
def digest(data): return sha256(data).hexdigest()
def encode(data): return (json.dumps(data,ensure_ascii=False,separators=(',',':'))+'\n').encode()
def plain(path):
    meta=path.lstat()
    ensure(not stat.S_ISLNK(meta.st_mode) and not getattr(meta,'st_file_attributes',0)&1024,
           'link or reparse point refused')
    return meta
def read(path,limit=CAP):
    meta=plain(path)
    ensure(stat.S_ISREG(meta.st_mode) and meta.st_size<=limit,'expected a bounded regular file')
    with path.open('rb') as f: data=f.read(limit+1)
    ensure(len(data)<=limit,'file grew past limit')
    return data
def filename(root,name):
    ensure(type(name) is str and name.endswith('.gy') and '\\' not in name and ':' not in name,'bad source name')
    path=root
    for part in name.split('/'):
        ensure(part and not part.startswith('.') and not part.endswith((' ','.')),'bad source component')
        path=path/part
        plain(path)
    ensure(path.resolve().is_relative_to(root),'source escaped project')
    return path
def snapshot(path):
    manifest=read(path,1<<20)
    cfg=json.loads(manifest.decode('utf-8-sig'))
    ensure(isinstance(cfg,dict) and cfg.get('schema')==1,'expected project schema 1')
    names=cfg['sources']
    ensure(isinstance(names,list) and names,'expected at least one source')
    units={}; size=0; seen=set()
    for name in names:
        p=filename(path.parent,name)
        ensure(p.resolve() not in seen,'duplicate source')
        seen.add(p.resolve()); units[name]=read(p)
        size+=len(units[name])
    ensure(size<=CAP,'combined sources exceed 4 MiB')
    cases=cfg.get('tests',[])
    ensure(isinstance(cases,list) and len(cases)<=256,'expected up to 256 tests')
    labels=set()
    for t in cases:
        ensure(isinstance(t,dict) and isinstance(t.get('name'),str) and t['name'] and t['name'] not in labels,'test names must be unique')
        labels.add(t['name'])
        ensure(isinstance(t.get('stdout'),str) and isinstance(t.get('stdin',''),str),'test text must be UTF-8')
        argv=t.get('args',[])
        ensure(isinstance(argv,list) and len(argv)<=64 and all(type(v) in (str,int) and '\0' not in str(v) for v in argv),'bad test arguments')
        ensure(type(t.get('timeoutMs',5000)) is int and 1<=t.get('timeoutMs',5000)<=60000,'bad timeout')
    return manifest,cfg,units
def revision(manifest,units):
    # Include file order, file names, tests, intent and constraints.
    return digest(encode([digest(manifest),[[k,digest(v)] for k,v in units.items()]]))
def compiler(work,*args):
    prefix=['dev'] if args[0] in {'check','check-many','build','build-many'} else []
    p=subprocess.run([CC,*prefix,*args],cwd=work,env=ENV,input=b'',capture_output=True,timeout=60)
    ensure(p.returncode in (0,1) and not p.stderr,'unexpected native compiler failure')
    out=json.loads(p.stdout)
    ensure(out.get('ok')==(p.returncode==0),'malformed compiler status')
    return out
def stage(work,units):
    paths=[]
    for i,data in enumerate(units.values()):
        path=work/('unit-%d.gy'%i)
        with path.open('xb') as f: f.write(data)
        paths.append(path)
    return paths
def check(work,paths):
    return compiler(work,'check-many' if len(paths)>1 else 'check',*paths,'--json','--fix-suggestions')
def query(work,paths,selector):
    ensure(selector,'use --function with a name or @id')
    data=compiler(work,'query',*paths,'--function',selector)
    ensure(data['ok'],'query failed '+str(data.get('code')))
    return data

def execute(exe,folder,case):
    # A watchdog and output cap for trusted local fixtures. No OS sandbox.
    folder.mkdir(); limit=1<<20
    raw={}; flags=set()
    with TemporaryFile(dir=folder) as src:
        src.write(case.get('stdin','').encode()); src.seek(0)
        start=perf_counter_ns()
        with subprocess.Popen([exe,*map(str,case.get('args',[]))],cwd=folder,env=ENV,stdin=src,
                              stdout=subprocess.PIPE,stderr=subprocess.PIPE) as p:
            def consume(key,stream):
                buf=stream.read(limit+1)
                if len(buf)>limit:
                    flags.add('outputLimit')
                    p.kill()
                raw[key]=buf[:limit]
            readers=[Thread(target=consume,args=(k,getattr(p,k))) for k in ('stdout','stderr')]
            for thread in readers: thread.start()
            try: p.wait(timeout=case.get('timeoutMs',5000)/1000)
            except subprocess.TimeoutExpired:
                flags.add('timeout')
                p.kill(); p.wait()
            for thread in readers: thread.join()
            elapsed=perf_counter_ns()-start
    out=raw['stdout'].replace(b'\r\n',b'\n')
    want=case['stdout'].replace('\r\n','\n').encode()
    ok=not flags and p.returncode==0 and not raw['stderr'] and out==want
    row={'name':case['name'],'ok':ok,'exit':p.returncode,'observedNs':elapsed,
         'stdoutSha256':digest(out),'stderrSha256':digest(raw['stderr'])}
    if not ok:
        row.update(reason=sorted(flags) or ['outputOrExit'],args=case.get('args',[]),
                   expected=want[:2048].decode('utf8','replace'),actual=out[:2048].decode('utf8','replace'),
                   stderr=raw['stderr'][:2048].decode('utf8','replace'))
    return row

def validate(work,paths,tests):
    out=work/('app.exe' if WIN else 'app')
    cmd=['build',paths[0],'-o',out] if len(paths)==1 else ['build-many','-o',out,*paths]
    start=perf_counter_ns()
    info=compiler(work,*cmd)
    duration=perf_counter_ns()-start
    if not info['ok']: return dict(ok=False,buildNs=duration,compiler=info,tests=[])
    image=out.read_bytes()
    rows=[execute(out,work/('test-%d'%i),t) for i,t in enumerate(tests)]
    passed=bool(rows) and all(r['ok'] for r in rows)
    result=dict(ok=passed,buildNs=duration,image=digest(image),bytes=len(image),tests=rows,verified=passed)
    if not rows: result['reason']='noTests'
    return result

def comparison(old,new):
    a=old.get('image')
    b=new.get('image')
    if not a or not b: return dict(bothBuilt=False)
    left={t['name']:t for t in old['tests']}
    right={t['name']:t for t in new['tests']}
    ensure(left.keys()==right.keys(),'different validation inputs')
    def result(t): return (t['exit'],t['stdoutSha256'],t['stderrSha256'])
    return dict(bothBuilt=True,imageChanged=a!=b,deltaBytes=new['bytes']-old['bytes'],
                changed=[k for k in left if result(left[k])!=result(right[k])],
                regressed=[k for k in left if left[k]['ok'] and not right[k]['ok']],
                repaired=[k for k in left if not left[k]['ok'] and right[k]['ok']])

def choices(work,paths,units):
    data=check(work,paths)
    patches=[]
    for d in data.get('diagnostics',[]):
        if d['code'] not in ('S303','S306','S329') or not d.get('suggestions'): continue
        key=list(units)[d.get('fileIndex',1)-1]
        r=d['span']; old=units[key][r['start']:r['end']]
        ensure(old==d['symbol'].encode(),'diagnostic does not match input')
        for alt in d['suggestions']:
            patches.append({'choice':len(patches)+1,'file':key,'span':r,'original':d['symbol'],
                            'replacement':alt['name'],'compatible':alt['compatible'],
                            'ambiguous':d['ambiguous'],'auto_fix':False})
    return dict(check=data,patches=patches)
def patched(units,key,start,end,data):
    old=units[key]
    ensure(0<=start<=end<=len(old),'bad byte interval')
    new=old[:start]+data+old[end:]
    new.decode('utf8')
    ensure(sum(map(len,units.values()))-len(old)+len(new)<=CAP,'patch would exceed source limit')
    ensure(old!=new,'no change')
    return {**units,key:new}

def select_fixes(choices,indices,units):
    # A single source snapshot, a single revision and one atomic replacement.
    ensure(1<=len(indices)<=16,'select at most 16 fixes')
    ensure(all(1<=i<=len(choices) for i in indices),'choice outside candidate list')
    selected=[choices[i-1] for i in indices]
    key=selected[0]['file']
    ensure(all(p['file']==key for p in selected),'one transaction can only modify one file')
    data=units[key]
    fragments=[]; cursor=0
    for patch in sorted(selected,key=lambda p:p['span']['start']):
        start,end=patch['span']['start'],patch['span']['end']
        ensure(cursor<=start<end<=len(data),'duplicate or overlapping choices')
        ensure(data[start:end]==patch['original'].encode('ascii'),'stale patch')
        fragments.extend((data[cursor:start],patch['replacement'].encode('ascii')))
        cursor=end
    fragments.append(data[cursor:])
    return key,patched(units,key,0,len(data),b''.join(fragments)),selected

def store_path(path,create=False):
    state=path.parent/'.gyeol-state'
    if create and not state.exists():
        state.mkdir(exist_ok=True)
        plain(state)
        try:
            with (state/'.gitignore').open('xb') as f: f.write(b'*\n')
        except FileExistsError: pass
    if state.exists(): ensure(stat.S_ISDIR(plain(state).st_mode),'bad state directory')
    # Manifests living in one directory do not share histories.
    name=path.name.casefold() if WIN else path.name
    local=state/digest(name.encode('utf8'))
    if create: local.mkdir(exist_ok=True)
    if local.exists(): ensure(stat.S_ISDIR(plain(local).st_mode),'bad project storage')
    return local

@contextmanager
def exclusive(state):
    # Cooperative interprocess lock. The OS releases it after a crash.
    path=state/'lock'
    if path.exists(): read(path,1)
    try:
        with path.open('xb') as f: f.write(b'x')
    except FileExistsError: pass
    ensure(plain(path).st_nlink==1,'linked lock file')
    with path.open('r+b') as handle:
        try:
            if WIN:
                import msvcrt
                msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError: raise Problem('another transaction is active') from None
        yield

def atomic(path,data,mode=0o600,guard=None):
    temp=path.with_name('.gy-'+uuid.uuid4().hex+'.tmp')
    fd=os.open(temp,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,'O_BINARY',0),mode)
    try:
        with os.fdopen(fd,'wb') as f:
            f.write(data); f.flush(); os.fsync(f.fileno())
        if guard: guard()
        os.replace(temp,path)
    finally:
        if temp.exists(): temp.unlink()

def log_entries(state):
    if not state.exists(): return []
    return [json.loads(read(p,8<<20)) for p in sorted(state.glob('event-*.json'),reverse=True)]
def summarize_validation(info):
    if not info: return None
    data={k:v for k,v in info.items() if k!='tests'}
    data['tests']=[{k:v for k,v in t.items() if k not in ('args','actual','expected','stderr')} for t in info.get('tests',[])]
    return data
def commit(path,manifest,units,key,new,event):
    state=store_path(path,True)
    with exclusive(state.parent):
        def current():
            m,_,u=snapshot(path)
            ensure(revision(m,u)==event['before'],'source or manifest changed during validation')
        current()
        log=state/('event-%020d-%s.json'%(time_ns(),uuid.uuid4().hex))
        if event['status']!='pending':
            atomic(log,encode(event))
            return
        target=filename(path.parent,key)
        mode=plain(target)
        ensure(mode.st_nlink==1,'refusing to replace a hard-linked source')
        old=units[key]
        backup=state/('blob-'+digest(old))
        if not backup.exists(): atomic(backup,old)
        ensure(read(backup)==old,'snapshot integrity failure')
        event.update(file=key,oldFile=digest(old),newFile=digest(new[key]))
        atomic(log,encode(event))
        atomic(target,new[key],stat.S_IMODE(mode.st_mode),current)
        event['status']='committed'
        atomic(log,encode(event))

def restored(state,entries,before,units):
    candidates=[e for e in entries if e['status'] in ('committed','pending') and e['after']==before]
    ensure(candidates,'no transaction ends at the current revision')
    last=candidates[0]; key=last['file']
    ensure(key in units and digest(units[key])==last['newFile'],'rollback conflict')
    ref=last['oldFile']
    ensure(len(ref)==64 and all(c in '0123456789abcdef' for c in ref),'bad snapshot reference')
    old=read(state/('blob-'+ref))
    ensure(digest(old)==ref,'snapshot has changed')
    return key,{**units,key:old},last

def main(args):
    if args.command not in ('query', 'resume', 'history'):
        ensure(args.dev, 'This transaction is uncertified. Use --dev or the native compiler with an approved project policy.')
    path=Path(args.project).absolute()
    plain(path)
    path=path.resolve()
    manifest,cfg,units=snapshot(path)
    before=revision(manifest,units); tests=cfg.get('tests',[])
    op=args.command
    common=dict(command=op,revision=before)
    if args.expect is not None: ensure(args.expect==before,'stale revision')
    ensure(not (args.apply or args.dry_run) or op in ('replace','fix','rollback'),'--apply and --dry-run are for edits only')
    ensure(not args.record or op in ('verify','test'),'--record is for test or verify')
    ensure(args.choose is None or op=='fix','--choose is for fix')
    ensure(not args.stdin or op=='replace','--stdin is for replace')
    ensure(args.function is None or op in ('replace','query','history','resume'),'unexpected --function')
    state=store_path(path)
    if op in ('resume','history'):
        entries=log_entries(state)
        if args.function: entries=[e for e in entries if e.get('selector')==args.function]
        if op=='history': return dict(**common,ok=True,events=entries)
        def status(e):
            if e['status']!='pending': return e['status']
            if e['after']==before: return 'installed-before-interruption'
            if e['before']==before: return 'not-installed'
            return 'diverged'
        verified=next((e for e in entries if e.get('status') in ('verified','committed') and
                       e.get('after')==before and (e.get('candidate') or {}).get('verified')),None)
        return dict(**common,ok=True,objective=cfg.get('objective'),constraints=cfg.get('constraints',[]),
                    pending=cfg.get('pending',[]),sources=list(units),testCount=len(tests),
                    verified=verified,compilerMatches=bool(verified and verified['compiler']==digest(CC.read_bytes())),
                    interruptions=[{'before':e['before'],'after':e['after'],'status':status(e)} for e in entries if e['status']=='pending'],
                    failures=[e for e in entries if e['status']=='rejected'][:8])
    with TemporaryDirectory(prefix='.gy-check-',dir=path.parent) as folder:
        work=Path(folder); base=work/'before'; base.mkdir()
        paths=stage(base,units)
        if op=='check': return {**common,**check(base,paths)}
        if op=='query': return {**common,**query(base,paths,args.function)}
        tool=digest(CC.read_bytes())
        event=dict(command=op,before=before,after=before,selector=args.function,compiler=tool,
                   version=compiler_version(),status='rejected')
        if op in ('test','verify'):
            outcome=validate(base,paths,tests)
            ensure(digest(CC.read_bytes())==tool,'compiler changed during validation')
            event.update(status='verified' if outcome.get('verified') else 'rejected',candidate=summarize_validation(outcome))
            if args.record: commit(path,manifest,units,None,None,event)
            return {**common,**outcome}
        symbol=None
        if op=='replace':
            info=query(base,paths,args.function)
            symbol=info['symbol']; r=symbol['body']
            key=list(units)[symbol['fileIndex']-1]
            ensure(args.stdin,'replace requires --stdin with a function block')
            body=sys.stdin.buffer.read(CAP+1).strip()
            ensure(body.startswith(b'{') and len(body)<=CAP,'expected a function block')
            new=patched(units,key,r['start'],r['end'],body)
            common['impact']=info['impact']; event['impact']=info['impact']
        elif op=='fix':
            options=choices(base,paths,units)
            if args.choose is None:
                ensure(not args.apply,'select an explicit --choose number and revision to apply a fix')
                return dict(**common,**options,ok=True,applied=False)
            ensure(args.expect,'use --expect with the revision that enumerated the edit choices')
            key,new,selected=select_fixes(options['patches'],args.choose,units)
            common['selectedPatches']=selected; event['selectedPatches']=selected
            if len(selected)==1: common['patch']=event['patch']=selected[0]
        else:
            key,new,last=restored(state,log_entries(state),before,units)
            ensure(revision(manifest,new)==last['before'],'snapshot revision mismatch')
            event['selector']=last.get('selector')
        after=revision(manifest,new)
        old=validate(base,paths,tests)
        cand=work/'after'; cand.mkdir()
        newpaths=stage(cand,new)
        updated=None
        if symbol:
            index=compiler(cand,'query',*newpaths,'--function',args.function)
            if not index['ok']:
                updated=dict(ok=False,verified=False,compiler=index,tests=[])
            else:
                other=index['symbol']
                compatible=all(other[k]==symbol[k] for k in ('module','id','intent','name','parameters','result','fileIndex'))
                compatible=compatible and other['body']=={'start':r['start'],'end':r['start']+len(body)}
                if not compatible:
                    updated=dict(ok=False,verified=False,tests=[],reason='replacement changed the interface or escaped its body')
        if updated is None: updated=validate(cand,newpaths,tests)
        ensure(digest(CC.read_bytes())==tool,'compiler changed during validation')
        common['comparison']=event['comparison']=comparison(old,updated)
        safe=updated.get('verified',False)
        event.update(after=after,baseline=summarize_validation(old),candidate=summarize_validation(updated),
                     status='pending' if safe else 'rejected')
        if args.apply: commit(path,manifest,units,key,new,event)
        return dict(**common,ok=safe,candidateRevision=after,baseline=old,candidate=updated,
                    applied=bool(args.apply and safe),file=key)

def compiler_version():
    p=subprocess.run([CC,'--version'],env=ENV,capture_output=True,check=True,timeout=20)
    return p.stdout.decode().strip()

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('command',choices=['check','query','test','verify','replace','fix','history','resume','rollback'])
    cli.add_argument('project',type=Path)
    cli.add_argument('--dev',action='store_true',help='Run an uncertified workspace transaction. Use the native verify command for project certification.')
    cli.add_argument('--json',action='store_true',help='JSON is always enabled')
    cli.add_argument('--function'); cli.add_argument('--expect')
    cli.add_argument('--choose',type=int,action='append',help='repeat for distinct spans in one file'); cli.add_argument('--stdin',action='store_true')
    choice=cli.add_mutually_exclusive_group()
    choice.add_argument('--apply',action='store_true'); choice.add_argument('--dry-run',action='store_true')
    choice.add_argument('--record',action='store_true')
    try: reply=main(cli.parse_args())
    except (Problem,OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError) as error:
        reply=dict(ok=False,code='PROJECT',reason=str(error))
    reply.update(certified=False,mode='development')
    sys.stdout.buffer.write(encode(reply))
    raise SystemExit(0 if reply.get('ok') else 1)
