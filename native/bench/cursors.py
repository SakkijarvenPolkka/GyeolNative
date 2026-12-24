"""Fixed work, 8 vs 9 live records. No network or external timing tools."""
from hashlib import sha256
from pathlib import Path
from statistics import quantiles
from subprocess import run
from tempfile import TemporaryDirectory
from time import perf_counter_ns
import argparse,json,os,platform,random,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
from variants import root,cc,host,win,suffix,release_executable

def source(kind):
    init='\n'.join(f'let s{i}:str=str_concat(base,"{chr(0xac00+i)}");' for i in range(9))
    choose='\n'.join(f'if slot=={i} {{s=s{i};}}' for i in range(1,9))
    if kind=='prefix':
        stop='n'; action='total=total+byte_len(str_slice(s,0,i+1));'
    else:
        stop='n-1'; action='let piece:str=str_slice(s,i,i+2);total=total+byte_len(piece);'
    return f'''fn main(n:i64,width:i64)->i64{{
    let base:str=stdin_text();
    {init}
    var total:i64=0;
    var slot:i64=0;
    for i in 0..{stop}{{
        for j in 0..8{{
            var s:str=s0;
            {choose}
            {action}
            slot=slot+1;
            if slot==width{{slot=0;}}
        }}
    }}
    return total;
}}
'''

def invoke(cmd,data=b''):
    start=perf_counter_ns()
    p=run(cmd,cwd=work,env=env,input=data,capture_output=True,timeout=20)
    ns=perf_counter_ns()-start
    assert p.returncode==0 and not p.stderr,(cmd,p.returncode,p.stdout[:128],p.stderr[:128])
    return p.stdout.splitlines(),ns

def measure(tag,seq):
    version,kind,n,width=tag.split(':')
    n=int(n); width=int(width)
    want=8*3*n*(n+1)//2 if kind=='prefix' else 8*6*(n-1)
    name=version+'-'+kind
    dst=work/(name+'-'+str(n)+'-'+str(width)+'-'+str(seq)+suffix)
    reply,compile_ns=invoke([tools[version],'build',paths[kind],'-o',dst])
    assert json.loads(reply[0])=={'ok':True}
    assert sha256(dst.read_bytes()).hexdigest()==images[name]['normal']
    payload='결'.encode()*(n-1)
    ordinary,process_ns=invoke([dst,str(n),str(width)],payload)
    assert ordinary==[str(want).encode()],(tag,ordinary,want)
    release_executable(dst)
    result,_=invoke([timed[name],str(n),str(width)],payload)
    assert len(result)==2 and result[:1]==ordinary,(tag,result)
    ticks,freq=map(int,result[1].split())
    assert ticks>=0 and freq>0
    return [compile_ns,process_ns,ticks,freq]

def quartile(rows):
    def q(v): return [round(x,6) for x in (quantiles(v,n=4,method='inclusive') if len(v)>1 else v*3)]
    return dict(build=q([a/1e6 for a,b,c,d in rows]),process=q([b/1e6 for a,b,c,d in rows]),
                compute=q([c*1e3/d for a,b,c,d in rows]))

ap=argparse.ArgumentParser()
ap.add_argument('--previous',type=Path)
ap.add_argument('--repeat',type=int,default=21)
ap.add_argument('--save',type=Path)
ap.add_argument('--only',choices=['prefix','window'],nargs='+',default=['prefix','window'])
args=ap.parse_args()
if not 1<=args.repeat<=100: ap.error('repeat must be 1..100')
if len(set(args.only))!=len(args.only): ap.error('duplicate mode')
env={'PATH':''}
if win: env.update({k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ})
tools={'new':cc}
if args.previous: tools={'old':args.previous.resolve(),**tools}
with TemporaryDirectory(prefix='cursors-',dir=root/'build') as folder:
    work=Path(folder)
    paths={};images={};timed={};digests={}
    for kind in args.only:
        paths[kind]=work/(kind+'.gy')
        paths[kind].write_bytes(source(kind).encode())
    for version,tool in tools.items():
        ver=invoke([tool,'--version'])[0]
        assert ver==[b'0.2.0-preview.15' if version=='old' else json.loads((root/'docs/language.json').read_bytes())['version'].encode('ascii')],ver
        digests[version]=sha256(tool.read_bytes()).hexdigest()
        for kind,path in paths.items():
            name=version+'-'+kind
            images[name]={}
            for profile,extra in [('normal',[]),('timed',['--timed'])]:
                exe=work/(name+'-'+profile+suffix)
                reply,_=invoke([tool,'build',path,'-o',exe,*extra])
                assert json.loads(reply[0])=={'ok':True}
                images[name][profile]=sha256(exe.read_bytes()).hexdigest()
                if extra: timed[name]=exe
    tags=[f'{v}:{k}:{n}:{w}' for k in paths for n in (1000,2000,4000) for w in (8,9) for v in tools]
    traces={k:[] for k in tags}
    order=[]; rng=random.Random(159)
    for seq in range(args.repeat):
        deck=tags[:]; rng.shuffle(deck); order.append(deck)
        for tag in deck: traces[tag].append(measure(tag,seq))
    cpu=platform.processor()
    if not win and Path('/proc/cpuinfo').is_file():
        cpu=next((x.split(':',1)[1].strip() for x in Path('/proc/cpuinfo').read_text().splitlines()
                  if x.startswith('model name')),cpu)
    result=dict(metadata=dict(host=host,cpu=cpu,repeat=args.repeat,orderSeed=159,compilers=digests,
                    columns=['build_ns','process_ns','ticks','frequency'],quantiles='inclusive Q1/median/Q3',
                    sources={k:source(k) for k in paths},input='U+ACB0 repeated n-1 times via stdin',
                    queries=dict(prefix='8*n',window='8*(n-1)')),images=images,order=order,
                    quartiles_ms={k:quartile(v) for k,v in traces.items()},raw=traces)
    if args.save:
        with args.save.open('x',encoding='utf8',newline='\n') as f:
            f.write(json.dumps(result,separators=(',',':'))+'\n')
    for k,v in result.items():
        if k=='raw':
            for t,rows in v.items(): print('CURSOR_RAW '+json.dumps([t,rows],separators=(',',':')))
        else: print('CURSOR_'+k.upper()+' '+json.dumps(v,separators=(',',':')))
    print(json.dumps(dict(host=host,repeat=args.repeat,compute_ms={k:v['compute'][1] for k,v in result['quartiles_ms'].items()})))
