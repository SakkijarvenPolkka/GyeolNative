"""Compare 589 mutations and 396 additional edits with and without @spec.

The optional C runner in link_kernels.py executes every legal control.
"""
from collections import Counter
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json, re, sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import cc,root,invoke,dev_success
from exports import changed_contract

OPS='movdqa pxor pcmpeqw paddw psubw paddusw psubusw pmullw pmulhuw por pand packuswb punpcklbw punpckhbw paddusb psubusb pavgb'.split()
SHIFTS='psrlw psraw psllw psrlq psllq'.split()
SHUFFLES=['pshuflw','pshufhw']

def mutations(lines,extra):
    for line,raw in enumerate(lines,1):
        spelling=raw.strip()
        m=re.fullmatch(r'(\w+) (.*);',spelling)
        if not m: continue
        op,body=m.groups()
        assert op in OPS+SHIFTS+SHUFFLES+['ld','st']
        args=body.split(', ')
        def make(new): return line,spelling,new
        if extra:
            yield make('')
            for hit in re.finditer(r'xmm[0-7]',spelling):
                for i in range(8):
                    reg='xmm'+str(i)
                    if hit.group()!=reg:
                        yield make(spelling[:hit.start()]+reg+spelling[hit.end():])
        for group in [OPS,SHIFTS]+([SHUFFLES] if extra else []):
            if op in group:
                for other in group:
                    if other!=op: yield make(f'{other} {body};')
        if op in OPS and not extra:
            for i in range(8):
                reg='xmm'+str(i)
                if reg!=args[1]: yield make(f'{op} {args[0]}, {reg};')
        if op in SHIFTS+SHUFFLES:
            n=int(args[-1])
            if extra: values=[n^(1<<j) for j in range(8)]
            elif op in SHIFTS: values=[n-1,n+1]
            else: values=[0,85,170,254,191,127]
            for k in values: yield make(spelling.rsplit(' ',1)[0]+f' {k};')

# The first digest freezes just the generated inputs, the second freezes
# the ordered independent replay outcomes. A digest is checked only after
# the run. No per-case answer is used to generate a program or its result.
FIXTURES={
    'kit': (589,'73241084f99b088f0a047f12dd673b5e4ff57c10d77ca63bc41fea0e304307e1',
           'b771efbc103885edf4463044bf57601bd0d1c663c7cb0c600565c518ea5bd10f'),
    'extra': (396,'cdf5655b2a34a15d578bdf56b662d4d33cd684f8982518200234370ca070e39c',
             '4adeb974a08d1af0a42975dc9526e2d32103fe859da0a6408ed7f9ca64393af2'),
}

def run_one(work,source,raw,tag):
    source.write_bytes(raw.encode('ascii'))
    obj=work/(tag+'.o')
    p=invoke([cc,'dev','object',source.name,'-o',obj.name],work,None)
    msg=json.loads(p.stdout)
    if p.returncode:
        assert not obj.exists() and msg['ok'] is False
        return msg,None
    assert msg==dev_success()
    data=obj.read_bytes()
    assert data[:4]==b'\x7fELF'
    return msg,data

def inspect_failure(report,want):
    d=report.get('contractFailure',{})
    if not want.startswith('spec_'):
        assert report['code']==want,report
        if want=='S324': assert d['reason']=='loop_requires_vector_path',d
        return
    assert report['code']=='S324' and d['reason']==want,d
    i=d['outputByte']
    assert d['pathBytes'] in (16,4) and 0<=i<d['pathBytes']
    assert d['instruction']==('movdqu' if d['pathBytes']==16 else 'movd')
    if want=='spec_dependency':
        allowed=(1<<i)|(1<<(i|3))
        assert d['allowedMask']==allowed and d['inputMask'] & ~allowed,d
        assert d['inputMask']<1<<d['pathBytes']
    else:
        c,a=d['c'],d['a']
        assert 0<=c<=255 and 0<=a<=255 and 0<=d['actual']<=255,d
        ref=a if i%4==3 else (c*a+127)//255
        assert d['expected']==ref and d['actual']!=ref,d

def check(work,record=None):
    lines=(root/'examples/premultiply_rgba8_asm.gy').read_text('ascii').splitlines()
    specs=[s for s in lines if s.startswith('@spec')]
    assert len(specs)==1
    seen=set()
    result={}
    source=work/'mutation.gy'
    for name,(size,digest,baseline) in FIXTURES.items():
        edits=[m for m in mutations(lines,name=='extra') if m not in seen]
        assert len(edits)==len(set(edits))==size
        assert sha256(json.dumps(edits,separators=(',',':')).encode()).hexdigest()==digest
        seen.update(edits)
        verdicts=[]
        for identifier,(number,old,new) in enumerate(edits,1):
            variant=lines.copy()
            assert variant[number-1].strip()==old
            variant[number-1]='            '+new
            raw='\n'.join(variant)+'\n'
            tag=f'{name}{identifier}'
            try:
                checked,data=run_one(work,source,raw,tag)
                control=raw.replace(specs[0],'')
                plain,obj=run_one(work,source,control,'control'+tag)
                failure=checked.get('contractFailure',{})
                if obj is None:
                    assert data is None and plain['code']==checked['code']
                    kind=plain['code']
                    assert kind in ('S324','S354','S356')
                    inspect_failure(checked,kind)
                else:
                    if data is None:
                        kind=failure['reason']
                        assert kind in ('spec_mismatch','spec_dependency'),failure
                        inspect_failure(checked,kind)
                    else:
                        assert changed_contract(obj,data)
                        kind='accepted'
                    if record is not None:
                        record(tag,control,obj,kind,failure)
                verdicts.append(kind)
            except Exception as exc:
                raise AssertionError((name,identifier,number,old,new)) from exc
        counts=dict(Counter(verdicts))
        assert sha256('\n'.join(verdicts).encode()).hexdigest()==baseline,(name,counts)
        result[name]=counts
    assert len(seen)==985
    return dict(passed=len(seen),**result)

if __name__=='__main__':
    with TemporaryDirectory(dir=root/'build',prefix='mutations-') as temp:
        print(json.dumps(check(Path(temp))))
