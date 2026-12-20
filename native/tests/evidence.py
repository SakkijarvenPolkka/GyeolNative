"""Verify the published clocks, input identities, image sizes and hot loops."""
from pathlib import Path
from statistics import quantiles
from math import isclose
import json,re

docs=Path(__file__).resolve().parents[1]/'docs'
passed=rows=0
hosts={'linux','windows'}
compilers={host:set() for host in hosts}

def check_clocks(m,tags):
    global rows
    assert len(tags)==len(set(tags)) and set(tags)==set(m['raw'])==set(m['quartiles_ms'])
    assert re.fullmatch('[0-9a-f]{40}',m['measurement']['head'])
    for tag,samples in m['raw'].items():
        assert len(samples)==21 and all(len(row)==4 and all(type(v) is int for v in row)
                                      and min(row)>=0 and row[-1]>0 for row in samples)
        rows+=len(samples)
        series=zip(*((a/1e6,b/1e6,c*1000/d) for a,b,c,d in samples),strict=True)
        for name,data in zip(('build','process','compute'),series,strict=True):
            q=quantiles(data,n=4,method='inclusive')
            saved=m['quartiles_ms'][tag][name]
            assert len(saved)==3 and all(isclose(a,b,rel_tol=0,abs_tol=5.01e-7)
                                         for a,b in zip(q,saved)),(tag,name)

for host in sorted(hosts):
    for family in ['text','cursors','simd']:
        m=json.loads((docs/(host+'-'+family+'.json')).read_bytes())
        meta=m['metadata']
        assert meta['repeat']==21 and len(m['order'])==21
        if family=='simd':
            assert m['measurement']['source']=='bench/feedback.py'
            assert meta['columns']==['compile_ns','process_ns','ticks','ticks_per_second']
            assert meta['lanes']==8 and meta['iterations']==3000000
            assert meta['checksum']=='4765111716953519800'
            compilers[host].add(meta['hash'])
            tags={a+'_'+b for a in ['feedback','packed'] for b in ['resident','inline','abi']}
            for tag in tags:
                code=m['code'][tag]
                assert code['leafBytes']==9 and code['wrapperBytes']==(336 if tag.startswith('feedback') else 134)
                assert code['calls']==int(tag.endswith('_abi'))
                assert code['loopBytes']==len(bytes.fromhex(code['loopHex']))
                if tag.endswith('_resident'):
                    assert code['loopHex']=='660ffdc1660fd9c24983c5014d39f50f8cebffffff'
            tags.add('scalar_resident')
            if host=='linux':
                tags.update(['asm_call','asm_inline','cpp'])
                assert '-O3' in meta['flags'] and '-march=x86-64' in meta['flags']
            assert all(sorted(row)==sorted(tags) for row in m['order'])
        else:
            assert m['measurement']['source']=='bench/'+family+'.py'
            assert meta['columns']==['build_ns','process_ns','ticks','frequency']
            tags=m['tags']
            assert all(sorted(row)==list(range(len(tags))) for row in m['order'])
            assert re.fullmatch('[0-9a-f]{40}',m['measurement']['old'])
            hashes={k:v if isinstance(v,str) else v['sha256'] for k,v in meta['compilers'].items()}
            assert set(hashes)=={'old','new'} and all(re.fullmatch('[0-9a-f]{64}',v) for v in hashes.values())
            compilers[host].add(hashes['new'])
            if family=='cursors':
                assert set(tags)=={f'{compiler}:{mode}:{length}:{width}' for compiler in ('old','new')
                                   for mode in ('window','prefix') for length in (1000,2000,4000) for width in (8,9)}
            else:
                assert meta['size']==8000 and meta['scalar']=='U+ACB0' and meta['bytes']==24000
                assert set(tags)=={t+':'+mode for t in ('old','new') for mode in
                                   ('argv','argv_direct','argv_window','scalar','stdin','stdin_direct','stdin_window')}
        check_clocks(m,tags)
        passed+=1
assert all(len(v)==1 for v in compilers.values()) and rows==1953
print(json.dumps(dict(passed=passed,rawRows=rows,clocks=3)))
