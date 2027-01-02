"""Measure whether unrelated text and recursion change the same loop.

Build outside the timing interval. Each sample includes one fresh process.
Use --peer to interleave another compiler that accepts the same source.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
from random import Random
import statistics
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter_ns

ROOT=Path(__file__).resolve().parents[1]
WIN=os.name=='nt'
COMPILER=ROOT/'build'/('gyeol.exe' if WIN else 'gyeol-linux-x64')
KINDS=('mix','guard','read','vector')
VARIANTS=('base','cache','recursive','both')


def program(kind,cache,stack):
    fn='fn mix(n:i64)->i64 {return (n^(n>>>15))*77+17;}\n' if kind=='mix' else 'fn mix(n:i64)->i64 {if n<0 {return n+129;} return n-97;}\n'
    if stack:fn+='fn countdown(n:i64)->i64 {if n<=0 {return n;} return countdown(n-1)+1;}\n'
    if cache:fn+='fn sample(t:str)->str {return str_slice(t,0,1);}\n'
    if kind=='vector': fn+='fn item(v:vec[i64],i:i64)->i64 {return v[i];}\n'
    expr={'mix':'mix(total+i)','guard':'mix(total+i)','read':'total+v[i&1023]','vector':'total+item(v,i&1023)'}[kind]
    body='vec v:i64; for j in 0..1024 {vec_push(v,j^71);}' if kind in ('read','vector') else ''
    # Exercise reachable branches separately from the timed inputs.
    slow=('if n<0 {return countdown(-n);}' if stack else '')+('if n==0 {return byte_len(sample("가나"));}' if cache else '')
    return fn+'fn main(n:i64)->i64 {'+slow+body+'var total=0;for i in 0..n {total='+expr+';}return total;}\n'

def oracle(kind,n):
    if kind in ('read','vector'):
        return n//1024*sum(range(1024))+sum(j^71 for j in range(n%1024))
    total=0
    mask=(1<<64)-1
    for i in range(n):
        x=(total+i)&mask
        if kind=='guard':
            total=x+129 if x>>63 else x-97
        else:
            total=(x^(x>>15))*77+17
    return (total+(1<<63))%(1<<64)-(1<<63)


def run(cmd):
    p=subprocess.run(cmd,capture_output=True,timeout=90)
    if p.returncode:
        raise RuntimeError((cmd,p.returncode,p.stdout[:500],p.stderr[:500]))
    return p.stdout


def prepare(work,compiler,label,*,historical=False):
    command=[compiler] if historical else [compiler,'dev']
    out={}
    for kind in KINDS:
        for index,variant in enumerate(VARIANTS):
            key=label+'-'+kind+'-'+variant
            src=work/(key+'.gy')
            exe=work/(key+('.exe' if WIN else ''))
            src.write_bytes(program(kind,index&1,index&2).encode())
            run([*command,'build',src,'-o',exe])
            functions=json.loads(run([compiler,'inspect',src,'--json']))['functions']
            meta=next(f['machine'] for f in functions if f['name']=='main')
            for n,expected in [(0,3 if index&1 else 0),(-7,7 if index&2 else 0),(1049,oracle(kind,1049))]:
                got=int(run([exe,str(n)]))
                if got!=expected:
                    raise AssertionError((key,n,got,expected))
            out[key]=(exe,kind,meta)
    return out


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--peer',type=Path)
    parser.add_argument('--iterations',type=int,default=2000000)
    parser.add_argument('--rounds',type=int,default=9)
    args=parser.parse_args()
    if min(args.iterations,args.rounds)<1:
        parser.error('use positive iteration and round counts')
    compilers={'current':COMPILER}
    if args.peer:
        compilers['peer']=args.peer.resolve()
    expected={k:oracle(k,args.iterations) for k in KINDS}
    with TemporaryDirectory(dir=ROOT/'build') as folder:
        jobs={}
        for label,compiler in compilers.items():
            jobs.update(prepare(Path(folder),compiler,label,historical=label=='peer'))
        order=list(jobs)
        rng=Random(310031)
        samples={name:[] for name in order}
        n=str(args.iterations)
        for epoch in range(args.rounds+1):
            rng.shuffle(order)
            for key in order:
                exe,kind,meta=jobs[key]
                start=perf_counter_ns()
                got=run([exe,n])
                elapsed=perf_counter_ns()-start
                if int(got)!=expected[kind]:
                    raise AssertionError((key,got,expected[kind]))
                if epoch:
                    samples[key].append(elapsed/args.iterations)
        rows={}
        for key,seq in sorted(samples.items()):
            meta=jobs[key][2]
            rows[key]=dict(nsPerIteration=statistics.median(seq),samples=seq,
                           textLoops=meta['lifetimes']['textLoops'],ir=meta['ir'])
        print(json.dumps(dict(iterations=args.iterations,rounds=args.rounds,
             compilers={k:hashlib.sha256(c.read_bytes()).hexdigest() for k,c in compilers.items()},
             results=rows)))
if __name__=='__main__':
    main()
