"""Independent offline checks for delivery, historical test inputs and the second worker run."""
import json
import re
from pathlib import Path

import additional
import direct
from assemble import FULL, PREVIOUS, SEED, digest, read, sha
from audit_workers import overlap, linux_trace
from compat import TAG
from retention import ORIGIN, HISTORY, history

HERE = Path(__file__).resolve().parent
BENCH = {
    "native/bench/frontends.py": "722d7b8df1e42e4e4681d1675bd551cab3ec6e7297fa3428fd6f99c1372da049",
    "native/bench/isolation.py": "ac9b25e665f8e69c2d80e85b3b8086d0664a84b1421d96f07a91c60ba47f091e",
    "native/bench/tokens.py": "4a7d51851a1c8fec1d4a33d01db7307e018fee5e577b21df32a65e9e0791319a"
}


def lineage(folder):
    t = folder/'test'
    lab = folder/'compat'
    inputs = read(t/'inputs.json')
    lock = read(HERE/'test_migration.json')
    data = read(t/'lineage.json')
    assert lock['base']==data['base']==ORIGIN and lock['initial']==data['initial']
    original = data['initial']
    current = {name:h for name,h in inputs.items() if name.startswith('native/tests/')}
    assert len(original)==337 and data['current']==current and original.keys()<=current.keys()
    fixes = {name:current[name] for name,pin in original.items() if current[name]!=pin}
    assert lock['replacement']==fixes and sorted(fixes)==data['changed']
    prior = {p:original[p] for p in fixes}
    prior.update(BENCH)
    assert read(t/'paired.json')==dict(base=TAG,restored=prior)
    restored = read(lab/'inputs.json')
    assert restored==dict(inputs,**prior)
    assert all(restored[k]==v for k,v in history()['publicTests'].items())
    for key in ('tools.json','baseline.json','order.json','development.py','unextended.json'):
        assert digest(lab/key)==digest(t/key),key
    assert len(data['added'])==7 and data['checksPerMessage']==2
    assert data['oldDiagnostics'].items()<=data['currentDiagnostics'].items()
    assert sorted(data['currentDiagnostics'].keys()-data['oldDiagnostics'].keys())==data['added']
    rc3 = read(t/'previous.json')
    expected = {}
    for target, _, full, seed in PREVIOUS.values():
        expected.update({FULL[target]:full, SEED[target]:seed})
    assert rc3==expected
    return data


def direct_workers(folder, host, tools, previous):
    root=folder/'direct-workers'
    row=read(root/'receipt.json')
    raw=read(root/'report.json')
    assert row['host']==raw['host']==host and row['scope']==raw['scope']=='full-host'
    assert raw['certified'] is False and raw['complete'] is True
    assert row['functions']==raw['functions']==previous['functions']==70000
    assert row['source']==raw['source']==previous['source']
    assert row['compiler']==raw['compiler']==previous['compiler']==tools[FULL[host]]
    assert row['reference']==raw['reference']==previous['reference']
    assert row['baseline']==raw['baseline']==HISTORY
    assert row['imagesCompared']==8 and row['nativeOutputs']==16 and row['workerStarts']==36
    assert len(set(row['rejectedMutations']))==(11 if host=='linux-x64' else 10)
    assert row['answers']==previous['answer'] and row['images']==previous['artifactHashes']
    assert {str(i) for i in raw['inputs']}==row['answers'].keys() and len(raw['inputs'])==4
    serial = {r['target']:r for r in raw['serial']}
    assert len(raw['serial'])==2 and serial.keys()==FULL.keys()
    for name,r in serial.items():
        assert r['argv'][1:]==['build','module.gy','-o','image.exe','--target',name]
        assert not r['exit'] and not r['stderr'] and json.loads(r['stdout'])==dict(ok=True)
        assert r['availableMiB']>=2064 and r['bytes']>0 and r['sha256']==row['images'][name]
    choices = [(name,j) for name in sorted(FULL) for j in range(1,5)]
    for (name,j),case,item in zip(choices,raw['cases'],row['schedules'],strict=True):
        assert case['target']==item['target']==name and case['jobs']==item['requested']==j
        assert case['argv'][1:]==['dev','build','--jobs',str(j),'module.gy','-o','image.exe','--target',name]
        assert not case['exit'] and not case['stderr'] and case['availableMiB']>=2064
        assert json.loads(case['stdout'])==dict(ok=True,certified=False,mode='development')
        assert case['byteEqual'] is True and case['bytes']==serial[name]['bytes']
        assert case['sha256']==row['images'][name]
        children=case['workers']
        assert len(children)==item['workers']==(0 if j==1 else 2*j)
        groups=overlap(children)
        assert [g['children'] for g in groups]==([] if j==1 else [j,j])
        assert [g['commonInterval'] for g in groups]==case['commonTicks']==item['commonTicks']
        if host=='linux-x64':
            linux_trace(root/f'{name}-{j}.trace',children)
        if name==host:
            assert case['outputs']==row['answers']
        else:
            assert 'outputs' not in case
    return row


def evaluate(folder,host,tools,previous,settings):
    log=lineage(folder)
    shipment=read(folder/'delivery/packages.json')
    live=direct.audit(folder/'direct',host,tools,shipment['packages'],log)
    tests=additional.audit(read(folder/'additional/report.json'),host,read(folder/'test/inputs.json'),
                           settings['installations'][host])
    assert live['suites']==174 and live['cli']==146 and live['passed']
    return dict(publicCLI=live, additional=tests, workers=direct_workers(folder,host,tools,previous),
                lineage=dict(original=len(log['initial']),changes=len(log['changed']),current=len(log['current'])))
