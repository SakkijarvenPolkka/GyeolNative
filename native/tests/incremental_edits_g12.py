"""Compare every edit through the public executable, with and without a cache.

From native/ run python -I -B -S tests/incremental_edits_g12.py --compiler CC
--suite small --out NEW. Repeat with medium and compiler in fresh directories.
Use --batch N to stop between pairs on a shared machine, then --resume with
the original arguments. A planned pause exits 3. A failure preserves the
pre-edit cache, source manifest, reproduction blobs, commands and products.
Use --replay FAILED --out NEW with the same issuer for a single failed pair.
Commit no generated code, executable, cache or test work directory.
"""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parent))
from incremental_sources_g12 import SEED, SUITES, Compiler, Input, Program, digest, edits

WIN = sys.platform == 'win32'
SUFFIX = '.exe' if WIN else '.elf'
MAGIC = b'MZ' if WIN else b'\x7fELF'
SAMPLE = (b'fn times(x:i64)->i64{return x*123456789+0x2A;}\n'
          b'fn main(n:i64)->i64{return times(n)+5;}\n')
BROKEN = b'// 123456789\r\nfn main()->i64{return false;}\n'


def require(condition, detail):
    if not condition:
        raise AssertionError(detail)


def put(path, data):
    with path.open('xb') as f:
        f.write(data)


def save(path, obj):
    put(path,(json.dumps(obj,indent=2,sort_keys=True)+'\n').encode('utf8'))


def read(path):
    return json.loads(path.read_bytes())


def fingerprint(path):
    return digest(path.read_bytes()) if path.is_file() else None


def compare(full, cached):
    if full != cached:
        i = next((i for i,(a,b) in enumerate(zip(full,cached)) if a != b),min(len(full),len(cached)))
        raise AssertionError(dict(firstDifference=i,lengths=[len(full),len(cached)],
                                  full=full[i:i+16].hex(),cached=cached[i:i+16].hex()))


def witness(status, expected):
    failure = status['contractFailure']
    arg, want, got = expected
    require(failure['reason']=='spec_mismatch' and failure['inputs']==[arg] and
            failure['expected']==want and failure['actual']==got and want!=got,failure)


def controls(ref=bytes(range(251))*2):
    """Exercise the same comparison functions on deliberate one-byte errors."""
    require(bool(ref),'empty negative-control image')
    for other in (ref[:-1],ref+b'\0',bytes([ref[0]^1])+ref[1:],ref[:-1]+bytes([ref[-1]^1])):
        try:
            compare(ref,other)
        except AssertionError:
            continue
        raise AssertionError('byte comparator accepted corrupted output')
    record = dict(contractFailure=dict(reason='spec_mismatch',inputs=[3],expected=2,actual=4))
    witness(record,(3,2,4))
    try:
        witness(record,(3,4,2))
    except AssertionError:
        return
    raise AssertionError('counterexample oracle accepted exchanged values')


def source_info(case):
    return dict(edit=case.edit,files=[[key,digest(data)] for key,data in case.files.items()],
                argument=case.argument,output=list(case.output),error=case.error,
                witness=list(case.witness))


def identity(info):
    return digest(json.dumps(info['files'],separators=(',',':')).encode())


def source_path(root, name):
    require(re.fullmatch(r'(?:(?:src|host|platform|seed)/)?[A-Za-z0-9_-]+\.(?:gy|gya|txt)',name),name)
    path = root/name
    require(path.resolve()==path and path.is_relative_to(root),('unexpected source path',name))
    return path


def verify_files(root, files):
    for name,sha in files:
        p = source_path(root,name)
        require(fingerprint(p)==sha,('source drift',name))


class Project:
    def __init__(self, directory, resume):
        self.root = directory
        self.work = directory/'project'
        self.cache = self.work/'state.gic'
        self.blobs = directory/'inputs'
        self.records = directory/'records'
        self.retired = directory/'retired'
        self.previous = {}
        if not resume:
            directory.mkdir(parents=True)
            for folder in (self.work,self.work/'products',self.blobs,self.records,self.retired):
                folder.mkdir()

    def stage(self, case, row):
        """Only the fresh fixture project changes. Retire deleted units outside it."""
        planned = dict(row['input']['files'])
        old = self.previous
        removed = sorted(old.keys()-planned.keys())
        changed = []
        for name in sorted(planned.keys()-old.keys()):
            p = source_path(self.work,name)
            p.parent.mkdir(exist_ok=True)
            require(not p.exists(),('unexpected pre-existing input',p))
            same = next((k for k in removed if old[k]==planned[name]),None)
            if same is not None:
                source_path(self.work,same).rename(p)
                removed.remove(same)
                changed.append(['rename',same,name])
        for name in removed:
            p = source_path(self.work,name)
            retired = self.retired/(str(row['index'])+'-'+p.name)
            require(not retired.exists() and retired.resolve().parent==self.retired,retired)
            p.rename(retired)
            changed.append(['retire',name])
        for name,sha in planned.items():
            if old.get(name)==sha:
                continue
            data = case.files[name]
            content = self.blobs/sha
            if not content.exists():
                put(content,data)
            require(fingerprint(content)==sha,content)
            path = source_path(self.work,name)
            if not path.exists():
                put(path,data)
                changed.append(['create',name])
            elif name in old:
                require(fingerprint(path)==old[name],('edited externally',name))
                original = path.stat()
                path.write_bytes(data)
                same_length = original.st_size==len(data)
                if same_length:
                    os.utime(path,ns=(original.st_atime_ns,original.st_mtime_ns))
                    require(path.stat().st_mtime_ns==original.st_mtime_ns,('mtime changed',name))
                changed.append(['edit',name,dict(sameLengthAndTime=same_length)])
            require(fingerprint(path)==sha,('staging mismatch',name))
        self.previous = planned
        row['staged'] = changed


def invoke(work, row, program, args):
    cmd = [str(program),*map(str,args)]
    event = dict(program=Path(program).name,args=cmd[1:])
    row.setdefault('commands',[]).append(event)
    start = time.monotonic()
    p = subprocess.run(cmd,cwd=work,input=b'',capture_output=True,timeout=180)
    event.update(exit=p.returncode,elapsedMs=round(1000*(time.monotonic()-start),3),
                 stdout=p.stdout.decode('utf8','replace'),stderr=p.stderr.decode('utf8','replace'))
    require(not p.stderr,event)
    return p


def execute(project, row, program, arguments, expected):
    p = invoke(project.work,row,program,arguments)
    want = ''.join(f'{n}\n' for n in expected).encode()
    require(p.returncode==0 and p.stdout.replace(b'\r\n',b'\n')==want,('execution',expected,p))


def check_compiler(project, row, issuer, case):
    """Read the rebuilt program's behavior as well as its complete file."""
    work = project.work
    name = f"products/{row['index']:05d}-sample{SUFFIX}"
    require(not (work/name).exists(),name)
    p = invoke(work,row,issuer,['build','sample.gy','-o',name])
    require(p.returncode==0 and json.loads(p.stdout).get('ok') is True and (work/name).is_file(),p)
    execute(project,row,work/name,[9],[9*123456789+47])
    row['sampleImage'] = fingerprint(work/name)
    if case.edit in ('original','initial','inline'):
        policy, = [bit for bit in (b'true',b'false') if any(
            b'fn inline_policy()->bool { return '+bit+b'; }' in unit for unit in case.files.values())]
        p = invoke(work,row,issuer,['inspect','sample.gy','--symbols'])
        info = json.loads(p.stdout)
        main, = [fn for fn in info['functions'] if fn['name']=='main']
        count = main['machine']['ir']['inlinedCalls']
        require(p.returncode==0 and (count>0)==(policy==b'true'),('inline policy',policy,count))
        row['sampleInlinedCalls'] = count
    p = invoke(work,row,issuer,['check','invalid.gy','--json'])
    response = json.loads(p.stdout)
    start = BROKEN.index(b'false')
    require(p.returncode==1 and response.get('ok') is False and response.get('code')=='S305' and
            (response['line'],response['column'])==(2,start-BROKEN.index(b'\n')) and
            response['span']==dict(start=start,end=start+5),response)


def arguments(case, selfhost, name):
    if selfhost:
        return ['rebuild','-o',name]
    if len(case.files)==1:
        return ['build',*case.files,'-o',name]
    return ['build-many','-o',name,*case.files]


def build(project, row, compiler, case, selfhost, mode):
    name = f"products/{row['index']:05d}-{mode}{SUFFIX}"
    out = project.work/name
    require(not out.exists(),out)
    args = arguments(case,selfhost,name)
    if mode=='cached':
        args += ['--incremental',project.cache.name]
    p = invoke(project.work,row,compiler,args)
    message = json.loads(p.stdout)
    event = row['commands'][-1]
    event['written'] = out.exists()
    require(p.returncode==int(bool(case.error)) and message['ok'] is (not case.error),event)
    if case.error:
        require(message.get('code')==case.error and not out.exists(),event)
        if case.witness:
            witness(message,case.witness)
        return p.stdout,None,None
    require(out.is_file(),event)
    raw = out.read_bytes()
    event.update(bytes=len(raw),sha256=digest(raw))
    require(raw.startswith(MAGIC),event)
    return message,raw,out


def cache_stamp(path):
    if not path.exists():
        return None
    st = path.stat()
    return st.st_size,st.st_mtime_ns,st.st_ino


def differential(project, row, compiler, case, selfhost, before):
    project.stage(case,row)
    verify_files(project.work,row['input']['files'])
    stamp = cache_stamp(project.cache)
    clean,data,_ = build(project,row,compiler,case,selfhost,'clean')
    require(fingerprint(project.cache)==row['cacheBefore'] and cache_stamp(project.cache)==stamp,
            'clean build modified the prior cache')
    received,cached,out = build(project,row,compiler,case,selfhost,'cached')
    verify_files(project.work,row['input']['files'])
    row['cacheAfter'] = fingerprint(project.cache)
    if case.error:
        compare(clean,received)
        require(row['cacheAfter']==row['cacheBefore'] and cache_stamp(project.cache)==stamp,
                'rejected edit replaced the cache')
        row.update(rejected=case.error,diagnosticsEqual=True)
        return
    compare(data,cached)
    if case.edit=='initial':
        controls(data)
        row['oneByteControls'] = True
    row.update(image=digest(data),size=len(data),equal=True)
    status = received.pop('incremental')
    row['incremental'] = status
    require(clean==received and 'incremental' not in clean,(clean,received))
    for field in ('invalidated','reusedBodies','reusedProofs'):
        require(type(status[field]) is int and status[field]>=0,status)
    hit = case.edit in ('warm','recover')
    require(status['cache']==('hit' if hit else 'written'),status)
    require(project.cache.is_file() and project.cache.stat().st_size>0,'cache unavailable')
    if hit:
        require(before is not None and row['cacheBefore']==row['cacheAfter'] and
                cache_stamp(project.cache)==stamp,'hit changed the snapshot')
        require(all(status[k]==0 for k in ('invalidated','reusedBodies','reusedProofs')),status)
    else:
        require(row['cacheAfter']!=row['cacheBefore'],'no fresh snapshot after edit')
    if case.edit in ('machine','spec'):
        require(status['reusedProofs']==0,('changed sole proof reused',status))
    if selfhost:
        check_compiler(project,row,out,case)
    else:
        execute(project,row,out,[case.argument],case.output)
        if case.edit=='initial' and len(case.files)==1:
            inspected = invoke(project.work,row,compiler,['inspect',*case.files,'--symbols'])
            info = json.loads(inspected.stdout)
            client, = [f for f in info['functions'] if f['name']=='g12_client']
            inlined = client['machine']['ir']['inlinedCalls']
            require(inspected.returncode==0 and inlined>0,client)
            row['inlinedCalls'] = inlined


def run_pair(project, compiler, selfhost, case, index, previous, result=None):
    row = dict(index=index,input=source_info(case),ok=False)
    before = project.cache.read_bytes() if project.cache.is_file() else None
    row['cacheBefore'] = digest(before) if before is not None else None
    try:
        require(row['cacheBefore']==previous,('cache changed outside fixture',index))
        differential(project,row,compiler,case,selfhost,before)
        row['ok'] = True
        if result is not None:
            result.add(row)
    except BaseException as exc:
        row['ok'] = False
        row['error'] = f'{type(exc).__name__} {exc}'[:4096]
        if before is not None:
            put(project.root/'prior.gic',before)
        save(project.root/'FAILURE.json',row)
        raise
    save(project.records/f'{index:05d}.json',row)
    return row


class Results:
    def __init__(self, suite):
        self.kinds = Compiler.kinds if suite=='compiler' else Program.kinds
        self.counts = Counter()
        self.diversity = set()
        self.images = set()
        self.rejections = Counter()
        self.previous = None
        self.priorImage = None
        self.cache = None
        self.pairs = self.succeeded = self.changes = self.hits = 0
        self.bodies = self.proofs = self.same_stamp = 0

    def add(self, row):
        info = row['input']
        ident = identity(info)
        require(row['ok'] and row['index']==self.pairs,row['index'])
        require(row['cacheBefore']==self.cache,('cache lineage',row['index']))
        self.cache = row['cacheAfter']
        self.pairs += 1
        if info['edit'] in self.kinds:
            require(ident!=self.previous and row['equal'],('not a successful edit',info['edit']))
            self.diversity.add(ident)
            self.counts[info['edit']] += 1
            self.changes += int(self.priorImage!=row['image'])
        if info['error']:
            self.rejections[row['rejected']] += 1
            require(row['diagnosticsEqual'],row)
        else:
            require(row['equal'],row)
            if info['edit'] in ('warm','recover'):
                require(self.priorImage==row['image'],('unstable repeated build',row['index']))
            self.priorImage = row['image']
            self.images.add(self.priorImage)
            self.succeeded += 1
            status = row['incremental']
            self.hits += int(status['cache']=='hit')
            self.bodies += int(status['reusedBodies']>0)
            self.proofs += int(status['reusedProofs']>0)
        self.same_stamp += sum(c[0]=='edit' and c[2]['sameLengthAndTime'] for c in row['staged'])
        self.previous = ident

    def summary(self):
        return dict(pairs=self.pairs,successfulPairs=self.succeeded,successfulEdits=sum(self.counts.values()),
                    edits=dict(self.counts),distinctEditInputs=len(self.diversity),distinctImages=len(self.images),
                    outputChangingEdits=self.changes,negativePairs=dict(self.rejections),
                    hits=self.hits,bodyReusePairs=self.bodies,proofReusePairs=self.proofs,
                    equalLengthAndMtimeWrites=self.same_stamp,cacheAfter=self.cache)


def install_samples(project, resume):
    for name,data in [('sample.gy',SAMPLE),('invalid.gy',BROKEN)]:
        path = project.work/name
        if resume:
            require(path.read_bytes()==data,name)
        else:
            put(path,data)


def replay(args):
    source = args.replay.resolve(strict=True)
    config = read(source/'config.json')
    require(config['compiler']==fingerprint(args.compiler),'different compiler')
    failed = read(source/'FAILURE.json')
    item = failed['input']
    files = {}
    for name,sha in item['files']:
        require(re.fullmatch('[0-9a-f]{64}',sha),sha)
        data = (source/'inputs'/sha).read_bytes()
        require(digest(data)==sha,('damaged replay input',name))
        files[name] = data
    case = Input(item['edit'],files,item['argument'],tuple(item['output']),item['error'],tuple(item['witness']))
    project = Project(args.out,False)
    save(args.out/'config.json',config)
    selfhost = config['suite']=='compiler'
    if selfhost:
        install_samples(project,False)
    if failed['cacheBefore']:
        prior = (source/'prior.gic').read_bytes()
        require(digest(prior)==failed['cacheBefore'],'prior snapshot mismatch')
        put(project.cache,prior)
    run_pair(project,args.compiler,selfhost,case,failed['index'],failed['cacheBefore'])
    print('Failure did not reproduce. Prior evidence remains in',source)
    return 0


def main(args):
    controls()
    if args.replay:
        return replay(args)
    selfhost = args.suite=='compiler'
    scripts = [Path(__file__),Path(__file__).with_name('incremental_sources_g12.py')]
    config = dict(suite=args.suite,seed=args.seed,count=args.count,compiler=fingerprint(args.compiler),
                  tools={p.name:digest(p.read_bytes()) for p in scripts},host=sys.platform)
    project = Project(args.out,args.resume)
    if args.resume:
        require(read(args.out/'config.json')==config,'changed test configuration')
        require(not (args.out/'FAILURE.json').exists(),'use --replay for failure evidence')
        require(not (args.out/'summary.json').exists(),'run already complete')
    else:
        save(args.out/'config.json',config)
    if selfhost:
        install_samples(project,args.resume)
    generator = edits(args.suite,args.seed,args.count,args.native)
    result = Results(args.suite)
    if args.resume:
        for path in sorted(project.records.glob('*.json')):
            row = read(path)
            require(row['input']==source_info(next(generator)),('changed generator inputs',path))
            result.add(row)
            project.previous = dict(row['input']['files'])
        verify_files(project.work,project.previous.items())
        require(fingerprint(project.cache)==result.cache,'cache changed before resumption')
    start = time.monotonic()
    initial = result.pairs
    for case in generator:
        if ((args.batch and result.pairs-initial>=args.batch) or
                (args.seconds and time.monotonic()-start>=args.seconds)):
            print(json.dumps(dict(paused=True,**result.summary())),flush=True)
            return 3
        run_pair(project,args.compiler,selfhost,case,result.pairs,result.cache,result)
        if result.pairs%32==0:
            print(args.suite,'pairs',result.pairs,'edits',sum(result.counts.values()),flush=True)
    require(fingerprint(args.compiler)==config['compiler'],'issuer changed during run')
    require(sum(result.counts.values())==args.count,'missing edits')
    if args.count>=len(result.kinds):
        require(set(result.counts)==set(result.kinds),'missing mutation category')
    summary = dict(complete=True,config=config,**result.summary())
    save(args.out/'summary.json',summary)
    print(json.dumps(summary))
    return 0


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native',type=Path,default=Path.cwd())
    parser.add_argument('--compiler',type=Path,required=True)
    parser.add_argument('--suite',choices=SUITES)
    parser.add_argument('--seed',type=int,default=SEED)
    parser.add_argument('--count',type=int,default=512)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--resume',action='store_true')
    parser.add_argument('--replay',type=Path)
    parser.add_argument('--batch',type=int,default=0,help='maximum pairs in this invocation')
    parser.add_argument('--seconds',type=int,default=0,help='pause between pairs after this many seconds')
    options = parser.parse_args()
    if not __debug__ or options.count<1 or min(options.batch,options.seconds,options.seed)<0:
        parser.error('enable assertions and set a positive count and nonnegative seed and batch limits')
    if bool(options.replay)==bool(options.suite) or (options.replay and options.resume):
        parser.error('choose --suite for normal runs or --replay for a failed directory')
    options.compiler = options.compiler.resolve(strict=True)
    options.native = options.native.resolve(strict=True)
    options.out = options.out.resolve()
    if not options.compiler.is_file() or options.out.exists()!=options.resume:
        parser.error('use an existing compiler and a fresh output path, or --resume a paused run')
    raise SystemExit(main(options))
