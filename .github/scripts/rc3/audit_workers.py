"""Independent audit of serial hashes, the process records and arithmetic outputs.
Run with -IBS. Does not execute any code from the examined files.
"""
from pathlib import Path
import sys,json,hashlib,re
if not __debug__:raise RuntimeError('enable assertions')
def j(path):return json.loads(path.read_bytes())
def h(path):
    with path.open('rb')as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def subtotal(n,x):
    # Deliberately use a bottom-up evaluation different from weighted bit counts.
    values=[0]*(n+1)
    for i in range(n,0,-1):
        le=2*i;ri=le+1
        if le>n:values[i]=i+abs(x)
        else:values[i]=i+values[le]+(2*values[ri]if ri<=n else 0)
    return values[1]
def overlap(rows):
    assert len({w['pid']for w in rows})==len(rows)
    assert all(w['exit']==0 and 0<w['start']<w['end']for w in rows)
    assert rows==sorted(rows,key=lambda w:w['start'])
    groups=[]
    for w in rows:
        if not groups or w['start']>=max(t['end']for t in groups[-1]):groups.append([])
        groups[-1].append(w)
    result=[]
    for group in groups:
        common=min(w['end']for w in group)-max(w['start']for w in group)
        assert common>0
        order=sorted(range(len(group)),key=lambda i:group[i]['end'])
        if any(len({w[k]for w in group})<len(group)for k in ['start','end']):order=None
        result.append(dict(children=len(group),commonInterval=common,finishSequence=order))
    return result
def linux_trace(path,rows):
    spawned={};ended={}
    for line in path.read_text('ascii').splitlines():
        m=re.match(r'\s*(\d+)\s+(\d+)\.(\d{6})\s+(.*)$',line)
        assert m,line
        pid=int(m[1]);at=int(m[2]+m[3]);text=m[4]
        child=re.fullmatch(r'(?:<\.\.\. )?(?:clone3?|fork|vfork)(?:\(| resumed>).*?=\s*(\d+)',text)
        if child:
            assert int(child[1]) not in spawned
            spawned[int(child[1])]=at
        if text=='+++ exited with 0 +++':ended[pid]=at
    # Recheck process groups independently of the self-report. An unfinished
    # call is also checked against the original decoder when present.
    assert {w['pid']for w in rows}==set(spawned),path
    for row in rows:
        assert row['start']==spawned[row['pid']] and row['end']==ended[row['pid']]
def audit(repo,folder):
    report=j(folder/'report.json')
    direct=False
    audit=j(folder/'audit.json')
    host=report['host'];points=report['functions']
    release=j(repo/'baseline.json')['hosts'][host]['serial']
    cc='gyeol.exe'if host=='windows-x64'else'gyeol-linux-x64'
    assert report['compiler']==j(repo/'tools.json')[cc]==audit['compiler']
    assert report['reference']==release['compiler']
    assert report['functions']==(audit['functions'] if direct else audit['points'])
    assert all(j(repo/'inputs.json')['native/tests/'+key]==v for key,v in audit['sourceTests'].items())
    assert len(audit['sourceTests'])==4
    assert points==70000
    if points==70000:assert report['source']==release['source']
    if not direct:assert not audit['applicationCertified'] and audit['development']
    else:assert not audit['certified']
    expected={str(x):subtotal(points,x)for x in (-19,0,2,137)}
    if points==70000:assert expected==release['answers']
    cases=report['cases']
    plan=[(target,n)for target in ['linux-x64','windows-x64']for n in range(1,5)]
    assert [(row['target'],row['jobs'])for row in cases]==plan[:len(cases)]
    if not direct:
        builds=[o for o in audit['commands']if o['type']=='observed']
        assert len(builds)==len(cases)
    else:builds=cases
    schedules=[];bytesok=executions=0;errors=[];sums={}
    for case,cmd in zip(cases,builds):
        t=case['target'];jobs=case['jobs']
        assert cmd['jobs']==jobs and cmd['target']==t and case['exit']==cmd['exit']==0
        assert not cmd['stderr']
        assert cmd['raw'].rstrip('\r\n')=='{"ok":true,"certified":false,"mode":"development"}'
        assert cmd['argv'][(0 if direct else 1):][:4]==['dev','build','--jobs',str(jobs)]
        if direct:old=report['serial'][t]['raw']
        else:
            old=next(row['raw']for row in audit['commands']if row['type']=='released' and row['target']==t)
            assert cmd['validatedDevFields'] and cmd['legacy']==old
        assert old.rstrip('\r\n')=='{"ok":true}'and cmd['raw'].replace(',"certified":false,"mode":"development"','')==old
        workers=case['workers'];groups=overlap(workers)
        if host=='linux-x64':
            path=folder/f'{t}-{jobs}.trace'
            if not path.exists():path=folder/'work'/f'{t}-{jobs}'/'processes.trace'
            linux_trace(path,workers)
        wanted=[]if jobs==1 else [jobs]*2
        observed=[g['children']for g in groups]
        if observed!=wanted:errors.append([t,jobs,observed])
        else:assert case['orders']==[g['finishSequence']for g in groups]
        schedules.append(dict(target=t,requested=jobs,observed=observed,workers=len(workers),
                              commonTicks=[g['commonInterval']for g in groups]))
        if 'sha256'in case:
            if points==70000:assert case['sha256']==release['images'][t]
            assert case['sha256']==sums.setdefault(t,case['sha256'])
            # Reopen artifacts if present. For exported logs, the original
            # strict byte equality ran before report.json received this hash.
            root=folder/'work'
            if (root/'module.gy').exists():
                assert h(root/'module.gy')==report['source']
                assert h(root/(t+'-serial.exe'))==h(root/f'{t}-{jobs}'/'image.exe')==case['sha256']
            bytesok+=1
        if t==host:
            assert case['outputs']==expected
            executions+=len(expected)
        else:assert 'outputs'not in case
    passed=(len(audit['commands'])==10 and len(cases)==8 and bytesok==8 and executions==16 and not errors)
    assert audit['ok']==passed
    assert audit['executions']==executions
    if not direct:
        assert audit['workerStarts']==[g['workers']for g in schedules]
        assert audit['imageBytesMatched']==bytesok
    return dict(host=host,source=report['source'],functions=points,compiler=report['compiler'],reference=report['reference'],complete=len(cases)==8,
                direct=direct,passed=passed,answer=expected,artifactHashes=sums,matchedImages=bytesok,verifiedExecutions=executions,
                tickUnit='100ns' if host=='windows-x64'else'us',schedules=schedules,workerMismatches=errors)
if __name__=='__main__':
    res=audit(Path(sys.argv[1]),Path(sys.argv[2]))
    print(json.dumps(res,sort_keys=True))
    if '--require-all'in sys.argv and not res['passed']:sys.exit(1)
