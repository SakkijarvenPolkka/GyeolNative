"""Trusted local replay for the frozen, blind-when-authored six-submission pilot.

Only run submissions that you have read and trust. There is no OS sandbox.
Replay cannot recover model usage, first-response latency or blindness.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from datetime import datetime,timezone
from hashlib import sha256
from statistics import median,quantiles
import argparse,json,os,platform,random,string,subprocess,sys
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path[:0]=[str(HERE),str(ROOT/'tests')]
from tokens import encode,vocabulary
from variants import cc,host,win,suffix
P=json.loads((HERE/'pilot.json').read_bytes())

def prompt(task,arm):
    return '\n'.join([P['instructions'],P['guides'][arm],P['tasks'][task]])

def expected(task,args):
    if task=='labels':
        names=args[0].split('|')
        longest=max(names,key=len)
        return sum(bool(n) for n in names)*100000000+args[0].find(longest)*10000+len(longest)
    if task=='bins':
        from collections import Counter
        stock=Counter(dict.fromkeys(string.ascii_uppercase,0))
        missed=0
        for c in args[0]:
            if c.isupper(): stock[c]+=1
            elif stock[c.upper()]: stock[c.upper()]-=1
            else: missed+=1
        item,count=stock.most_common(1)[0]
        return missed*10000000+count*100+ord(item)-65
    assert task=='loads'
    n,state=map(int,args)
    value=alarms=0
    for _ in range(n):
        state=(48271*state)%2147483647
        old=value
        value=min(1000,max(0,value-100+state%201))
        alarms+=old<800<=value
    return 1001*alarms+value

def suite(task):
    r=random.Random(P['seed']+sum(map(ord,task)))
    if task=='bins':
        samples=['','a','z'*10000,'Z'*10000,'zZZaBA','zaZABBCcaBb','ZYXWVUTSRQPONMLKJIHGFEDCBA']
        samples+=[''.join(r.choices(string.ascii_letters,k=r.randrange(1,500))) for _ in range(12)]
        samples+=[''.join(r.choices(string.ascii_letters,k=10000))]
    elif task=='labels':
        samples=['','||','|abc','||a|bb','|가|가|','💫x||가나|','   ||a','|x'*4500,'x'*9000,'|a\u0300|bc|']
        alphabet='abcd||  ||🙂가나결\u0300'
        samples+=[''.join(r.choices(alphabet,k=r.randrange(1,250))) for _ in range(9)]
        samples+=[''.join(r.choices(alphabet,k=9000))]
    else:
        return [[str(a),str(b)] for a,b in ([(0,2147483646),(1,95),(3000,1),(12345,2147483646)]
                  +[(r.randrange(2,20000),r.randrange(1,2147483647)) for _ in range(15)]
                  +[(3000000,1248921)])]
    return [[s] for s in samples]

def digest(data):
    return sha256(data).hexdigest()

def prepared(task):
    cases=P['public'][task]+suite(task)
    return [(args,(str(expected(task,args))+'\n').encode()) for args in cases]

def identity():
    return dict(protocolSHA256=digest((HERE/'pilot.json').read_bytes()),
                runnerSHA256=digest(Path(__file__).read_bytes()),
                oracleSHA256=digest(json.dumps({t:[(args,want.decode()) for args,want in prepared(t)]
                    for t in P['tasks']},sort_keys=True).encode()))

def run(args,cwd):
    env={'PATH':''}
    if win: env.update({k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ})
    begin=perf_counter_ns()
    try:
        p=subprocess.run(args,cwd=cwd,input=b'',env=env,capture_output=True,timeout=15)
        return p.returncode,p.stdout.replace(b'\r\n',b'\n'),p.stderr,perf_counter_ns()-begin
    except subprocess.TimeoutExpired:
        return -1,b'',b'timeout',perf_counter_ns()-begin

def build(compiler,work,arm,source):
    path=work/('main.'+arm)
    path.write_bytes(source.encode('ascii'))
    if arm=='gy':
        dest=work/('program'+suffix)
        cmd=[compiler,'build',path,'-o',dest]
        launch=[dest]
    else:
        launch=[sys.executable,'-I','-B','-S','-X','utf8',path]
        cmd=launch[:-1]+['-c',"compile(open('main.py','rb').read(),'main.py','exec')"]
    rc,out,err,elapsed=run(cmd,work)
    success=not rc and not err and (arm=='py' or (dest.is_file() and json.loads(out)==dict(ok=True)))
    return launch,dict(compiled=success,buildNs=elapsed,error=None if success else (out+err)[:512].decode('utf8','replace'))

def validate(cmd,work,checks,allow_detail):
    begin=perf_counter_ns()
    passed=0
    first=None
    for args,want in checks:
        ret,out,err,elapsed=run(cmd+args,work)
        if not ret and not err and out==want: passed+=1
        elif allow_detail and first is None:
            first=dict(input=args,want=want.decode(),got=(out+err)[:200].decode('utf8','replace'),exit=ret)
    return dict(passed=passed,count=len(checks),first=first,wallNs=perf_counter_ns()-begin)

def replay(opts,entries,work):
    compiler=opts.compiler.resolve()
    ranks=vocabulary(opts.vocab) if opts.vocab else None
    def count(s): return len(encode(s,ranks)) if ranks else None
    results={}
    commands={}
    suites={t:prepared(t) for t in P['tasks']}
    for key in P['armOrder']:
        if key not in entries: continue
        task,arm=key.split('-')
        attempts=entries[key]['attempts']
        assert 1<=len(attempts)<=P['attempts']
        instr=prompt(task,arm)
        stat=results[key]=dict(instructionTokens=count(P['instructions']),guideTokens=count(P['guides'][arm]),
            promptTokens=count(instr),promptSHA256=digest(instr.encode()),attempts=[],totalModelTokens=None,
            peakRSS=None,independentAuthorTimeNs=None,firstCompile=False,firstPublic=False,
            retries=len(attempts)-1,passed=False)
        all_checks=suites[task]
        public=len(P['public'][task])
        for i,attempt in enumerate(attempts):
            if i: assert not stat['firstPublic']
            folder=work/(key+str(i))
            folder.mkdir()
            src=attempt['source']
            text=attempt.get('feedback','')
            cmd,buildrow=build(compiler,folder,arm,src)
            row=dict(sourceSHA256=digest(src.encode()),sourceTokens=count(src),feedbackTokens=count(text),**buildrow)
            stat['attempts'].append(row)
            if not i: stat['firstCompile']=row['compiled']
            if not row['compiled']: continue
            row['public']=validate(cmd,folder,all_checks[:public],True)
            if row['public']['passed']!=public: continue
            if not i: stat['firstPublic']=True
            assert i==len(attempts)-1
            if opts.public_only: break
            row['heldOut']=validate(cmd,folder,all_checks[public:],False)
            stat['passed']=row['heldOut']['passed']==len(all_checks)-public
            if stat['passed']: commands[key]=(cmd,folder)
        stat['visibleTokens']=count(instr)+sum(x['sourceTokens']+x['feedbackTokens'] for x in stat['attempts']) if ranks else None
        stat['withinVisibleBudget']=stat['visibleTokens']<=P['budget'] if ranks else None
        if stat['withinVisibleBudget'] is False: stat['passed']=False; commands.pop(key,None)
        stat['replayToPublicNs']=sum(x['buildNs']+x.get('public',{}).get('wallNs',0) for x in stat['attempts'])
    rng=random.Random(P['seed'])
    rounds=[]
    for i in range(opts.repeat if not opts.public_only else 0):
        order=sorted(commands)
        rng.shuffle(order)
        rounds.append(order)
        for key in order:
            cmd,folder=commands[key]
            args,want=suites[key.split('-')[0]][-1]
            rc,out,err,time=run(cmd+args,folder)
            if rc or err or out!=want: raise ValueError('unstable output '+key)
            results[key].setdefault('processNs',[]).append(time)
    for stat in results.values():
        if 'processNs' in stat:
            q=quantiles(stat['processNs'],n=4,method='inclusive')
            stat['processQuartilesMs']=[x/1e6 for x in q]
    return dict(**identity(),schema=1,whenUTC=datetime.now(timezone.utc).isoformat(),target=host,
                compilerSHA256=digest(compiler.read_bytes()),python=sys.version.split()[0],
                cpu=os.environ.get('PROCESSOR_IDENTIFIER') or platform.processor(),
                visibleTokenizer='o200k_base' if ranks else None,
                mode='public' if opts.public_only else 'fixed-replay',
                authoringUsageAvailable=False,results=results,order=rounds)

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--freeze',action='store_true')
    cli.add_argument('--submissions',type=Path,default=HERE/'submissions.json')
    cli.add_argument('--compiler',type=Path,default=cc)
    cli.add_argument('--public-only',action='store_true')
    cli.add_argument('--vocab',type=Path)
    cli.add_argument('--repeat',type=int,default=P['repetitions'])
    opts=cli.parse_args()
    if opts.freeze:
        print(json.dumps(identity()))
        return
    if not 4<=opts.repeat<=101: cli.error('choose 4..101 repetitions')
    entries=json.loads(opts.submissions.read_bytes())
    if not opts.public_only and set(entries)!=set(P['armOrder']): cli.error('incomplete blind trial')
    with TemporaryDirectory(dir=ROOT/'build',prefix='pilot-') as tmp:
        report=replay(opts,entries,Path(tmp))
    print(json.dumps(report,ensure_ascii=True,separators=(',',':')))

if __name__=='__main__': main()
