"""Audit paired sessions from actual API receipts through the first full pass.

Offline only. No credentials, network calls, prompt text or generated code needed.
The coordinator must start the log before the first request, include every
response and independently verify the tests. Counts do not authenticate logs.
"""
from pathlib import Path
import argparse,json,re,sys

class Invalid(ValueError): pass

def require(ok,message):
    if not ok: raise Invalid(message)

def number(x):
    require(type(x) is int and 0<=x<=2**63-1,'invalid counter')
    return x

def label(x):
    require(type(x) is str and 0<len(x)<=256,'invalid identifier')
    return x

def fingerprint(x):
    require(isinstance(x,str) and re.fullmatch('[0-9a-f]{64}',x),'missing SHA-256')
    return x

def receipt(response):
    """Redact an OpenAI Responses or Chat Completions response at the boundary."""
    if response.get('type') in ('response.completed','response.incomplete','response.failed'):
        response=response['response']
    kind=response.get('object')
    require(kind in ('response','chat.completion','chat.completion.chunk'),'unsupported response')
    uid=label(response['id'])
    model=label(response['model'])
    raw=response.get('usage')
    out=dict(object=kind,id=uid,model=model,usage=None)
    if raw is None: return out
    names=('input_tokens','output_tokens') if kind=='response' else ('prompt_tokens','completion_tokens')
    ni,no=(number(raw[k]) for k in names)
    require(number(raw['total_tokens'])==ni+no,'inconsistent provider usage')
    # cached_tokens and reasoning_tokens are included in the respective totals.
    out['usage']={names[0]:ni,names[1]:no,'total_tokens':ni+no}
    return out

def audit(record):
    require(type(record['schema']) is int and record['schema']==1,'unsupported schema')
    arms=record['arms']
    require(isinstance(arms,list) and len(arms)>=2 and len(set(map(label,arms)))==len(arms),'arm list')
    model=label(record['model'])
    budget=number(record['budget'])
    require(budget>0,'empty budget')
    policy=fingerprint(record['policySHA256'])
    tasks={}
    for row in record['tasks']:
        identity=label(row['id'])
        require(identity not in tasks,'duplicate task')
        tasks[identity]=(fingerprint(row['promptSHA256']),fingerprint(row['testsSHA256']),number(row['tests']))
        require(tasks[identity][2]>0,'empty test gate')
    require(tasks,'no tasks')
    ids=set()
    seen={}
    for session in record['sessions']:
        arm=label(session['arm'])
        task=label(session['task'])
        require(arm in arms and task in tasks and (arm,task) not in seen,'unexpected session')
        require((session['policySHA256'],number(session['budget']))==(policy,budget),'policy or budget mismatch')
        prompt,oracle,n=tasks[task]
        require(session['promptSHA256']==prompt,'task mismatch')
        require(session['start']=='before_context','late recording')
        fingerprint(session['contextSHA256'])
        total=ni=no=0
        calls=checks=0
        previous=-1
        end=False
        passed=False
        dirty=False
        lost=False
        for seq,event in enumerate(session['events'],1):
            require(not end and number(event['seq'])==seq,'missing, reordered or post-terminal event')
            at=number(event['elapsedMs'])
            require(at>=previous,'non-monotonic time')
            previous=at
            if event['kind']=='response':
                r=receipt(event['response'])
                require(r['model']==model and r['id'] not in ids,'model mismatch or duplicate response')
                ids.add(r['id'])
                calls+=1
                dirty=True
                if r['usage'] is None: lost=True
                else:
                    usage=r['usage']
                    total+=usage['total_tokens']
                    ni+=usage.get('input_tokens',usage.get('prompt_tokens'))
                    no+=usage.get('output_tokens',usage.get('completion_tokens'))
            elif event['kind']=='gate':
                require(dirty and event['testsSHA256']==oracle,'missing submission or different tests')
                dirty=False
                fingerprint(event['sourceSHA256'])
                checks+=1
                run=number(event['run'])
                failed=number(event['failed'])
                require(failed<=run<=n,'invalid test totals')
                passed=run==n and failed==0
                if passed: end=True
            elif event['kind']=='abort':
                end=True
            else: raise Invalid('unknown event')
        require(number(session['requestCount'])==calls,'response count mismatch')
        if calls==0 or lost or not end: state='unmeasured'
        elif total>budget: state='overBudget'
        elif not passed: state='failed'
        else: state='passed'
        seen[arm,task]=dict(task=task,arm=arm,status=state,calls=calls,gates=checks,
            inputTokens=ni,outputTokens=no,knownTokens=total,
            observedTokens=total if calls and not lost else None,firstFullPass=passed,
            sessionTokens=total if state=='passed' else None,
            timeToPassMs=previous if passed else None)
    rows=[seen.get((a,t),dict(task=t,arm=a,status='unmeasured',sessionTokens=None))
          for t in tasks for a in arms]
    measured=all(r['status']=='passed' for r in rows)
    totals=None
    if measured: totals={a:sum(seen[a,t]['sessionTokens'] for t in tasks) for a in arms}
    observed={}
    for arm in arms:
        history=[r for r in rows if r['arm']==arm]
        paid=sum(r.get('knownTokens',0) for r in history)
        observed[arm]=dict(knownTokens=paid,
            completeRecordedUsage=all(r.get('observedTokens') is not None and r['status']!='unmeasured'
                                      for r in history),
            passed=sum(r['status']=='passed' for r in history),
            failed=sum(r['status']=='failed' for r in history),
            overBudget=sum(r['status']=='overBudget' for r in history),
            missing=sum(r['status']=='unmeasured' for r in history))
    return dict(schema=1,primary='API input_tokens + output_tokens through first full pass',
                comparable=measured,totals=totals,accounting=observed,rows=rows)

def unique(pairs):
    result={}
    for k,v in pairs:
        require(k not in result,'duplicate JSON key')
        result[k]=v
    return result

def record(lines):
    """Read one trusted coordinator stream. Persist only its reduced JSON output."""
    rows=iter(lines)
    header=json.loads(next(rows,b'{}'),object_pairs_hook=unique)
    require(header['kind']=='start' and header['start']=='before_context','late recording')
    s={k:label(header[k]) for k in ('arm','task','start')}
    for k in ('promptSHA256','policySHA256','contextSHA256'): s[k]=fingerprint(header[k])
    s['budget']=number(header['budget'])
    events=[]
    ended=False
    for line in rows:
        row=json.loads(line,object_pairs_hook=unique)
        require(not ended,'events after seal')
        kind=row['kind']
        if kind=='seal':
            s['requestCount']=number(row['requestCount'])
            ended=True
            continue
        item=dict(kind=kind,seq=number(row['seq']),elapsedMs=number(row['elapsedMs']))
        require(item['seq']==len(events)+1,'missing or reordered event')
        if kind=='response': item['response']=receipt(row['response'])
        elif kind=='gate':
            for k in ('testsSHA256','sourceSHA256'): item[k]=fingerprint(row[k])
            for k in ('run','failed'): item[k]=number(row[k])
        elif kind!='abort': raise Invalid('unknown event')
        events.append(item)
    require(ended and s['requestCount']==sum(e['kind']=='response' for e in events),'missing seal or response')
    s['events']=events
    return s

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('operation',choices=['receipt','record','compare'])
    cli.add_argument('file',nargs='?',type=Path)
    opts=cli.parse_args()
    try:
        if opts.operation=='record':
            if opts.file:
                with opts.file.open('rb') as f: result=record(f)
            else: result=record(sys.stdin.buffer)
            print(json.dumps(result,separators=(',',':')))
            return 0
        raw=opts.file.read_bytes() if opts.file else sys.stdin.buffer.read()
        data=json.loads(raw,object_pairs_hook=unique)
        result=receipt(data) if opts.operation=='receipt' else audit(data)
        print(json.dumps(result,separators=(',',':')))
        return 0 if result.get('comparable',True) else 2
    except (ValueError,KeyError,TypeError,AttributeError,OSError) as exc:
        # Never echo provider payloads, filesystem paths or keys.
        print(json.dumps(dict(ok=False,code='INVALID_EVIDENCE',
                              reason=str(exc) if isinstance(exc,Invalid) else 'missing or malformed input')))
        return 1

if __name__=='__main__': sys.exit(main())
