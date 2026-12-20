"""Native UTF-8 A/B. Measure compilation, a cold process, and a warm invocation separately."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from hashlib import sha256
from statistics import quantiles,median
from subprocess import run
import argparse,platform,random,sys,json,os
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
from variants import root,cc,host,suffix,win,release_executable

parser=argparse.ArgumentParser()
parser.add_argument('--previous',type=Path,required=True)
parser.add_argument('--repeat',type=int,default=21)
parser.add_argument('--size',type=int,default=8000)
parser.add_argument('--save',type=Path)
parser.add_argument('--peer',action='store_true',help='compare to a preview 15 peer')
parser.add_argument('--only',nargs='+',help='named modes, e.g. stdin stdin_direct')
args=parser.parse_args()
if not 1<=args.repeat<=100 or not 1<=args.size<=30000: parser.error('size 1..30000 and repeat 1..100')
compilers={'old':args.previous.resolve(),'new':cc}
data='결'*args.size
env={'PATH':''}
if win: env.update({k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ})
def digest(path): return sha256(path.read_bytes()).hexdigest()
def invoke(*command,raw=b''):
    start=perf_counter_ns()
    p=run(command,input=raw,cwd=work,capture_output=True,env=env,timeout=45)
    ns=perf_counter_ns()-start
    assert p.returncode==0 and not p.stderr,(Path(command[0]).name,p.returncode,p.stderr[:160],p.stdout[:160])
    return p.stdout.splitlines(),ns
def compile_one(tag,timed,seq):
    tool,mode=tag.split(':')
    out=work/(tool+'-'+mode+'-'+str(seq)+suffix)
    flags=['--timed'] if timed else []
    reply,ns=invoke(compilers[tool],'build',paths[mode],'-o',out,*flags)
    assert len(reply)==1 and json.loads(reply[0])=={'ok':True},reply
    return out,ns
def evaluate(exe,mode,timed):
    argv,raw=([],data.encode()) if 'stdin' in mode else ([data],b'')
    lines,ns=invoke(exe,*argv,raw=raw)
    want=args.size*(ord('결') if mode=='scalar' else 3)
    if mode.endswith('_window'): want=(args.size-1)*6
    assert len(lines)==1+int(timed) and lines[0]==str(want).encode(),(mode,want,lines)
    if not timed: return ns
    ticks,freq=map(int,lines[1].split())
    assert ticks>=0 and freq>0
    return ticks,freq
def stats(xs):
    numbers=quantiles(xs,n=4,method='inclusive') if len(xs)>1 else xs*3
    assert median(xs)==numbers[1] or abs(median(xs)-numbers[1])<1e-7
    return [round(x,6) for x in numbers]
sources={}
for source in ['argv','stdin']:
    header='fn main(s:str)->i64{' if source=='argv' else 'fn main()->i64{let s:str=stdin_text();'
    prefix=header+'var total:i64=0;for i in 0..codepoint_count(s){'
    suffix_code='}return total;}'
    sources[source]=prefix+'let piece:str=str_slice(s,i,i+1);total+=byte_len(piece);'+suffix_code
    sources[source+'_direct']=prefix+'total+=byte_len(str_slice(s,i,i+1));'+suffix_code
    if source=='argv': sources['scalar']=prefix+'total+=codepoint_at(s,i);'+suffix_code
    sources[source+'_window']=prefix.replace('codepoint_count(s){','codepoint_count(s)-1{')+'let piece:str=str_slice(s,i,i+2);total+=byte_len(piece);'+suffix_code
if args.only:
    if not set(args.only).issubset(sources): parser.error('unknown benchmark mode')
    sources={k:v for k,v in sources.items() if k in args.only}
with TemporaryDirectory(prefix='text-bench-',dir=root/'build') as folder:
    work=Path(folder)
    paths={key:work/(key+'.gy') for key in sources}
    for k,v in sources.items(): paths[k].write_bytes((v+'\n').encode())
    info={}
    for k,exe in compilers.items():
        version=invoke(exe,'--version')[0][0].decode()
        assert version=='0.2.0-preview.'+('16' if k=='new' else '15' if args.peer else '14'),version
        info[k]=dict(version=version,sha256=digest(exe))
    tags=[k+':'+m for m in sources for k in compilers]
    traces={t:[] for t in tags}
    images={}; timed={}
    for t in tags:
        mode=t.split(':')[1]
        ordinary=compile_one(t,False,'base')[0]
        timed[t]=compile_one(t,True,'timed')[0]
        evaluate(ordinary,mode,False); evaluate(timed[t],mode,True)
        images[t]=dict(size=ordinary.stat().st_size,sha256=digest(ordinary),timed=digest(timed[t]))
    order=[]; rng=random.Random(155)
    for seq in range(args.repeat):
        deck=tags[:]; rng.shuffle(deck); order.append(deck)
        for t in deck:
            mode=t.split(':')[1]
            exe,build_ns=compile_one(t,False,seq)
            assert digest(exe)==images[t]['sha256']
            total_ns=evaluate(exe,mode,False)
            ticks,freq=evaluate(timed[t],mode,True)
            traces[t].append([build_ns,total_ns,ticks,freq])
            release_executable(exe)
    ms={t:dict(build=stats([r[0]/1e6 for r in v]),
               process=stats([r[1]/1e6 for r in v]),
               compute=stats([r[2]*1000/r[3] for r in v])) for t,v in traces.items()}
    cpu=platform.processor()
    if not win and Path('/proc/cpuinfo').is_file():
        cpu=next((line.split(':',1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines()
                  if line.startswith('model name')),cpu)
    metadata=dict(host=host,cpu=cpu,repeat=args.repeat,size=args.size,scalar='U+ACB0',peer=args.peer,
                  expectedWindowBytes=6*(args.size-1),
                  bytes=len(data.encode()),expectedByteSum=3*args.size,expectedScalarSum=ord('결')*args.size,
                  compilers=info,sources=sources,columns=['build_ns','process_ns','ticks','frequency'],
                  quartiles='inclusive Q1, median, Q3',orderSeed=155)
    result=dict(metadata=metadata,quartiles_ms=ms,images=images,raw=traces,order=order)
    if args.save:
        with args.save.open('x',encoding='utf8',newline='\n') as f: f.write(json.dumps(result,separators=(',',':'))+'\n')
    for key,value in result.items():
        if key=='raw':
            for t,v in value.items(): print('TEXT_RAW '+json.dumps([t,v],separators=(',',':')))
        else: print('TEXT_'+key.upper()+' '+json.dumps(value,separators=(',',':')))
    print(json.dumps(dict(host=host,repetitions=args.repeat,compute_ms={k:v['compute'] for k,v in ms.items()})))
