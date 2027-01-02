"""Audit one observed dev run without executing the compiler or its artifacts.

Use --require-all for a qualification decision. A smaller smoke run cannot
satisfy a release lock. Supply both expected digests from independent records.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
from subprocess import CompletedProcess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from parallel_large import digest, expected, pinned, program, require, same, schedule, wire
from parallel_codegen_g07 import denied, LIN, WIN
from parallel_observer_g07 import linux_events


# Keep a second arithmetic implementation and recover rounds by lifetime.
# The runner uses a weighted sum and partitions the traces by the request.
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

def read(path):
    return json.loads(path.read_bytes())


def arithmetic(count, keys):
    result={}
    for key in keys:
        x=int(key)
        v=subtotal(count,x)
        require(v==expected(count,x),('oracles',count,x))
        result[str(x)]=v
    return result


def children(path,record):
    rows=record['workers']
    # Group by lifetimes rather than the requested count, then check both observations.
    intervals=overlap(rows)
    require([g['commonInterval'] for g in intervals]==record['commonTicks'],record)
    require([g['finishSequence'] for g in intervals]==record['orders'],record)
    if path is not None:
        linux_trace(path,rows)
        require(linux_events(path.read_text('ascii').splitlines())==rows, path)


def audit(a):
    require(__debug__, 'enable assertions')
    v=json.loads(pinned(a.verification,a.verification_sha256))
    require(v['ok'] is True,'invalid verification receipt')
    r=read(a.run/'report.json')
    lock=v['hosts'][r['host']]['workers']
    require(lock['host']==r['host'] and lock['passed'] is True and lock['complete'] is True
            and not lock['workerMismatches'],'historical verification')
    require(r['compiler']==a.compiler_sha256,'unreviewed compiler')
    require([(p['target'],p['requested']) for p in lock['schedules']]==
            [(t,j) for t in (LIN,WIN) for j in range(1,5)],'schedule lock')
    require([item['target'] for item in r['serial']]==[LIN,WIN],'serial targets')
    require(r['tickUnit']==lock['tickUnit'],'tick unit')
    require(not a.require_all or r['scope']=='full-host','a smoke run cannot qualify')
    require(r['complete'] is True and r['certified'] is False and r['baseline']==a.verification_sha256,'partial result')
    require(r['reference']==lock['reference'] and r['compiler']!=r['reference'],'issuer')
    require(r['scope'] in ('smoke','full-host') and len(r['serial'])==2,'scope')
    if r['scope']=='full-host':
        for launch in r['serial']+r['cases']:
            require(launch['availableMiB'] >= 2064, 'missing memory headroom')
            if r['host']==WIN:
                require(launch['commitMiB'] >= 3400, 'missing commit headroom')
        require((r['functions'],r['source'])==(lock['functions'],lock['source']),'scale')
    else:
        require(r['functions']<lock['functions'],'rehearsal scale')
    answers=arithmetic(r['functions'],lock['answer'])
    require(r['source']==digest(''.join(program(r['functions'])).encode('ascii')),'input')
    require(len(answers)==4 and set(answers)=={str(x) for x in r['inputs']},'input coverage')
    if r['scope']=='full-host':require(answers==lock['answer'],'answers differ')
    pinned(a.run/'module.gy',r['source'])
    serial={}
    for row in r['serial']:
        target=row['target']
        path=a.run/(target+'-serial')
        pinned(path/'module.gy',r['source'])
        require(row['exit']==0 and not row['stderr'],'serial status')
        require(row['argv'][1:]==['build','module.gy','-o','image.exe','--target',target],'serial arguments')
        reply=CompletedProcess(row['argv'],row['exit'],(path/'stdout').read_bytes(),(path/'stderr').read_bytes())
        require(wire(reply,b'{"ok":true}')==row['stdout'],'serial output')
        pinned(a.run/(target+'-serial.exe'),row['sha256'])
        serial[target]=pinned(path/'image.exe',row['sha256'])
        require(len(serial[target])==row['bytes'],'size')
        if r['scope']=='full-host':
            require(row['sha256']==lock['artifactHashes'][target],'image lock')
    dev=b'{"ok":true,"certified":false,"mode":"development"}'
    hits=executions=0
    for row,plan in zip(r['cases'],lock['schedules'],strict=True):
        t,j=row['target'],row['jobs']
        require((t,j)==(plan['target'],plan['requested']) and row['exit']==0,(t,j))
        path=a.run/f'{t}-{j}'
        require(row['argv'][1:]==['dev','build','--jobs',str(j),'module.gy','-o','image.exe','--target',t],'argv')
        require(not row['stderr'],'candidate stderr')
        proc=CompletedProcess(row['argv'],row['exit'],(path/'stdout').read_bytes(),(path/'stderr').read_bytes())
        require(wire(proc,dev)==row['stdout'],'wire')
        pinned(path/'module.gy',r['source'])
        image=pinned(path/'image.exe',row['sha256'])
        require(row['byteEqual'] is True and row['bytes']==len(image),t)
        same(image,serial[t],t)
        hits+=1
        require(len(row['workers'])==plan['workers'] and schedule(row['workers'],j)['orders']==row['orders'],t)
        children(path/'processes.trace' if r['host']=='linux-x64' else None,row)
        if t==r['host']:
            require(row['outputs']==answers,t)
            executions+=len(answers)
        else:
            require('outputs' not in row,t)

    require(hits==8 and executions==16,'incomplete checks')
    # Perturb *recorded* evidence only. No altered image is executed.
    probes=[]
    def red(name,fn,*args):
        denied(fn,*args)
        probes.append(name)
    case=next(x for x in r['cases'] if x['workers'])
    pool,jobs=case['workers'],case['jobs']
    red('serial fallback',schedule,[],jobs)
    red('missing worker',schedule,pool[:-1],jobs)
    for label,key,value in [('duplicate process','pid',pool[1]['pid']), ('failed child','exit',1),
                            ('no simultaneous interval','end',max(w['start'] for w in pool[:jobs])),
                            ('rounds overlap','end',max(w['end'] for w in pool))]:
        broken=deepcopy(pool)
        broken[0][key]=value
        red(label,schedule,broken,jobs)
    red('image byte changed',same,image[:-1]+bytes([image[-1]^1]),image,'mutation')
    red('image truncated',same,image[:-1],image,'mutation')
    red('trimmed dev status',wire,CompletedProcess(proc.args,0,b'{"ok":true}\n',b''),dev)
    red('unexpected stderr',wire,CompletedProcess(proc.args,0,proc.stdout,b'error'),dev)
    if r['host']=='linux-x64':
        lines=(path/'processes.trace').read_text('ascii').splitlines()
        red('truncated trace',linux_events,lines[:-1])
    return dict(host=r['host'],scope=r['scope'],functions=r['functions'],source=r['source'],
                compiler=r['compiler'],reference=r['reference'],baseline=r['baseline'],
                imagesCompared=hits,nativeOutputs=executions,workerStarts=sum(len(x['workers']) for x in r['cases']),
                schedules=[dict(target=x['target'],requested=x['jobs'],commonTicks=x['commonTicks'],
                                workers=len(x['workers'])) for x in r['cases']],
                answers=answers,images={t:digest(b) for t,b in serial.items()},rejectedMutations=probes)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--verification', type=Path, required=True)
    parser.add_argument('--verification-sha256', required=True)
    parser.add_argument('--compiler-sha256', required=True)
    parser.add_argument('--require-all', action='store_true')
    print(json.dumps(audit(parser.parse_args()),sort_keys=True))
