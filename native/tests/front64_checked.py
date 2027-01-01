"""Exercise actual Gyeol size and rel32 routines, with no large allocations.

Run in native/ with a pinned evaluator. Pass --native path/to/native for
the source under test. --layout requires the reviewed arena/link API.
The host cell protocol supplies a single relocation and records writes.
A seeded symbol isolates the resolver from the binding policy.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from front64_lanes import DRIVER, declaration, run
from front64_oracle import LO, HI, LAYOUT as IMAGE, outcome, relative32, layout, vectors, vicinity

RELOCATIONS=('hs_bind','hs_lookup','hs_fail','hs_limit','hs_dword','hs_resolve')
ARENA=('arena_fits','arena_end','arena_grow')
LINK=('link_u32','link_align','link_status','link_table_bytes')
I32=(1<<31)-1
CODE=1<<30

HOST=r"""
fn write_word(at:i64,value:i64)->i64 {print(3);print(at);print(value);return 0;}
fn main(bind:i64,target:i64,slot:i64,unused:i64)->unit {
    _ = read_cell(); _ = read_cell();
    var status=0;
    if bind!=0 {status=hs_bind(slot,target);}
    if status>=0 {status=hs_resolve();}
    print(9);print(status);
}
"""

ARITH=r"""
fn main(count:i64)->unit {
    var i=0;
    while i<count {
        let op=read_cell(); let a=read_cell(); let b=read_cell(); let c=read_cell(); let d=read_cell();
        var status=-2;
        if op==1 {if arena_fits(a,b,c,d){status=1;}else{status=0;}}
        if op==2 {status=arena_end(a,b,c,d);}
        if op==3 {status=arena_grow(a,b,c);}
        if op==4 {if link_u32(a){status=1;}else{status=0;}}
        if op==5 {status=link_align(a,b,c);}
        if op==6 {status=link_status(a,b,c);}
        if op==7 {status=link_table_bytes(a);}
        print(status);
        i=i+1;
    }
}
"""


def probe(opts,names,driver,key,log):
    sources={k:(opts.native/'src'/(k+'.gy')).read_bytes().decode()
             for k in ('arena','link','host_scan')}
    methods={name:declaration(sources[file],name) for file,items in names for name in items}
    # Extract the actual row and alignment helpers as the host evolves.
    # Keep write_word/get/put in the sparse test host. The arithmetic
    # oracle below is independent of these definitions.
    available={m[2]:(text,m[1]) for text in sources.values()
               for m in re.finditer(r'^(fn|struct) (\w+)\b',text,re.M)}
    pending=list(methods)
    while pending:
        name=pending.pop()
        for called in re.findall(r'\b(\w+)\(',methods[name]):
            if called in available and called not in methods:
                source,kind=available[called]
                methods[called]=declaration(source,called,kind)
                pending.append(called)
    body='\n'.join(methods.values())+'\n'+driver
    required=set(re.findall(r'\b[A-Z][A-Z0-9_]*\b',body))
    required.update(('C_SYSTEM_TARGET','C_H_BAD','C_H_CODE','C_H_TEXT','C_H_RELOCS',
                     'A_H_FIXUPS','A_H_SYMBOLS'))
    definitions={}
    for text in sources.values():
        for m in re.finditer(r'^const (\w+)\s*=\s*(-?\d+);',text,re.M):
            if m[1] in required:
                definitions[m[1]]=m[0],int(m[2])
    text='\n'.join(row[0] for row in definitions.values())+'\n'+body
    path=opts.out/(key+'.gy')
    path.write_bytes(text.encode())
    exe=opts.out/(key+('.exe' if sys.platform=='win32' else '.elf'))
    for command in (['check',path,'--json'],['build',path,'-o',exe]):
        p=subprocess.run([opts.compiler,*command],capture_output=True,timeout=60,cwd=opts.out)
        assert p.returncode==0 and not p.stderr and json.loads(p.stdout)['ok'],(command,p.stdout,p.stderr)
    log['methods'].update({name:sha256(code.encode()).hexdigest() for name,code in methods.items()})
    log['probes'][key]=sha256(path.read_bytes()).hexdigest()
    return exe,{name:info[1] for name,info in definitions.items()}


def relocations(opts,log):
    driver=DRIVER[:DRIVER.index('fn fix(')]+HOST
    exe,c=probe(opts,[('host_scan',RELOCATIONS)],driver,'rel32',log)
    # x64 file offset of the 4-byte field, not the start of the instruction.
    text=128
    end_limit=IMAGE if 'K_LAYOUT_BYTES' in c else I32
    entries=[]
    for delta in vicinity(-I32-1,0,I32):
        field=max(text,text+1-4096-4-delta)
        target=4096+field-text+4+delta
        entries.append((field,field+4,target))
    entries.extend((text,text+4,t) for t in (LO,-1,0,1,I32,I32+1,(1<<32)-1,1<<32,HI))
    entries.extend([(text-1,text+4,1),(text,text+3,1),(HI-1,end_limit,1),
                    (end_limit-4,end_limit,I32),(end_limit-3,end_limit,I32),
                    (end_limit-4,end_limit,end_limit),(text,LO,1)])
    # The relative field can fit even when applying the section RVA
    # would put the next instruction one byte past the i64 boundary.
    last = HI-4096-4+text
    for field in (last-1,last,last+1):
        entries.extend((field,field+4,t) for t in (HI,HI-I32-1,HI-I32-2))
    # Original hosts refer to the row directly. Newer hosts store a
    # one-based ID and place rows after a table of hash buckets.
    slot=c['A_H_SYMBOLS']
    first=slot
    setup={}
    if 'hs_symbol_row' in log['methods']:
        slot=1
        first+=c['N_H_SYMBOLS']
        setup[c['C_H_SYMBOL_COUNT']]=1
    for bind in (0,1):
        for field,code,target in entries:
            memory={**setup,c['C_SYSTEM_TARGET']:1,c['C_H_RELOCS']:1,c['A_H_FIXUPS']:field,
                    c['A_H_FIXUPS']+1:slot,c['C_H_TEXT']:text,c['C_H_CODE']:code}
            if not bind:
                memory[first+2]=target
            writes=[]
            result=run(exe,bind,target,slot,0,memory=memory,fixes=writes)
            after=4096+field-text
            delta=outcome(relative32,after,4,target)
            valid=(target>0 and (not bind or target<=end_limit) and field>=text and
                   field+4<=min(code,end_limit) and delta['ok'])
            expected=[0,False,[[field,delta['value']['delta']]]] if valid else [-1,True,[]]
            actual=[result,memory.get(c['C_H_BAD'],0)!=0,writes]
            log['rows'].append(dict(area='bound-rel32' if bind else 'seeded-rel32',
                                    args=[field,code,target],reference=delta,
                                    expected=expected,actual=actual,ok=actual==expected))


def numbers():
    limits=[0,1,1<<22,1<<26,CODE,1<<31,(1<<32)-1,1<<32,HI]
    for limit in limits:
        for width in (-1,0,1,3,8,4096,1<<32,HI):
            roots=[0,1,limit//max(1,width),HI//max(1,width)]
            for count in vicinity(*roots):
                if count>HI:
                    continue
                for base in sorted({LO,-1,0,7,limit//2,limit,HI}):
                    args=base,count,width,limit
                    end=base+count*width
                    valid=min(base,count)>=0 and width>0 and end<=limit
                    yield 1,args,int(valid)
                    yield 2,args,end if valid else -1
        for n in sorted({LO,-1,0,1,limit//2,limit-1,limit,min(HI,limit+1),HI}):
            for step in (-1,0,1,3,8,4096,HI):
                aligned=((n+step-1)//step)*step if step>0 and n>=0 else -1
                yield 5,(n,step,limit),aligned if aligned<=limit else -1
            for capacity in sorted({-1,0,1,3,limit//2,limit,HI}):
                # Current growth contract doubles a positive capacity and
                # clamps the last step. Use a logarithm, no iterative doubling.
                expected=-1
                if 0<=capacity<=limit and 0<=n<=limit:
                    expected=capacity
                    if capacity<n:
                        unit=max(1,capacity)
                        expected=min(limit,unit << ((n-1)//unit).bit_length())
                yield 3,(capacity,n,limit),expected
    for x in (LO,-1,0,1,*vicinity(1<<31,(1<<32)-1),HI):
        yield 4,(x,),int(0<=x<1<<32)
    for row in vectors():
        if row['op']=='layout' and max(row['args'])<=HI:
            yield 6,row['args'],0 if row['verdict']=='fits' else 411
    for operands in ((CODE,HI,HI),(CODE,-1,0),(1,0,-1),(LO,0,0),(0,0,HI),
                     (CODE,CODE-1,1),(CODE,CODE-1,2),(HI,0,0)):
        yield 6,operands,0 if layout(*operands)=='fits' else 411
    for words in [LO,-1,0,1,*vicinity(512,(IMAGE//4096)*512,IMAGE//8,1<<31,1<<32,HI//8),HI]:
        size=4096*max(1,(words*8+4095)//4096)
        yield 7,(words,),size if words>=0 and size<=IMAGE else -1


def arithmetic(opts,log):
    driver=DRIVER[:DRIVER.index('fn get(')]+ARITH
    exe,_=probe(opts,[('arena',ARENA),('link',LINK)],driver,'arithmetic',log)
    rows=list(numbers())
    for first in range(0,len(rows),128):
        block=rows[first:first+128]
        data=''.join(str(x)+'\n' for op,args,_ in block for x in (op,*args,*([0]*(4-len(args)))))
        p=subprocess.run([exe,str(len(block))],input=data.encode(),capture_output=True,timeout=30,cwd=opts.out)
        assert p.returncode==0 and not p.stderr,(first,p.returncode,p.stderr)
        got=list(map(int,p.stdout.splitlines()))
        assert len(got)==len(block),(first,len(got))
        for (op,args,expected),actual in zip(block,got):
            log['rows'].append(dict(area=(ARENA+LINK)[op-1],args=args,expected=expected,
                                    actual=actual,ok=actual==expected))


def main(opts):
    opts.out.mkdir(parents=True)
    log=dict(compiler=sha256(opts.compiler.read_bytes()).hexdigest(),layout=opts.layout,
             methods={},probes={},rows=[])
    relocations(opts,log)
    if opts.layout:
        arithmetic(opts,log)
    failures=[r for r in log['rows'] if not r['ok']]
    log.update(ok=not failures,failures=len(failures))
    assert sha256(opts.compiler.read_bytes()).hexdigest()==log['compiler']
    (opts.out/'report.json').write_bytes((json.dumps(log,separators=(',',':'))+'\n').encode())
    print(json.dumps(dict(rows=len(log['rows']),failures=len(failures),first=failures[:2])))
    return int(bool(failures))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native',type=Path,default=Path.cwd())
    parser.add_argument('--compiler',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--layout',action='store_true')
    opts=parser.parse_args()
    if not __debug__ or opts.out.exists():
        parser.error('enable Python assertions and choose a fresh output directory')
    opts.out,opts.compiler,opts.native=opts.out.resolve(),opts.compiler.resolve(),opts.native.resolve()
    raise SystemExit(main(opts))
