"""Recompute every published UTF-8 quartile from the four raw clocks."""
from pathlib import Path
from statistics import quantiles
from math import isclose
import json,re

root=Path(__file__).resolve().parents[1]
passed=0
rows=0
files=sorted((root/'docs').glob('*-text.json'))+sorted((root/'docs').glob('*-cursors.json'))
assert {p.name for p in files}>={'linux-text.json','linux-cursors.json'}
for path in files:
    m=json.loads(path.read_bytes())
    tags=m['tags']; values=m['raw']; meta=m['metadata']
    assert meta['repeat']==21 and meta['columns']==['build_ns','process_ns','ticks','frequency']
    assert len(m['order'])==21 and all(sorted(row)==list(range(len(tags))) for row in m['order'])
    assert len(tags)==len(set(tags)) and set(tags)==set(values)==set(m['quartiles_ms'])
    assert all(re.fullmatch('[0-9a-f]{40}',m['measurement'][k]) for k in ('head','old'))
    assert all(re.fullmatch('[0-9a-f]{64}',v if isinstance(v,str) else v['sha256'])
               for v in meta['compilers'].values())
    if path.stem.endswith('cursors'):
        assert set(tags)=={f'{compiler}:{mode}:{length}:{width}' for compiler in ('old','new')
                           for mode in ('window','prefix') for length in (1000,2000,4000) for width in (8,9)}
    else:
        assert meta['size']==8000 and meta['scalar']=='U+ACB0' and meta['bytes']==24000
        assert set(tags)=={t+':'+mode for t in ('old','new') for mode in
                           ('argv','argv_direct','argv_window','scalar','stdin','stdin_direct','stdin_window')}
    for tag,samples in values.items():
        assert len(samples)==21 and all(len(row)==4 and all(type(v) is int for v in row)
                                      and min(row)>=0 and row[-1]>0 for row in samples)
        rows+=len(samples)
        series=zip(*((a/1e6,b/1e6,c*1000/d) for a,b,c,d in samples),strict=True)
        for name,data in zip(('build','process','compute'),series,strict=True):
            q=quantiles(data,n=4,method='inclusive')
            saved=m['quartiles_ms'][tag][name]
            assert all(isclose(a,b,rel_tol=0,abs_tol=5.01e-7) for a,b in zip(q,saved,strict=True)),(tag,name)
    passed+=1
print(json.dumps(dict(passed=passed,rawRows=rows,clocks=3)))
