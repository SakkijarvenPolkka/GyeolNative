"""Replay identical generated strict expressions on supplied compiler binaries."""
import argparse
import collections
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
suffix = '.exe' if os.name == 'nt' else ''
built = root/'build'/('gyeol.exe' if suffix else 'gyeol-linux-x64')

def expression(rng, leaves):
    if leaves == 1:
        if rng.randrange(4):
            return rng.choice([('x','x0'),('y','x1')])
        n=str(rng.randrange(0,32))
        return n,n
    cut = rng.randrange(1, leaves)
    a,ar = expression(rng,cut)
    b,br = expression(rng,leaves-cut)
    ops = [('+','add'),('-','sub'),('^','bxor'),('&','band'),('|','bor')]
    # Keep the references inside the older signed 32-bit domain.
    if leaves == 2: ops.extend([('*','mul')]*4)
    op,ref=rng.choice(ops)
    return '('+a+op+b+')', ref+'('+ar+','+br+')'

def replay(work, source, exe, name):
    output = work/(name+'.json')
    child = subprocess.run([exe,'proof',source,'-o',output],capture_output=True,timeout=20)
    if child.returncode:
        err=json.loads(child.stdout)
        if err['code']!='S325' or output.exists():
            raise RuntimeError((exe,source.read_text(),err))
        return 0
    report=json.loads(output.read_bytes())['exports'][0]
    output.unlink()
    if report['arithmetic']!='exhaustive':
        raise RuntimeError(report)
    return len(bytes.fromhex(report['hex']))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--baseline',type=Path,required=True)
    p.add_argument('--previous',type=Path,required=True)
    p.add_argument('--compiler',type=Path,default=built)
    p.add_argument('--count',type=int,default=6000)
    p.add_argument('--seed',type=int,default=220123)
    p.add_argument('--out',type=Path,required=True)
    args=p.parse_args()
    rng=random.Random(args.seed)
    hist=collections.Counter()
    misses=[]
    sizes=[0]*3
    with tempfile.TemporaryDirectory(dir=root/'build') as d:
        work=Path(d)
        compilers={}
        for k,b in [('baseline',args.baseline),('previous',args.previous),('current',args.compiler)]:
            compilers[k]=shutil.copyfile(b,work/(k+suffix))
            compilers[k].chmod(0o755)
        versions={k:subprocess.check_output([b,'--version']).decode().strip() for k,b in compilers.items()}
        source=work/'leaf.gy'
        for i in range(args.count):
            expr,ref=expression(rng,rng.randint(6,15))
            src=('@spec {result:'+ref+'}\n'
                 '@machine_contract {target:x86_64 max_bytes:512 range0:0 7 range1:0 7}\n'
                 'fn calc(x:i64,y:i64)->i64{return '+expr+';}\n')
            source.write_text(src,encoding='ascii')
            results=[replay(work,source,b,k) for k,b in compilers.items()]
            key=''.join('1' if n else '0' for n in results)
            hist[key]+=1
            if all(results):
                sizes=[a+b for a,b in zip(sizes,results)]
            if key in ('100','010','110'):
                misses.append(dict(index=i,source=src,bytes=results))
            if (i+1)%500==0: print(i+1,dict(hist),flush=True)
    evidence=dict(seed=args.seed,count=args.count,versions=versions,
                  order=list(compilers),accepted=dict(hist),commonBytes=sizes,
                  regressions=misses)
    with args.out.open('x',encoding='utf8') as f:
        json.dump(evidence,f,indent=2)
        f.write('\n')
    print(dict(hist),sizes,'regressions',len(misses))

if __name__=='__main__':
    main()
