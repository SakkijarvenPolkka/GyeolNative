"""Stress MASK/SHR proofs under rebinding, signed overflows, loops and changing effective shift counts."""
from pathlib import Path as P
from random import Random
import sys, subprocess as sp, tempfile, json
import argparse
p=argparse.ArgumentParser()
p.add_argument('--baseline',type=P,required=True)
p.add_argument('--compiler',type=P,default=P('build/gyeol-linux-x64'))
o=p.parse_args()
r=Random(9842)
MIN=-(1<<63);MAX=(1<<63)-1
values=[MIN,MIN+1,-129,-64,-17,-1,0,1,7,8,9,12,13,15,16,17,31,32,63,64,127,128,255,256,257,MAX-1,MAX]
amounts=[MIN,-128,-67,-64,-63,-1,0,1,17,53,56,57,59,62,63,64,65,129,254,MAX]
ops=['+','-','*','>>>','&','|','^','<<','>>']
def expr(depth):
 if depth==0:return r.choice(('x','k',f'({r.choice(amounts)})',f'({r.choice(values)})'))
 return f'({expr(depth-1)}{r.choice(ops)}{expr(depth-1)})'
checks=traps=0
with tempfile.TemporaryDirectory() as d:
 folder=P(d)
 for batch in range(5):
  programs=[]
  for k in range(24):
   n=r.choice([1,2,7,8,9,13,16,17,31,32,127,129,255,256,257])
   i=expr(2)
   variant=(k+batch)%5
   if variant==0:i=f'({i}&{r.choice((n,n-1,n+1))})'
   if variant==1:i=f'({i}>>>{r.choice(amounts)})'
   if variant==2:i=f'(({i}>>>x)&{r.choice((n,n-1,n+1))})'
   if variant==3:i=f'((x&{r.choice((n,n-1,n+1))})+{i})'
   a='var' if variant==3 else 'let'
   reuse='idx=x;' if a=='var' else ''
   programs.append(f'fn f{k}(x:i64)->unit{{var arr=[0;{n}];let k=x&15;let temp={i};{a} idx=temp;if x<0{{let idx2=x&{n-1};arr[idx2]=idx;}}{reuse}arr[idx]=idx;print(arr[idx]);}}')
  src=folder/'fuzz.gy'
  src.write_text(''.join(programs)+'fn main(x:i64,which:i64)->unit{'+''.join(f'if which=={k}{{f{k}(x);}}' for k in range(len(programs)))+'}')
  bins=[folder/'old',folder/'new']
  for cc,exe in zip([o.baseline,o.compiler],bins):
   result=sp.run([cc,'build',src,'--force','-o',exe],capture_output=True,timeout=30)
   assert result.returncode==0,(src,result)
  for k in range(len(programs)):
   for x in values+[r.randrange(MIN,MAX+1) for _ in range(4)]:
    outputs=[]
    for exe in bins:
     result=sp.run([exe,str(x),str(k)],capture_output=True,timeout=5)
     outputs.append((result.returncode,result.stdout,result.stderr))
    assert outputs[0]==outputs[1],(x,k,programs[k],outputs)
    assert outputs[0][0] in (0,2),outputs
    traps+=outputs[0][0]==2
    checks+=1
print(json.dumps(dict(cases=120,executions=checks,traps=traps,seed=9842)))
