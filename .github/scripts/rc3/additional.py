"""Run issued tools, named dependence, cache, file paths and held-out grammar cases."""
from pathlib import Path
import ast
import json
import re
import subprocess as sp
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from retention import history
from assemble import BILL, PARCEL, FULL, HOST, WIN, PY, digest, read, record, sha

LANES = {'grammar':5, 'equal-roles':3, 'zero-literals':4, 'byte-budget':3, 'folded-data':4, 'dead-term':4}


def checklist(host):
    return {'digest','issuer_io','modes','mode-plan','issue-parcel','entry-bill','entry-parcel','admission','diagnostics',
            'paths','certified_cache','cert_concurrency','project_named','dependency_bits',
            'project_constant_folding','scalar_identities','scalar_boundary_witness','nmh_hygiene','nmh_grammar_test','replay',
            'windows_certifier_status' if host=='windows-x64' else 'certification_linux',
            *LANES, *('artifacts-'+x for x in FULL)}


def checks(home):
    native = home/'project/native'
    dest = home/'additional'
    dest.mkdir()
    tools = home/HOST
    cc = native/'build'/FULL[HOST]
    bill = native/'examples/certified-bill'
    parcel = native/'examples/certified-parcel'
    assert digest(bill/'gyeol.policy.json') == BILL and digest(parcel/'gyeol.policy.json') == PARCEL
    installed = read(tools/'installation.json')
    data = dict(host=HOST, compiler=digest(cc), installation=installed, calls={}, lanes={})
    assert data['compiler']==installed['sha256'][cc.name] and installed['policySha256']==BILL
    callers = data['calls']
    def invoke(key, file, *args, unittest=False):
        assert key not in callers
        script = native/file
        task = sp.run([*PY, script, *args], cwd=native, capture_output=True,
                      stdin=sp.DEVNULL, timeout=1200)
        assert not task.returncode, (key,task.returncode,task.stdout[-330:],task.stderr[-600:])
        if unittest:
            tree = ast.parse(script.read_bytes())
            total = sum(1 for c in tree.body if isinstance(c,ast.ClassDef) for fn in c.body
                        if isinstance(fn,ast.FunctionDef) and fn.name.startswith('test_'))
            result = re.fullmatch(rb'([.]+)\n-+\nRan (\d+) tests in [0-9.]+s\n\nOK\n',
                                  task.stderr.replace(b'\r',b''))
            assert not task.stdout and result and int(result[2])==len(result[1])==total>0
        else:
            assert not task.stderr, (key,task.stderr[-520:])
        callers[key] = dict(script='native/'+file, source=digest(script), exit=task.returncode,
                            stdout=sha(task.stdout), stderr=sha(task.stderr))
        print('PASS', HOST, key, flush=True)
        return task.stdout
    def test(label,*args):
        return invoke(label, 'tests/'+label+'.py', *args)
    policy = ['--policy', bill/'gyeol.policy.json','--approve-sha256', BILL]
    data['digest'] = json.loads(invoke('digest','tests/certification_digest.py','--compiler',cc,*policy))
    data['issuerFiles'] = json.loads(test('issuer_io','--compiler',cc))
    data['modes'] = json.loads(invoke('modes','tests/runner_modes.py'))
    data['planRaw'] = invoke('mode-plan','tests/run.py','--mode','dev','--list').decode('utf-8')
    second = dest/'승인 도구'
    other = json.loads(invoke('issue-parcel','bootstrap/certify.py','--compiler',cc,'--policy',parcel/'gyeol.policy.json',
                              '--approve-sha256',PARCEL,'--out',second))
    assert other['policySha256']==PARCEL and other['sha256'][cc.name]==digest(cc)
    for label, cabinet in [('bill',tools),('parcel',second)]:
        data[label]=json.loads(invoke('entry-'+label,'tests/contracted_entry.py','--tools',cabinet))
    for target in FULL:
        key = 'artifacts-'+target
        output = json.loads(invoke(key,'tests/project_artifacts.py','--target',target,'--tools',tools))
        assert output['target']==target
        data[key]=dict(hashes=output['hashes'], checks=len(output['tests']))
    invoke('admission','tests/policy_admission.py','--compiler',cc)
    invoke('diagnostics','tests/project_diagnostics.py','--tools',tools)
    if WIN:
        test('windows_certifier_status','--host',cc,'--out',dest/'process.json')
    else:
        test('certification_linux','--tools',tools,'--out',dest/'process')
    invoke('paths','tests/cert_paths.py','--compiler',tools/cc.name,'--source',bill/'bill.gy')
    for case in ['certified_cache','cert_concurrency']:
        test(case,'--tools',tools,'--out',dest/case)
    for case in ['project_named','dependency_bits','project_constant_folding']:
        test(case,'--compiler',cc,'--out',dest/case)
    data['named']=read(dest/'project_named/results.json')
    data['identities']=json.loads(test('scalar_identities','--compiler',cc))
    verifier=tools/('gyeol-verify.exe' if WIN else 'gyeol-verify')
    data['boundaryWitness'] = test('scalar_boundary_witness','--compiler',cc,'--verifier',verifier).decode('utf-8')
    test('nmh_hygiene','--compiler',cc)
    invoke('nmh_grammar_test','tests/nmh_grammar_test.py', unittest=True)
    for lane, count in LANES.items():
        invoke(lane,'tests/nmh_holdout.py','--tools',tools,'--lane',lane,'--cases',str(count),'--out',dest/lane)
        data['lanes'][lane] = read(dest/lane/'summary.json')
        for index in range(count):
            report = read(dest/lane/f'case-{index}.json')
            assert report['frozen']==data['lanes'][lane]['frozen']
            assert re.fullmatch('[a-f0-9]{64}',report['seed'])
    first = dest/'grammar/case-0.json'
    invoke('replay','tests/nmh_holdout.py','--tools',tools,'--replay',first,'--out',dest/'replay')
    replay = read(dest/'replay/case-0.json')
    assert replay['seed']==read(first)['seed'] and replay['frozen']==read(first)['frozen']
    data['replay'] = read(dest/'replay/summary.json')
    data['draw'] = read(first)['seed']
    assert all(digest(tools/k)==v for k,v in installed['sha256'].items())
    assert data['compiler']==digest(cc)
    audit(data, HOST, read(home/'test/inputs.json'), installed)
    record(dest/'report.json',data)


def audit_plan(host, modes, plan):
    # The Windows process-isolation test is mandatory, but its result is
    # reported separately from the 174 historical regression totals.
    previous = history()['hosts'][host]
    release = previous['rc2']
    counted, separate = set(release['suites']), set(release['separate'])
    assert len(counted) == 174 and counted.isdisjoint(separate)
    assert set(previous['plan']) == counted | separate
    assert plan == dict(mode='dev', host='win32' if host=='windows-x64' else 'linux',
                        partial=False, optionalSkipped=release['optionalSkipped'], plan=previous['plan'])
    assert list(plan['plan']) == read(HERE/'order.json')[host]
    assert modes['ok'] is True and modes['planned'] == len(plan['plan']) == len(counted) + len(separate)
    assert modes['refusals']>0 and modes['developmentChecks'] == release['suites']['diagnostics']


def audit(data,host,sources,installed):
    assert data['host']==host and data['compiler']==installed['sha256'][FULL[host]]
    assert data['installation']==installed and data['calls'].keys()==checklist(host)
    for key,event in data['calls'].items():
        assert event['exit']==0 and event['source']==sources[event['script']]
        assert re.fullmatch('[a-f0-9]{64}',event['stdout'])
        if key!='nmh_grammar_test':
            assert event['stderr']==sha(b'')
    io=data['issuerFiles']
    assert io['ok'] and io['host']==host and io['preserved'] and io['refused']==len(io['missing'])+1
    assert set(io['missing'])=={'verify_scalar.gy','cert/driver.gy','cert/paths.gy','cert/sha256.gy',
                                'cert/'+host.split('-')[0]+'.gy'}
    assert sha(data['planRaw'].encode('utf-8')) == data['calls']['mode-plan']['stdout']
    audit_plan(host, data['modes'], json.loads(data['planRaw']))
    d=data['digest']
    assert d['ok'] and d['digestComparisons']>0 and d['artifactComparisons']==2
    assert d['missingUnitRefused'] and d['commentIndependentIssue']
    for name in ('bill','parcel'):
        row=data[name]
        assert row['ok'] and row['fixture']=='certified-'+name and row['invalid']>=11
        assert row['host']==host and row['cases'] and all(r['variants']==5 for r in row['cases'])
    for target in FULL:
        artifacts=data['artifacts-'+target]
        assert len(artifacts['hashes'])==4 and artifacts['checks']>len(artifacts['hashes'])
    cases=data['named']
    roles={r['case']:r for r in cases['cases']}
    assert cases['host']==host and not cases['failures'] and cases['positive']==len(roles)==len(cases['cases'])
    assert cases['negative']==sum(len(r['refused']) for r in roles.values())
    assert cases['runs']==sum(r['runs'] for r in roles.values())>0
    assert roles['same-value']['refused']=={'other-index':'dependency_mismatch','other-name':'inactive_constant'}
    assert roles['roles']['refused']=={'other-role':'dependency_mismatch','literal':'inactive_constant'}
    assert {'multi','subset','permutation','mixed-order','mixed-factor','mixed-logic','distribution'}<=set(roles)
    assert data['lanes'].keys()==LANES.keys()
    frozen=data['replay']['frozen']
    assert frozen['host']==host and frozen['compiler']==data['compiler']
    verifier='gyeol-verify'+('.exe' if host=='windows-x64' else '')
    assert frozen['verifier']==installed['sha256'][verifier]
    assert sha(data['boundaryWitness'].encode('utf-8')) == data['calls']['scalar_boundary_witness']['stdout']
    boundary = json.loads(data['boundaryWitness'])
    assert boundary['host'] == host and boundary['ok'] and boundary['compiler'] == data['compiler']
    assert boundary['verifier'] == installed['sha256'][verifier]
    assert len({item['unit'] for item in boundary['cases']}) == len(boundary['cases']) == 5
    assert boundary['checked'] == boundary['wrong'] == len(FULL)*len(boundary['cases'])
    assert boundary['inert'] == 3*len(FULL)
    assert boundary['executions'] == sum(item['executions'] for item in boundary['cases'])
    for item in boundary['cases']:
        assert item['executions'] >= 19 and item['objects'].keys() == FULL.keys()
        assert all(re.fullmatch('[a-f0-9]{64}', v) for v in [item['unit'], item['image'], *item['objects'].values()])
    assert set(frozen['inputs'])==set(io['missing'])|{'bootstrap/certify.py','tests/nmh_grammar.py','tests/nmh_holdout.py'}
    assert all(sources['native/'+k]==v for k,v in frozen['inputs'].items())
    for name, row in data['lanes'].items():
        assert row['ok'] and row['mode']=='fresh' and row['lane']==name
        assert row['frozen']==data['replay']['frozen'] and row['completed']==LANES[name]
        if name=='byte-budget':
            # Each draw is an independently generated over-budget negative control.
            assert row['rejectedBuilds']==row['completed'] and row['programs']==row['runtimePoints']==0
        else:
            assert row['programs'] and row['runtimePoints']>0 and row['rejectedBuilds']>0
    assert data['replay']['mode']=='replay' and data['replay']['ok'] and data['replay']['completed']==1
    assert re.fullmatch('[a-f0-9]{64}',data['draw'])
    return dict(positive=cases['positive'], negative=cases['negative'], runtime=cases['runs'],
                sameValue=dict(positive=1,negative=len(roles['same-value']['refused'])),
                boundary={k:boundary[k] for k in ('checked','executions','wrong','inert')},
                issuerIO=io['refused'], checks=len(data['calls']), draws=sum(LANES.values()), replay=1, digest=d)


if __name__=='__main__':
    assert __debug__
    checks(Path(sys.argv[1]).resolve(strict=True))
