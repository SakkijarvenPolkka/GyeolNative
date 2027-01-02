"""Verify untouched RC2 suite order, source hashes and reversible response maps.
Usage: python -IBS audit_run.py EVIDENCE_ROOT RUN_FOLDER [--partial]
The folder is a live run or its exported log set.
"""
from pathlib import Path,PurePosixPath
from collections import Counter
from hashlib import sha256
import json,zipfile,sys,re,os,io
if not __debug__:raise RuntimeError('Python assertions must be enabled')
def digest(b):return sha256(b).hexdigest()
def j(f):return json.loads(f.read_bytes())
def audit(repo,run,partial=False,*,lineage=None):
    inputs=j(repo/'inputs.json')
    products=j(repo/'tools.json')
    base=j(repo/'baseline.json')
    assert inputs['native/tests/run.py']==base['baseHash']
    assert base['rc2']=='24d7e767ec4e5da26f81ae3dbea241dc99c356ff'
    data={f.relative_to(run).as_posix():f.read_bytes()for d in ['traces','logs']for f in (run/d).glob('*')if f.is_file()}
    data.update({p.name:p.read_bytes()for p in run.glob('*')if p.is_file()and p.suffix in ('.json','.jsonl')})
    summary=json.loads(data['summary.json'])
    session=json.loads(data['session.json'])
    host=session['host'];mode=session['mode']
    assert mode in ('paired','raw')
    pinned=base['hosts'][host]
    released=pinned['rc2']
    assert len(pinned['rc1']['suites'])==146
    assert len(released['suites'])==174
    assert set(released['suites'])==set(pinned['rc1']['suites'])|set(pinned['added'])
    assert sum(released['suites'].values())==released['checks']==(47678 if host=='windows-x64'else 47631)
    order=j(repo/'order.json')[host]
    assert set(order)==set(pinned['plan'])==set(released['suites'])|set(released['separate'])
    selected=session['started']
    assert not set(selected)-set(order) and len(set(selected))==len(selected)
    if not partial:
        assert selected==order,(len(selected),len(order))
        assert summary['optionalSkipped']==released['optionalSkipped']
        observed=[json.loads(x)for x in data['suite.jsonl'].splitlines()]
        assert [s['suite'] for s in observed[:-1]]==order
        assert observed[-1]==summary
    observed=summary['suites'];fail=summary['failed'];separate=summary['separate']
    assert summary['checks']==sum(observed.values())
    assert summary['ok']==(len(fail)==0) and session['exit']==int(bool(fail))
    assert len(observed)+len(fail)+len(separate)==len(selected)==session['completed']
    assert set(selected)==set(observed)|set(fail)|set(separate)
    assert set(separate)<=set(released['separate'])
    expected=released['suites'].copy()
    if lineage is not None:
        assert lineage['currentDiagnostics'].items()>=lineage['oldDiagnostics'].items()
        assert lineage['added']==sorted(set(lineage['currentDiagnostics'])-set(lineage['oldDiagnostics']))
        assert len(lineage['added'])==7 and lineage['checksPerMessage']==2
        expected['state_layout']+=len(lineage['added'])*lineage['checksPerMessage']
    deltas={k:[expected[k],v]for k,v in observed.items()if v!=expected[k]}
    events=[json.loads(x)for x in data['timeline.jsonl'].splitlines()]
    assert len(events)==2*len(selected)
    traces={key[7:-5]:json.loads(value)for key,value in data.items()if key.startswith('traces/')and key.endswith('.json')}
    for i,name in enumerate(selected):
        begin,end=events[2*i:2*i+2]
        assert begin['event']=='start'and end['event']=='end'
        assert begin['suite']==end['suite']==name and begin['index']==end['index']==i+1
        for key,file in (('stdout','out'),('stderr','err')):
            value=data['logs/'+name+'.'+file]
            assert len(value)==end[key+'Bytes'] and digest(value)==end[key+'Sha256'],name
        if name not in fail:
            assert not end['exit'] and not end['stderrBytes']
            doc=json.loads(data['logs/'+name+'.out'].splitlines()[-1])
            if name not in separate:assert doc.get('passed',doc.get('historyChecks'))==observed[name]==end['passed']
        assert digest(data['traces/'+name+'.json'])==end['trace']
        assert traces[name]['test']==inputs['native/'+pinned['plan'][name][0]],name
    tool=products['gyeol.exe'if host=='windows-x64'else 'gyeol-linux-x64']
    checks=0;legacy=0;verbs=Counter();outcomes=Counter()
    subrefs={};scripts=set();distinct=set();powershell=0
    for label,t in traces.items():
        assert t['host']==host and t['engine']==tool and t['mode']==mode and label==t['suite']
        scripts.add(t['runner'])
        assert not t['invalidSuccess']
        assert t['observations']==sum(p['count']for p in t['pairs'].values())
        assert t['projected']==(t['observations']if mode=='paired'else 0)
        for key,record in t['pairs'].items():
            new=record['dev'].encode();old=record['legacy'].encode()
            assert digest(new)==key and digest(old)==record['legacySha256']
            marker=b',"certified":false,"mode":"development"'
            prefix=b'{"ok":true'
            assert old.startswith(prefix) and new==prefix+marker+old[len(prefix):]
            a=json.loads(new);b=json.loads(old)
            assert a['certified']is False and a['mode']=='development'and b['ok'] is True
            assert {**b,'certified':False,'mode':'development'}==a and len(a)==len(b)+2
            assert record['count']>0
            distinct.add(key)
        for r in t.get('subscripts',[]):
            assert r['id'] not in subrefs
            assert traces[r['id']]['test']==r['sha256']
            # Some original tests copy a byte-identical helper in an isolated tree.
            assert r['sha256'] in inputs.values(),r
            subrefs[r['id']]=r['file']
        for shell in t.get('shell',[]):
            assert label=='isolated' and host=='windows-x64'
            powershell+=shell['forwarded']
        verbs.update(t['devCalls']);outcomes.update(t['returnCodes'])
        checks+=t['observations'];legacy+=t['projected']
    assert scripts=={digest((repo/'development.py').read_bytes())}
    extras=set(traces)-set(selected)-set(subrefs)
    assert extras<=set(['cli-146']),sorted(extras)
    extra=None
    if 'cli-146' in traces:
        assert inputs['.github/scripts/rc2_cli.py']==traces['cli-146']['test']
        if 'cli.json'in data:
            extra=json.loads(data['cli.json'])
            assert extra['ok'] and not data['logs/cli-146.err']
            assert extra['commands']==sum(len(c['commands'])for c in extra['cases'])==146
            assert json.loads(data['logs/cli-146.out'].splitlines()[-1])['commands']==146
    strict=not fail and not deltas and not partial and selected==order and summary['suites']==expected and separate==released['separate']
    return dict(host=host,mode=mode,tool=tool,runner=next(iter(scripts)),partial=partial,
                baselineChecks=released['checks'],baselineSuites=174,baselineSeparate=released['separate'],
                attempted=len(selected),suites=len(observed),checks=summary['checks'],separate=separate,failed=fail,changes=deltas,
                seconds=session['seconds'],devCalls=dict(verbs),exitCounts=dict(outcomes),mapped=legacy,validated=checks,
                powershellCommands=powershell,uniquePairs=len(distinct),nested=len(subrefs),cli=extra and extra['commands'],
                exactCountsAndOrder=strict,allIncludingCLI=strict and bool(extra))
if __name__=='__main__':
    result=audit(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),'--partial'in sys.argv)
    print(json.dumps(result,sort_keys=True,ensure_ascii=False))
    if '--require-all'in sys.argv and not result['allIncludingCLI']:sys.exit(1)
