"""Regenerate arbitrary names, argument widths and slot pressure. Compare both
hosted compilers with a third independent wrapping-integer interpreter.
Usage: python3 home_differential.py BASELINE CANDIDATE [OUTPUT_DIRECTORY]"""
import pathlib, random, subprocess, sys, json, tempfile, hashlib
from pathlib import Path

def wrap(x):
    return (x+2**63)%2**64-2**63

def case(seed):
    rng=random.Random(seed)
    argn=rng.choice((0,1,3,4,5,7,8,9,12))
    count=rng.randrange(max(8,argn+5),42)
    initial=[rng.randrange(-999999,999999) for _ in range(count)]
    names=['v'+str(k) for k in rng.sample(range(10000),count)]
    name='compute'+str(seed)
    pre='fn '+name+'('+','.join(v+':i64' for v in names[:argn])+')->i64{\n'
    pre+=''.join('var '+names[k]+'='+str(initial[k])+';\n' for k in range(argn,count))
    # Every value has a use after the last loop, including displaced
    # locals and stack arguments from the two calling conventions.
    v=initial[:]
    for loop in range(3):
        lower,upper=rng.randrange(-2,3),rng.randrange(-1,10)
        inner=rng.randrange(1,6)
        dst=rng.randrange(max(7,argn),count)
        left,right=rng.sample(range(count),2)
        hot,src,other=names[dst],names[left],names[right]
        cold=rng.randrange(argn,min(count,argn+5))
        eq=names[cold]
        if loop==0:
            pre+=f'for i in {lower}..{upper} {{ {hot}={hot}+{src}; {eq}={eq}^({hot}+i); }}\n'
            for i in range(lower,upper):
                v[dst]=wrap(v[dst]+v[left])
                v[cold]=wrap(v[cold]^wrap(v[dst]+i))
        elif loop==1:
            pre+=f'''for k in {lower}..{upper} {{
  if k==1 {{continue;}}
  for t in 0..{inner} {{
    {hot}={hot}*{src};
    if t==3 {{break;}}
    {eq}={eq}-({hot}^{other});
    {hot}={hot}+{eq};
  }}
}}\n'''
            for k in range(lower,upper):
                if k==1:continue
                for t in range(inner):
                    v[dst]=wrap(v[dst]*v[left])
                    if t==3:break
                    v[cold]=wrap(v[cold]-(v[dst]^v[right]))
                    v[dst]=wrap(v[dst]+v[cold])
        else:
            pre+=f'''var cursor={lower};
while cursor<{upper} {{
    cursor=cursor+1;
    if cursor%2==0 {{{hot}={hot}-{src};}}
    else {{{eq}={eq}+{hot};}}
    {hot}={hot}+{other};
}}\n'''
            for k in range(lower+1,upper+1):
                if k%2==0:v[dst]=wrap(v[dst]-v[left])
                else:v[cold]=wrap(v[cold]+v[dst])
                v[dst]=wrap(v[dst]+v[right])
    pre+='var z=0;\n'+''.join('z=z*31+'+k+';\n' for k in names)+'return z;}\n'
    z=0
    for value in v:z=wrap(z*31+value)
    call='print('+name+'('+','.join(map(str,initial[:argn]))+'));\n'
    return pre,call,z

def run(baseline,candidate,output):
    hashes=hashlib.sha256()
    rows=[0,0]
    for batch in range(24):
        cases=[case(315220+batch*10+k) for k in range(10)]
        src=output/'homes.gy'
        src.write_text(''.join(s for s,c,z in cases)+'fn main()->unit{\n'+''.join(c for s,c,z in cases)+'}\n')
        hashes.update(src.read_bytes())
        expected=[z for s,c,z in cases]
        for kind,compiler in enumerate((baseline,candidate)):
            exe=output/('before' if kind==0 else 'after')
            subprocess.run([compiler,'build',src,'--force','-o',exe],cwd=output,stdout=subprocess.DEVNULL,check=True,timeout=15)
            got=list(map(int,subprocess.check_output([exe],cwd=output,timeout=5).split()))
            assert got==expected,(batch,kind,got,expected)
            if kind==1:
                meta=json.loads(subprocess.check_output([compiler,'inspect',src,'--json'],cwd=output,timeout=15))
                for f in meta['functions']:
                    ir=f['machine']['ir']
                    rows[0]+=ir['scheduledLoops']; rows[1]+=ir['unscheduledLoops']
    print(json.dumps(dict(cases=240,verified_executions=480,scheduled=rows[0],unscheduled=rows[1],first_seed=315220,source_sha256=hashes.hexdigest())))

if __name__=='__main__':
    if len(sys.argv) not in (3,4):raise SystemExit(__doc__)
    a,b=map(lambda p:Path(p).resolve(),sys.argv[1:3])
    if len(sys.argv)==4:
        target=Path(sys.argv[3]).resolve();target.mkdir(parents=True,exist_ok=True)
        run(a,b,target)
    else:
        with tempfile.TemporaryDirectory() as tmp:run(a,b,Path(tmp))
