"""Audit paired clocks, code selection, inputs, exits and streaming counterexamples."""
from hashlib import sha256
from pathlib import Path
from statistics import quantiles
from math import isclose
from random import Random
import argparse,json,re,sys
root=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(root/'bench'),str(root/'tests')]
from backend import classes,checksum
from variants import cc,host
from streaming import status,wide,ascii_pair,unicode_pair

def read(tag):
    return json.loads((root/'docs'/(tag+'.json')).read_bytes())
def digest(text):
    return sha256(text.encode()).hexdigest()
def valid(s,n=64):
    return re.fullmatch(r'[a-f0-9]{%d}'%n,s)
def compare_times(data,frozen):
    parts=zip(*((a/1e6,b/1e6,c*1000/d) for a,b,c,d in data),strict=True)
    for key,values in zip(('build','process','compute'),parts,strict=True):
        q=quantiles(values,n=4,method='inclusive')
        saved=frozen[key]
        assert len(saved)==3 and all(isclose(a,b,rel_tol=0,abs_tol=5.01e-7)
                                     for a,b in zip(q,saved)),(key,q,saved)

cli=argparse.ArgumentParser(description=__doc__)
cli.add_argument('--current',action='store_true',help='require the local compiler to match this measurement')
options=cli.parse_args()
checks=rows=0
tags={}
for name,source,n,oracle,versions in classes():
    result=oracle(n)
    for v in versions:
        tags[name+'_'+v]=dict(size=n,source=digest(source),checksum=str(result))
lines=(root/'examples/status_counts.gy').read_text('utf8')
expected={
    'status-baseline':(status,3000000,ascii_pair,[]),
    'status':(status,3000000,ascii_pair,['old','new','1500000','67500000']),
    'status-repeat':(status,3000000,ascii_pair,['old','new','1500000','67500000']),
    'table':(lines,3000000,ascii_pair,['3000000','1500000','67500000']),
    'wide':(wide,1000000,unicode_pair,['10000000'])
}
heads=set()
for os in ('windows','linux'):
    bench=read(os+'-backend')
    streams=read(os+'-stream')
    for report,script in ((bench,'bench/backend.py'),(streams,'bench/streaming.py')):
        ref=report['measurement']
        assert valid(ref['head'],40) and ref['source']==script
        assert isinstance(ref.get('run'),int) if os=='linux' else ref.get('run') is None
        heads.add(ref['head'])
    info=bench['metadata']
    assert info['target']==streams['host']==os+'-x64' and info['repeat']==21
    assert info['columns']==['compile_ns','process_ns','ticks','ticks_per_second']
    names={k.rsplit('_',1)[1] for k in tags}
    assert names==set(info['compilers']) and len(names)==len(set(info['compilers'].values()))
    assert all(valid(v) for v in info['compilers'].values())
    assert info['compilers']['stable']==dict(
        windows='c5205e6c14c95f720b219e78a32158118e6d378d07767d401056e212147587a9',
        linux='b5465426363432388cc7b9cab171db5410bf734f27bdcb96d2285aea3544c44a')[os]
    assert info['disabled']==dict(noResident=['resident'],noInline=['inline'],noLoop=['loop'],
        noLoopDiv=['loop','divide'],noPromote=['promote'],noHoist=['hoist'],noBuilder=['builder'])
    if options.current and info['target']==host:
        assert sha256(cc.read_bytes()).hexdigest()==info['compilers']['new']
    assert list(tags)==bench['order']['tags']
    assert set(tags)==set(bench['raw'])==set(bench['code'])==set(bench['quartiles_ms'])
    rounds=bench['order']['indices']
    assert len(rounds)==21
    rng=Random(info['orderSeed'])
    for order in rounds:
        ids=list(range(len(tags)));rng.shuffle(ids)
        assert order==ids
    for tag,item in tags.items():
        code=bench['code'][tag]
        assert all(code[k]==v for k,v in item.items())
        assert valid(code['sha256']) and 0<code['bodyBytes']<code['imageBytes']
        if 'loopHex' in code:
            loop=bytes.fromhex(code['loopHex'])
            assert len(loop)==code['loopBytes'] and code['loopBytes']<=code['bodyBytes']
            if tag.endswith('_new'):
                assert loop.startswith(bytes.fromhex('660ffdc1660fd9c2'))
                assert len(loop)<=32 and not code['calls'] and code['ir']['flags']&4
                assert code['ir']['scheduledLoops']==1
                assert loop[-6:-4]==b'\x0f\x8c' and int.from_bytes(loop[-4:],'little',signed=True)==-len(loop)
        else:
            assert len(bytes.fromhex(code['bodyHex']))==code['bodyBytes']
        raw=bench['raw'][tag]
        assert len(raw)==21 and all(len(row)==4 and all(type(x) is int for x in row) and
                                         min(row)>=0 and row[3]>0 for row in raw)
        compare_times(raw,bench['quartiles_ms'][tag])
        rows+=len(raw)
        checks+=1
    stats={tag:code['ir'] for tag,code in bench['code'].items()}
    assert stats['counter_noResident']['scheduledLoops']==0
    assert stats['live_noResident']['scheduledLoops']==0
    assert stats['inline_new']['inlinedCalls']==1 and stats['inline_noInline']['inlinedCalls']==0
    assert stats['divisor_noLoop']['constantDivisions']==1
    assert stats['divisor_noLoopDiv']['constantDivisions']==0
    assert stats['conditional_new']['flags']&2 and not stats['conditional_noBuilder']['flags']&2
    for tag in ('invariant','scaled'):
        assert stats[tag+'_new']['flags']&8 and not stats[tag+'_noHoist']['flags']&8
    records=streams['observations']
    outcomes={item['case']:item for item in records}
    assert len(records)==len(expected) and set(outcomes)==set(expected)
    assert outcomes['status']['programSHA256']==outcomes['status-repeat']['programSHA256']
    for case,(src,n,pair,output) in expected.items():
        entry=outcomes[case]
        baseline=case=='status-baseline'
        assert entry['targetRows']==n and entry['plannedPayloadBytes']==n//2*len(pair)
        assert entry['compilerSHA256']==info['compilers']['stable' if baseline else 'new']
        assert valid(entry['programSHA256']) and entry['sourceSHA256']==digest(src)
        assert entry['output']==output and entry['exit']==(2 if baseline else 0)
        assert entry['error'].startswith('R014 ') if baseline else entry['error'] is None
        assert entry['processNs']>0
        assert entry['buildNs'] is None if case=='status-repeat' else entry['buildNs']>0
        sent=[s['rowsSent'] for s in entry['snapshots']]
        assert sent==sorted(set(sent)) and all(0<i<=n for i in sent)
        if not baseline: assert sent==sorted({100000,1000000,n})
        for s in entry['snapshots']:
            usage=s['usage']
            if usage is not None:
                assert usage['peakKiB']>=usage['residentKiB']>=0
        checks+=1
simd=read('linux-simd16')
meta=simd['metadata']
assert simd['measurement']==dict(bench['measurement'],source='bench/feedback.py')
assert meta['hash']==info['compilers']['new'] and meta['target']==info['target']=='linux-x64'
assert meta['columns']==info['columns'] and meta['repeat']==len(simd['order'])==21
assert meta['cpu']==info['cpu'] and meta['iterations']==3000000 and meta['lanes']==8
assert int(meta['checksum'])==checksum(meta['iterations'])==4765111716953519800
assert meta['flags']==['-std=c++20','-O3','-march=x86-64','-fwrapv','-fno-lto']
names=[s+'_'+profile for s in ('feedback','packed') for profile in ('abi','inline','resident')]
names+=['scalar_resident','cpp','asm_call','asm_inline']
assert list(simd['raw'])==names and set(simd['quartiles_ms'])==set(names)
rng=Random(meta['orderSeed'])
for order in simd['order']:
    deck=names[:];rng.shuffle(deck)
    assert order==deck
for name in names:
    raw=simd['raw'][name]
    assert len(raw)==21 and all(len(row)==4 and all(type(x) is int and x>0 for x in row) for row in raw)
    compare_times(raw,simd['quartiles_ms'][name])
    if name.startswith(('feedback_','packed_')):
        item=simd['code'][name]
        assert item['leafBytes']==9 and item['wrapperBytes']==(134 if name.startswith('packed_') else 336)
        assert item['calls']==int(name.endswith('_abi'))
        assert item['loopBytes']==len(bytes.fromhex(item['loopHex']))
        if name.endswith('_resident'):
            assert item['loopHex']=='660ffdc1660fd9c24983c5014d39f50f8cebffffff'
    rows+=len(raw)
    checks+=1
idle=read('windows-idle')
control=read('windows-stream')
assert idle['measurement']==dict(control['measurement'],source='bench/idle.py')
assert idle['statusSourceSHA256']==digest(status)
assert idle['fields']==['sinceCreateNs','workingKiB','peakKiB','faults','commitKiB','privateKiB']
references={r['case']:r for r in control['observations']}
for n,entry in [('current','status'),('stable','status-baseline')]:
    assert idle['compilers'][n]==references[entry]['compilerSHA256']
    assert idle['programs'][n]['sha256']==references[entry]['programSHA256']
assert idle['compilers']['prior']=='1f8e6c603a332ac01bfee36fad6ce2aae673d1ae6996686b7555c49741deb40a'
assert idle['programs']['prior']['sha256']=='9202053bad309792e5a8d6ec8edf199e5a23a10cdf7abdc750f5df1be0db6d46'
for name,size in [('prior',116),('stable',84),('current',84)]:
    image=idle['programs'][name]['layout']
    section,=[s for s in image['sections'] if s['name']=='.gwork']
    assert 0<image['fileBytes']<image['imageBytes'] and image['imageBytes']>=size<<20
    assert section['virtualBytes']==size<<20 and section['rawBytes']==0
samples=idle['observations']
assert len(samples)==9
for pos in range(3):
    assert {s['version'] for s in samples[pos::3]}=={'stable','prior','current'}
    assert {s['version'] for s in samples[3*pos:3*pos+3]}=={'stable','prior','current'}
for k,s in enumerate(samples):
    assert s['trial']==k
    for launch in ('first','second'):
        data=s[launch]
        assert len(data)==14 and all(len(row)==6 and all(type(i) is int and i>=0 for i in row)
                                     and row[1]<=row[2] for row in data)
        for column in (0,2,3):
            assert all(p[column]<=q[column] for p,q in zip(data,data[1:]))
        assert data[-1][0]>=2500000000
    checks+=1
assert len(heads)==1
print(json.dumps(dict(passed=checks,pairedCases=len(tags),clockRows=rows,streamChecks=2*len(expected),idleLaunches=2*len(samples))))
