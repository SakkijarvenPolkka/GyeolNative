"""Bitwise scalar FMA, elementary functions and fail-closed range checks."""
from copy import deepcopy
import json
import re
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_auto import Suite, TARGETS
from variants import cc, host, invoke, root, suffix


def bits(w, number):
    f, i = ('f','I') if w == 32 else ('d','q')
    return struct.unpack('<'+i, struct.pack('<'+f, number))[0]


def sample(suite, target, name, count):
    src = (root/'examples'/('scalar_'+name+'.gy')).read_text('ascii')
    files = suite.compile(src, target)
    verdict = suite.replay(files, manifest=True, version=6)
    assert len(verdict['exports']) == count
    assert all(row['arithmetic']=='bitvector' and row['cases']==0 for row in verdict['exports'])
    doc = json.loads(files['proof'].read_bytes())
    for row in doc['exports']:
        raw = bytes.fromhex(row['hex'])
        at = row['offset']
        assert files['object'].read_bytes()[at:at+len(raw)] == raw
        assert raw in files['build'].read_bytes()
        assert row['proof']['calls'] == row['proof']['branches'] == row['proof']['spills'] == 0
        suite.counts['physical'] += 1
    if name=='math' and target==host:
        out = invoke([files['build']],suite.work).stdout
        assert list(map(int,out.split()))==[1381773,3411428]
        suite.counts['executed'] += 2
    if name=='fused':
        for idx,token in enumerate(['c4e2f1b9c2','c4e271b9c2']):
            row=doc['exports'][idx]
            assert row['hex'].count(token)==1
            # Entry moves and the three source transfers precede FMA.
            symbol='fn '+row['symbol']
            limit=src.replace(symbol,'@machine_contract { target:x86_64 max_bytes:128 max_instructions:6 }\n'+symbol)
            fail=suite.compile(limit,target,('proof',),'max_instructions')['failure']
            assert fail['instruction']==('vfmadd231sd' if idx==0 else 'vfmadd231ss'), fail
            for offset in range(5):
                bad=deepcopy(doc)
                flip=bytearray.fromhex(token)
                flip[offset]^=1
                bad['exports'][idx]['hex']=row['hex'].replace(token,flip.hex())
                path=suite.work/'wrong.json'
                path.write_text(json.dumps(bad),'ascii')
                refused=suite.cmd([suite.checker,path.name],1)
                assert refused['reason']=='invalid_leaf',refused
                suite.counts['rejectedBytes'] += 1


def fused(suite, w):
    # (1+u)*(1-u)-1 leaves an exactly representable negative residual.
    # Splitting the multiply and add loses it on both formats.
    e = 13 if w==32 else 27
    u = 2.0**-e
    a,b,c = [bits(w,v) for v in [1+u,1-u,-1.0]]
    ranges = ' '.join(f'range{i}:{v} {v}' for i,v in enumerate([a,b,c]))
    src = f"""@spec {{ {ranges} result:f{w}fma(x0,x1,x2) }}
fn test(x:f{w},y:f{w},z:f{w})->f{w} {{return fma(x,y,z);}}
fn main()->i64 {{return 0;}}
"""
    files=suite.compile(src,host)
    assert suite.replay(files,manifest=True,version=6)['exports'][0]['cases']==1
    failure=suite.compile(src.replace('fma(x,y,z)','x*y+z'),host,reason='spec_mismatch')['failure']
    assert failure['inputs']==[a,b,c] and failure['actual']==0 and failure['expected']==bits(w,-u*u),failure
    # Reuse both factors, keep the pair live over a nested consumer.
    nested=src.replace('fma(x,y,z)','fma(x,y,fma(x,y,z))').replace('fma(x0,x1,x2)',f'fma(x0,x1,f{w}fma(x0,x1,x2))')
    suite.replay(suite.compile(nested,host))
    bad=src.replace('fma(x0,x1,x2)','fma(x0,x1)')
    reject_source(suite,bad,'S357')


def reject_source(suite, src, code):
    unit=suite.work/'bad.gy'
    unit.write_text(src,'ascii')
    out=suite.work/'absent.json'
    data=suite.cmd([cc,'dev','proof',unit,'-o',out],1)
    assert data['code']==code and not out.exists(),data
    suite.counts['refused']+=1


def unary(suite, w, op):
    def unit(lo,hi):
        return (f'@spec {{range0:{lo} {hi} result:f{w}{op}(x0)}}\n'
                f'fn test(x:f{w})->f{w} {{return {op}(x);}}\nfn main()->i64 {{return 0;}}\n')
    hi=bits(w,2.0)
    lo=bits(w,0.5 if op=='log' else -1.0)
    baseline=unit(lo,lo+3)
    files=suite.compile(baseline,host)
    assert suite.replay(files)['exports'][0]['cases']==4
    altered=baseline.replace(f'return {op}(x);','return x;')
    suite.compile(altered,host,reason='spec_mismatch')
    suite.compile(unit(hi,hi+1),host,reason='spec_domain')
    suite.compile(unit(0,hi+1),host,('proof',),'spec_domain')
    if op=='log':
        suite.compile(unit(lo-1,lo),host,('proof',),'spec_domain')
    else:
        negative=unit(bits(w,-0.0),bits(w,-2.0))
        suite.replay(suite.compile(negative,host,('proof','object')))
    reject_source(suite,baseline.replace('(x0)','(x0,x0)'),'S357')
    reject_source(suite,baseline.replace('result:', 'proof:poly result:'),'S357')


def independent_runtime(suite):
    # A shipped checker executable is sufficient. Build in an isolated copy
    # with no checker source, and reorder every software operation number.
    work = suite.work
    isolated = work / 'isolated'
    for name in ('bootstrap/portable_scalar.py', 'src/scalar_round.gy', 'src/scalar_fma.gy'):
        path = isolated / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes((root/name).read_bytes())
    runtime = (root / 'portable_math.gy').read_text('ascii')
    tags = ('ATAN','ATANH','SIN','COS','EXP','DECAY','LOG')
    pattern = r'(?m)^(const PM_(?:' + '|'.join(tags) + r') = )(\d+);'
    # Leave scratch offsets unchanged. Nonconsecutive odd numbers expose
    # any reliance on parity, ordinal differences, or enum ordering.
    values = iter(2*k+1 for k in reversed(range(len(tags))))
    variant, count = re.subn(pattern, lambda m: m[1]+str(next(values))+';', runtime)
    assert count == len(tags)
    (isolated / 'portable_math.gy').write_text(variant, 'ascii')
    source = root / 'examples/scalar_portable.gy'
    for label, folder in [('baseline',root), ('permuted',isolated)]:
        output = work / (label + suffix)
        result = suite.cmd([sys.executable, '-IBS', folder / 'bootstrap/portable_scalar.py',
                            source, '--dev', '--compiler', cc, '--checker', suite.checker, '-o', output])
        assert result['ok'] and result['scope']=='portable-image' and not result['objectCompared']
        actual = invoke([output], work).stdout
        if label=='baseline':
            assert len(actual.split())==2
            expected = actual
        else:
            assert actual==expected
            suite.counts['runtimePermutation'] += 1


if __name__=='__main__':
    if not __debug__: raise SystemExit('enable assertions')
    with TemporaryDirectory(dir=root/'build',prefix='math-') as d:
        suite=Suite(Path(d))
        independent_runtime(suite)
        for target in TARGETS:
            sample(suite,target,'fused',2)
            sample(suite,target,'math',8)
        for width in [32,64]:
            fused(suite,width)
            for name in ['sin','cos','exp','log']:
                unary(suite,width,name)
        print(json.dumps(dict(passed=sum(suite.counts.values()),**suite.counts)))
