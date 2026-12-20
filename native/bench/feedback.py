"""One-thread A/B/C, whole process and internal clocks. Optional Linux references."""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse, hashlib, json, os, platform, random, statistics, subprocess, sys, time
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
from variants import root, win, host, suffix, cc, variants, profiles, invoke, inspect_loop,release_executable
parser=argparse.ArgumentParser()
parser.add_argument('--cpp',action='store_true',help='GNU C++ and SysV assembly controls on Linux x64')
parser.add_argument('--repeat',type=int,default=21)
parser.add_argument('--size',type=int,default=3000000)
parser.add_argument('--save',type=Path)
args=parser.parse_args()
if not 1<=args.repeat<=100 or not 0<=args.size<=10000000: parser.error('bad trial count or size')
if args.cpp and host!='linux-x64': parser.error('SysV references require Linux x64')
bench=root/'bench'
flags=['-std=c++20','-O3','-march=x86-64','-fwrapv','-fno-lto']
code=bytes.fromhex('660ffdc1660fd9c2')
def checksum(n):
    # Independent oracle. Reduce work only after observing a complete cycle.
    def lane(v,step,armor):
        history=[]; index={}
        for i in range(n):
            if v in index:
                begin=index[v]
                return history[begin+(n-begin)%(i-begin)]
            index[v]=i
            history.append(v)
            v=max(0,((v+step)&65535)-armor)
        return v
    vals=[lane(i+1,d,a) for i,(d,a) in enumerate(zip([17,19,23,29,31,37,41,43],[3,5,7,11,13,17,19,23]))]
    total=sum(v*(3 if i>=4 else 1)<<(16*(i%4)) for i,v in enumerate(vals))
    return (total+2**63)%2**64-2**63
def external(command):
    p=subprocess.run(command,cwd=work,input=b'',capture_output=True,timeout=45)
    assert not p.returncode,(command,p.stderr[:300])
    return p.stdout
def binary(tag,timed,number):
    dst=work/(tag+'-'+str(int(timed))+'-'+str(number)+suffix)
    if tag in ('cpp','asm_call','asm_inline'):
        source=bench/('feedback.cpp' if tag=='cpp' else 'feedback.S')
        cfg=[] if tag=='cpp' else ['-DLEAF']+(['-DBARE'] if tag=='asm_inline' else [])
        # Name the object explicitly. A random temporary assembly object
        # may otherwise leak its name into the ELF symbol table.
        obj=work/(tag+'-kernel.o')
        compile_cmd=['g++',*flags,*cfg,'-c',source,'-o',obj]
        command=['g++',*flags,*cfg,*(['-DTIMED'] if timed else []),bench/'clock.cpp',obj,'-o',dst]
        start=time.perf_counter_ns()
        external(compile_cmd)
        external(command)
        elapsed=time.perf_counter_ns()-start
    else:
        series,policy=tag.split('_')
        path=bench/(series+'.gy')
        command=[compilers[policy],'build',path,'-o',dst,*(['--timed'] if timed else [])]
        start=time.perf_counter_ns()
        p=invoke(command,work)
        elapsed=time.perf_counter_ns()-start
        assert json.loads(p.stdout)=={'ok':True}
    return dst,elapsed
def measure(program,n,timed):
    cmd=[program,str(n)]
    start=time.perf_counter_ns()
    p=invoke(cmd,work)
    process=time.perf_counter_ns()-start
    lines=p.stdout.splitlines()
    assert len(lines)==1+int(timed) and int(lines[0])==expected[n],(program,n,p.stdout,expected[n])
    if not timed: return process
    ticks,freq=map(int,lines[1].split())
    assert ticks>=0 and freq>0
    return ticks,freq
def digest(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def quartiles(samples):
    xs=sorted(samples)
    def value(p):
        x=(len(xs)-1)*p
        i=int(x)
        return round(xs[i]+(xs[min(i+1,len(xs)-1)]-xs[i])*(x-i),6)
    return [value(p) for p in (.25,.5,.75)]
def command_data():
    meta={'target':host,'os':platform.system()+' '+platform.release(),'iterations':args.size,
          'lanes':8,'repeat':args.repeat,'hash':digest(cc),'checksum':expected[args.size],
          'timing':'compile and process ms for ordinary binaries, compute ms from a separate timed binary after one warm call',
          'columns':['compile_ns','process_ns','ticks','ticks_per_second'],'orderSeed':67319}
    if win: meta['cpu']=os.environ.get('PROCESSOR_IDENTIFIER','unreported')
    else:
        info=Path('/proc/cpuinfo').read_text()
        meta['cpu']=next((l.split(':',1)[1].strip() for l in info.splitlines() if l.startswith('model name')),'unreported')
    if args.cpp:
        meta['reference']=external(['g++','--version']).decode().splitlines()[0]
        meta['flags']=flags
    return meta
with TemporaryDirectory(prefix='perf-',dir=root/'build') as tmp:
    work=Path(tmp)
    compilers=variants(work)
    tags=[s+'_'+profile for s in ('feedback','packed') for profile in profiles]+['scalar_resident']
    if args.cpp: tags+=['cpp','asm_call','asm_inline']
    rng=random.Random(67319)
    expected={n:checksum(n) for n in {0,1,65537,args.size}}
    meta=command_data()
    traces={tag:[] for tag in tags}
    measured={}
    ordinary={}
    code_info={}
    for tag in tags:
        ordinary[tag]=binary(tag,False,'base')[0]
        measured[tag]=binary(tag,True,'timed')[0]
        for n in expected:
            measure(ordinary[tag],n,False)
        measure(measured[tag],args.size,True)
        if tag.startswith(('feedback_','packed_')):
            info=inspect_loop(ordinary[tag],code)
            assert info['leafBytes']==9 and info['loopBytes']
            if tag.endswith('_resident'):
                assert info['loopBytes']<=24 and info['calls']==0
            code_info[tag]=info
        elif tag in ('asm_call','asm_inline','cpp'):
            image=ordinary[tag].read_bytes()
            if tag=='asm_call': assert code+b'\xc3' in image
            if tag=='asm_inline': assert code in image
            assembly=external(['objdump','-d','-M','intel',ordinary[tag]]).decode()
            assert 'paddw' in assembly and 'psubusw' in assembly
            code_info[tag]={'imageBytes':len(image),'asm':[l.strip() for l in assembly.splitlines()
                            if any(k in l for k in ('paddw','psubusw','step_leaf'))]}
    order=[]
    for i in range(args.repeat):
        deck=tags[:]; rng.shuffle(deck)
        order.append(deck)
        for tag in deck:
            exe,elapsed=binary(tag,False,i)
            assert digest(exe)==digest(ordinary[tag]),('nondeterministic',tag)
            total=measure(exe,args.size,False)
            ticks,freq=measure(measured[tag],args.size,True)
            traces[tag].append([elapsed,total,ticks,freq])
            release_executable(exe)
    stats={tag:{'build':quartiles([r[0]/1e6 for r in data]),
                'process':quartiles([r[1]/1e6 for r in data]),
                'compute':quartiles([r[2]*1000/r[3] for r in data])} for tag,data in traces.items()}
    result=dict(metadata=meta,quartiles_ms=stats,code=code_info,raw=traces,order=order)
    if args.save:
        with args.save.open('x',encoding='utf8',newline='\n') as f: f.write(json.dumps(result,separators=(',',':'))+'\n')
    print('META '+json.dumps(meta))
    for tag in tags: print('RAW '+json.dumps([tag,traces[tag]],separators=(',',':')))
    print('CODE '+json.dumps(code_info,separators=(',',':')))
    print('ORDER '+json.dumps(order,separators=(',',':')))
    print('SUMMARY '+json.dumps(stats,separators=(',',':')))
