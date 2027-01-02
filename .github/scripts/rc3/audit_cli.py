"""Check ordinary commands, differential results and project attestations."""
import statistics
from pathlib import Path
import hashlib,sys,os,json,itertools,collections
if not __debug__:raise RuntimeError('enable assertions')
def j(p):return json.loads(p.read_bytes())
def sha(x):return hashlib.sha256(x).hexdigest()
def h(p):return sha(p.read_bytes())
def read_trace(where,lin):
    def get(f):return j(where/f)
    meta=get('result.json');events=get('rows.json');observed=get('executions.json')
    host='linux-x64'if lin else'windows-x64'
    cc='gyeol-linux-x64'if lin else'gyeol.exe'
    ext=''if lin else'.exe'
    gate='gyeol-cert'+ext;verifier='gyeol-verify'+ext
    assert meta['ok'] and meta['host']==host and meta['emptyPath'] and meta['noArtifactsOnRefusal']
    assert (meta['ordinary'],meta['refused'],meta['explicitDevelopment'],meta['devResult'])==(6,36,1,19)
    assert len(events)==43 and len(observed)==44
    assert [o['image']for o in observed]==[cc,gate,verifier]+[cc]*40+[verifier]
    assert dict(collections.Counter(o['image']for o in observed))==meta['imagesObserved']
    if lin:
        assert observed[0]['pid']==observed[1]['pid']
        assert len({p['pid']for p in observed})==43
        assert [o['argv'][0]for o in observed if o['image']==verifier]==['--project-plan','--project-audit']
        assert all(o['argv'][0]=='dev' for o in observed[3:-1])
        assert [o['argv'][1] for o in observed[3:-1]]==['check','proof','object','header','header','inspect','build','build']*5
    else:
        assert all(r['sibling']and r['exit']==0 and r['begin']<r['end']for r in observed)
        assert len({r['pid']for r in observed})==44
        broker=observed[1]
        assert all(broker['begin']<=r['begin']and r['end']<=broker['end']for r in observed[2:])
    return responses(host,ext,meta,events,observed)


def responses(host,ext,meta,events,observed):
    rejects={'no-spec':(1,'declaration_missing'),'no-contract':(1,'declaration_missing'),'no-nmh':(1,'nmh_required'),
             'no-verifier':(2,'tool_identity'),'no-policy':(2,'policy_missing'),'no-broker':(2,'certifier_unavailable')}
    verbs=['build','check','proof','header','object','verify']
    for case in ['ordinary',*rejects]:
        rows=[r for r in events if r['case']==case]
        assert [r['argv'][0]for r in rows]==verbs
        for row in rows:
            x=row['response']
            if case=='ordinary':
                assert x['ok'] is True and x['certified']is True and row['status']==0
                assert x['command']==row['argv'][0]and x['imageSha256']==meta['image'] and x['scope']=='closed-scalar-v1'
                assert x['policySha256']==meta['trust']['policySha256']
            else:
                assert not x['ok']and x['certified'] is False and not row['changed']
                assert (row['status'],x.get('cause',x)['reason'])==rejects[case]
    last=events[-1]
    assert last['case']=='explicit-development'and last['argv'][:2]==['dev','build']and last['status']==0
    assert last['response']=={'ok':True,'certified':False,'mode':'development'}and last['changed']==['demo'+ext]
    return dict(host=host,verdict=meta,images=len(observed),pids=len({v['pid']for v in observed}),
                installed=meta['trust']['sha256'],ordinary=6,denied=36,diagnostics=rejects)


VERBS=('build','check','proof','header','object','verify')


def pipeline(where,lin):
    """Replay all six traces independently. Only verify reuses a supplied image."""
    meta=j(where/'result.json')
    events=j(where/'rows.json')
    host='linux-x64' if lin else 'windows-x64'
    cc='gyeol-linux-x64' if lin else 'gyeol.exe'
    ext='' if lin else '.exe'
    broker,verifier='gyeol-cert'+ext,'gyeol-verify'+ext
    assert meta['ok'] and meta['host']==host and meta['emptyPath'] and meta['noArtifactsOnRefusal']
    assert (meta['ordinary'],meta['refused'],meta['explicitDevelopment'],meta['devResult'])==(6,36,1,19)
    assert len(events)==43 and set(VERBS)==meta['observed'].keys()==meta['compilerCalls'].keys()
    for verb in VERBS:
        observed=j(where/('trace-'+verb)/'executions.json')
        count=19 if verb=='verify' else 20
        assert meta['compilerCalls'][verb]==count
        names=[row['image'] for row in observed]
        assert names==[cc,broker,verifier]+[cc]*count+[verifier]
        assert dict(collections.Counter(names))==meta['observed'][verb]
        assert len({row['pid'] for row in observed})==len(names)-int(lin)
        if lin:
            assert observed[0]['pid']==observed[1]['pid']
            assert [row['argv'][0] for row in observed if row['image']==verifier]==['--project-plan','--project-audit']
            params=observed[2]['argv'][1:]
            assert params==observed[-1]['argv'][1:]
            stage=params[0]
            assert stage.startswith('gyeol-stage-') and stage.removeprefix('gyeol-stage-').isdecimal()
            expected=[]
            for i in range(5):
                a,b=f'{stage}/u{i}',f'{stage}/r{i}'
                actions=[('evidence',a+'.gev'),('header',b+'.h')]
                if i or verb!='verify':
                    actions.append(('build',a+'.bin'))
                actions.append(('build',b+'.bin'))
                expected.extend(['dev',op,a+'.gy','--target',host,'-o',path] for op,path in actions)
            assert expected==[row['argv'] for row in observed[3:-1]]
        else:
            assert all(r['sibling'] and r['exit']==0 and r['begin']<r['end'] for r in observed)
            gate=observed[1]
            assert all(gate['begin']<=r['begin'] and r['end']<=gate['end'] for r in observed[2:])
        if verb=='build':
            build=observed
    return responses(host,ext,meta,events,build)


def wire(doc,engine,reference):
    assert doc['ok'] and len(doc['forms'])==20
    assert doc['versions']['released']['sha256']==reference and doc['versions']['candidate']['sha256']==engine
    good=bad=files=runs=0
    for item in doc['forms']:
        a,b=item['released'],item['development']
        assert b['argv']==['dev',*a['argv']]
        assert a['exit']==b['exit'] and a['image']==b['image']and not a['stderr'] and not b['stderr']
        for t in [a,b]:assert sha(t['raw'].encode())==t['stdout']
        if a['exit']==0:
            assert a['raw'].rstrip('\r\n')=='{"ok":true}'
            assert b['raw'].rstrip('\r\n')=='{"ok":true,"certified":false,"mode":"development"}'
            assert b['raw'].replace(',"certified":false,"mode":"development"','')==a['raw']
            good+=1;files+=int(a['image']is not None)
            if 'executions'in item:
                assert item['executions']==[4950,4950];runs+=2
        else:
            assert a['exit']==1 and a['raw']==b['raw']and a['image']is None
            bad+=1
    assert (good,bad,files,runs)==(12,8,8,2)
    return dict(rawPairs=20,extendedSuccess=good,unchangedRefusal=bad,identicalFiles=files,realExecutions=runs)
def nodes(doc):
    assert doc['ok'] and doc['individualOmissions']==18 and doc['unsupported']==2 and doc['positive']==3
    rows=doc['events']
    assert len(rows)==23 and rows[-1]['case']=='restored'
    assert rows[0]['response']['developmentEngine']['incremental']['cache']=='written'
    assert rows[1]['response']['developmentEngine']['incremental']['cache']=='hit'
    assert all(rows[i]['response']['imageSha256']==doc['image']and rows[i]['response']['certified']is True for i in (0,1,-1))
    for label,count in collections.Counter(t['case']for t in rows[2:-3]).items():
        assert label.split('/')[0] in doc['owners']and count==3
    for row in rows[2:-1]:
        field=row['case'].split('/')[-1]
        assert row['exit']!=0 and not row['changed'] and not row['stderr']
        assert not row['response']['certified']
        assert row['response'].get('cause',row['response'])['reason']=={
            'spec':'declaration_missing','machine_contract':'declaration_missing','nmh':'nmh_required','multi-unit':'unsupported_profile'}[field]
    assert 'main'in doc['owners']
    return dict(positive=3,omitted=18,multiUnit=2,cacheStable=True)

def decision_evidence(file):
    receipt=j(file)
    assert receipt['ok']
    tests={e['name']:e for e in receipt['tests']}
    assert len(tests)==len(receipt['tests'])
    def positive(name,engine):
        event=tests[name];answer=event['decision']
        assert not event['exit'] and answer['certified'] is True and answer['ok'] is True
        assert answer['scope']=='closed-scalar-v1'
        if engine:
            inner=answer['developmentEngine']
            assert inner['mode']=='development' and inner['certified'] is False
            assert inner['incremental']['cache']==engine
        return dict(image=answer['imageSha256'],policy=answer['policySha256'])
    old=positive('cold','written')
    assert positive('warm','hit')==old
    assert positive('altered-cache-never-published','bypass')==old
    new=positive('new-policy-previous-cache','written')
    assert positive('new-policy-clean',None)==new==positive('new-policy-recheck',None)
    assert all(old[key]!=new[key] for key in old)
    assert not tests['new-policy-previous-cache']['decision']['cacheSnapshotPresent']
    assert tests['warm']['decision']['cacheSnapshotPresent']
    reasons={}
    checks={
        'wrong-code':'spec_mismatch','wrong-code-uncached':'spec_mismatch','false-formula':'spec_mismatch',
        'narrow':'range_mismatch','narrow-uncached':'range_mismatch',
        'loosen':'budget_mismatch','loosen-uncached':'budget_mismatch',
        'uncovered-main':'declaration_missing','masked-leaf':'inactive_call','unreachable-leaf':'dead_evidence',
        'old-source-vs-new-policy':'spec_mismatch','new-intent-with-old-implementation':'spec_mismatch',
        'policy-byte-change':'policy_unapproved',
        'dynamic-lookup':'unsupported_profile','floating':'unsupported_profile','recursive':'unsupported_call','indirect':'unsupported_call',
        'admission-partial-domain':'coverage_mismatch','admission-coverage':'coverage_mismatch',
        'admission-missing-holdouts':'nmh_required','admission-dynamic-call':'unsupported_call',
        'admission-one-value':'invalid_range','admission-domain-budget':'spec_budget',
        'actual-code-over-budget':'check_rejected'
    }
    for key in ['bytes','literals','instructions','branches','rodata','branchless']:checks['admission-'+key]='budget_unacceptable'
    for key in ['policy','symbols','relocations','holdouts','trusted-root']:checks['changed-receipt-'+key]='receipt_mismatch'
    for i in range(4):checks['changed-image-'+str(i)]='verification_rejected'
    for target in ['windows-x64','linux-x64']:
        key='fault-'+target+'-'
        checks[key+'holdout-replaced']='nmh_mismatch'
        checks[key+'header']='header_mismatch'
        checks[key+'policy-replaced']='inputs_changed'
        for issue in ['wrong-root','both-images-guard','both-images-call','both-images-prologue','both-images-leaf']:
            checks[key+issue]='image_mismatch'
        for issue in ['object-leaf','false-proof','object-relocation'if target=='windows-x64'else'object-format']:
            checks[key+issue]='object_mismatch'
    for name,expected in checks.items():
        event=tests[name];answer=event['decision']
        endpoint='plan'if name.startswith('admission-')else'audit'if name.startswith('fault-')else'cli'
        assert event['exit']in (1,2)and answer['ok']is False,name
        if endpoint=='cli' or answer.get('scope')=='closed-scalar-v1':
            assert answer['certified'] is False,name
        else:
            assert answer['scope']in ('scalar-arithmetic','scalar-image')and 'certified'not in answer,name
        outer=answer['reason']
        detail=(answer.get('cause')or{}).get('reason')
        assert expected in [outer,detail],(name,expected,outer,detail)
        reasons[name]=dict(endpoint=endpoint,exit=event['exit'],reason=outer,cause=detail)
    changed=tests['new-intent-with-old-implementation']['decision']['cause']
    assert changed['inputs']==[1,0] and changed['actual']==17 and changed['expected']==23
    timing=receipt['timing'];assert timing['guardedImagesIdentical'] and not timing['compilerAddsRuntimeInstrumentation']
    for name,raw in timing['ns'].items():
        assert len(raw)==24 and min(raw)>0 and statistics.median(raw)==timing['medianNs'][name]
    return dict(host=receipt['host'],previous=old,updated=new,negatives=reasons,
                oldFormulaCounterexample={k:changed[k]for k in ('inputs','actual','expected')},
                cold=tests['cold']['ns'],warm=tests['warm']['ns'],medianNs=timing['medianNs'])
