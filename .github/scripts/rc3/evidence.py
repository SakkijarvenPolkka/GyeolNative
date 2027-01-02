"""Check both exported records using the trusted scripts from the release commit."""
from pathlib import Path
from collections import Counter
from itertools import product
import argparse
import json
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from assemble import ARCHIVES, BILL, FULL, SEED, VERSION, digest, read, record, sha
from check_packages import manifest, LABEL, EDITIONS
from export import FIXED, REPORTS, COMPAT
from audit_run import audit as audit_suite
from audit_workers import audit as audit_workers
from audit_cli import read_trace, pipeline, wire, nodes, decision_evidence
import release_audit
import field


def approved(reply, pin):
    assert reply['ok'] is True and reply['certified'] is True
    assert reply['scope'] == 'closed-scalar-v1' and reply['policySha256'] == pin
    assert re.fullmatch('[0-9a-f]{64}', reply['imageSha256'])
    return reply['imageSha256']


def examples(folder, host, settings, stamp, tools):
    path = folder/'acceptance/report.json'
    log = read(path)
    assert log['host'] == host and log['ok'] and log['installation'] == settings['installations'][host]
    count = len(log['tests'])
    assert count == (150 if host == 'windows-x64' else 149) + 8
    archived = read(folder/'acceptance/archived.json')
    assert archived['ok'] and archived['host']==host and archived['variants']==10
    assert archived['receipts'].keys()==FULL.keys()
    reviewed = decision_evidence(path)
    base = read(folder/'acceptance/metered-bill-results.json')
    assert base == [[q,r,500+17*q-r] for q in range(51) for r in range(8)]
    parcels = read(folder/'acceptance/parcel-results.json')
    assert parcels == [[w,d,z,v,1200+80*z+19*w+3*d-v] for w,d,z,v in
                       product((1,3,6), (0,8,9), range(-1,3), (0,3,5))]
    evidence = read(folder/'cert.json')
    trace = pipeline(folder/'pipeline', host=='linux-x64')
    historical = read_trace(folder/'trace', host=='linux-x64')
    assert historical['installed'][FULL[host]] == read(folder/'test/previous.json')[FULL[host]]
    assert historical['images']==44 and trace['images']==24
    assert trace['installed'] == settings['installations'][host]['sha256']
    ref = read(folder/'test/issuers.json')[FULL[host]]
    diff = wire(read(folder/'wire/wire.json'), tools[FULL[host]], ref)
    declarations = nodes(read(folder/'nodes/coverage.json'))
    assert evidence == json.loads(json.dumps(dict(commands=trace, historical=historical, functions=declarations,
                                                 differential=diff, decisions=reviewed)))
    return dict(acceptance=count, negativeDecisions=len(reviewed['negatives']), verified=trace['ordinary'],
                denied=trace['denied'], images=trace['images'], priorImages=historical['images'],
                compilerCalls=trace['verdict']['compilerCalls'], omissions=declarations, wire=diff,
                bill=len(base), parcel=len(parcels), guardedImagesIdentical=True,
                medianNs=reviewed['medianNs'], coldNs=reviewed['cold'], warmNs=reviewed['warm'])


def structures(folder, expected):
    result = read(folder/'boundaries/result.json')
    assert result['ok'] and result['installation'] == expected
    assert result['activePreserved'] and result['crashReclaimed'] and result['warmHit']
    assert result['blockedSlots'] == 32 and result['sharedMarkerPreserved']
    assert result['unknownOwnersPreserved'] == 2
    assert result['positiveVariants'] == 4 and result['executionChecks'] == 20
    denied = Counter()
    bad_names = {}
    decisions = result['decisions']
    assert len(decisions) == 48
    for item in decisions:
        req = item['argv'][0]
        name = item['suite']
        reply = item['result']
        if item['code'] == 0:
            approved(reply, BILL)
            assert req == reply['command']
        else:
            assert item['code'] in (1,2) and reply['certified'] is False and reply['ok'] is False
            reason = reply.get('cause', reply)['reason']
            denied[reason] += 1
            if reason in ('dependency_mismatch','inactive_constant'):
                bad_names.setdefault(name, []).append(req)
    assert len(bad_names) == 10 and all(verbs == ['check','build','verify'] for verbs in bad_names.values())
    assert result['structuralRefusals'] == 30
    assert denied == Counter(dependency_mismatch=18, inactive_constant=12, stage_busy=2, stage_collision=1)
    active = [v['result'] for v in decisions if v['suite'] == 'interruption']
    assert active[0]['reason'] == 'stage_busy' and active[1]['recoveredStage'].endswith('/interrupted')
    assert active[2]['developmentEngine']['incremental']['cache'] == 'hit'
    assert active[1]['imageSha256'] == active[2]['imageSha256'] == active[3]['imageSha256']
    return dict(decisions=len(decisions), refused=dict(denied), executions=result['executionChecks'],
                recovery=True, blockedSlots=result['blockedSlots'], unknownOwners=2, hardlink=True)


def apps(folder, host, settings, stamp, tools):
    commit = stamp['commit']
    entropy = bytes.fromhex(settings['salt']) + bytes.fromhex(commit)
    report = read(folder/'holdout/result.json')
    assert report['ok'] and report['commit'] == commit and report['host'] == host
    assert report['planSha256'] == digest(folder/'test/post-freeze.json')
    assert len(report['cases']) == settings['caseCount'] == 8
    for i, row in enumerate(report['cases']):
        key = bytes.fromhex(sha(entropy + bytes([i])))
        assert row['index'] == i and row['exit'] == 0 and row['buildNs'] > 0
        family, a, b = row['family'], row['a'], row['b']
        if i % 2:
            assert family == 'offset' and b == 2+key[8]%27 and a-b == 17
        else:
            assert family == 'partition' and a == 2+key[8]%13 and a+b == 17
        approved(row['decision'], BILL)
        assert row['wrong']['reason'] == 'spec_mismatch' and row['wrong']['actual'] != row['wrong']['expected']
        assert row['missingData']['reason'] == 'inactive_constant' and len(row['staticCost']) == 5
        points = [(0,0),(0,7),(50,7),(27,4),(1,1)] + [(key[k]%51,key[k+1]%8) for k in range(11,30,2)]
        assert row['samples'] == [[x,y,500+17*x-y] for x,y in points]
    app = read(folder/'field/result.json')
    domain = field.DOMAINS[int(sha(entropy+b'inventory'),16) % len(field.DOMAINS)]
    assert app['ok'] and app['commit'] == commit and app['unmodifiedChoice']
    assert app['domain'] == domain[0] and app['compiler'] == tools[FULL[host]]
    assert len(app['versions']) == 2
    runs = 0
    for revision, row in enumerate(app['versions'],1):
        pin = field.APPROVED[domain[0]][revision-1]
        assert row['revision'] == revision and row['approved'] == pin == sha(field.policy(domain, revision))
        expected = field.oracle(domain, revision)
        assert [r['label'] for r in row['builds']] == ['fresh','cached','reordered']
        images = []
        for i, entry in enumerate(row['builds']):
            assert entry['source'].encode() == field.source(domain, revision, int(i==2))
            image = approved(entry['decision'],pin)
            assert approved(entry['verify'],pin) == image and entry['values'] == expected
            assert entry['ns'] > 0
            if i < 2:
                assert entry['decision']['developmentEngine']['incremental']['cache'] == ['written','hit'][i]
            images.append(image)
            runs += len(entry['values'])
        assert images[0] == images[1]
        rejects = ['spec_mismatch']
        if revision == 2:
            old = row['previousSnapshot']
            assert approved(old,pin) == images[0] and not old['cacheSnapshotPresent']
            assert old['developmentEngine']['incremental']['cache'] == 'written'
            rejects.insert(0,'constant_mismatch')
        assert [r['cause']['reason'] for r in row['checks']] == rejects
        assert all(r['certified'] is False and r['ok'] is False for r in row['checks'])
    assert runs == 720
    return dict(holdouts=8, holdoutRuns=120, holdoutRefusals=16, application=domain[0],
                revisions=2, applicationRuns=runs, applicationRefusals=3)

def diagnostics(folder, host, tools, issuers):
    data = read(folder/'diagnostics/report.json')
    assert data['ok'] and data['host'] == host
    assert data['issuer'] == issuers[FULL[host]] and data['compiler'] == tools[FULL[host]]
    assert data['runner'] == digest(HERE/'development.py') and data['observer'] == digest(HERE/'diagnostics.py')
    expected = read(HERE/'unextended.json')[host]['counts']
    assert Counter(p['suite'] for p in data['pairs']) == expected
    assert len(data['pairs']) == (45 if host == 'windows-x64' else 10)
    cases = read(HERE/'baseline.json')['hosts'][host]['rc2']['suites']
    for label, count in expected.items():
        group = data['tests'][label]
        assert group['passed'] == cases[label]
        assert group['diagnostics'] + group['programs'] == count
        assert group['success'] == group['fields'] + count
    for row in data['pairs']:
        assert row['earlier'] == row['development'] and row['earlierStderr'] == row['developmentStderr']
        assert sha(bytes.fromhex(row['earlier'])) == row['releaseSha256'] == row['devSha256']
    denied = data['ordinaryRefusals']
    assert len(denied) == 7
    for row in denied:
        assert row['unchanged'] and row['exit'] != 0 and row['sha256'] == sha(row['stdout'].encode())
        answer = json.loads(row['stdout'])
        assert answer['ok'] is False
        if row['origin'] == 'host':
            assert host == 'linux-x64' and row['released'] == row['stdout'] and answer['code'] == 'S500'
        else:
            assert answer['certified'] is False and answer['reason'] == row['reason']
    return dict(comparisons=len(data['pairs']), refused=len(denied))


def packages(folder, host, tools):
    reports = folder/'delivery'
    info = read(reports/'packages.json')
    sources = {k:v for k,v in read(folder/'test/inputs.json').items() if k.startswith('native/')}
    listing = ''.join(v+'  '+k+'\n' for k,v in sorted(sources.items())).encode('utf8')
    assert info['ok'] and info['version']==VERSION and info['distribution']==len(sources)
    assert info['sourceManifestSHA256']==sha(listing)
    assert info['toolDigests']==tools and set(info['packages'])=={LABEL+x+'.zip' for x in EDITIONS}
    def pin(label):
        return info['packages'][LABEL+label+'.zip']['sha256']
    pairs = read(reports/'abi.json')
    assert pairs['archive'] == pin('kernels') == read(reports/'kernels.json')['archive']
    assert pairs['objectCount'] == 22 and pairs['sameLeafPairs'] == 11
    assert pairs['negativeControls'] == 98 and pairs['disabledValidation'] == 10
    images = read(reports/'images.json')
    assert images['archive'] == pin('bmp') == read(reports/'examples.json')[LABEL+'bmp.zip']
    assert images['invalid'] == 4 and len(images['images']) == 4
    assert any(x['pixels'] == 3840*2160 for x in images['images'])
    assert read(reports/'verifiers.json')['archive'] == pin('verifiers')
    smoke = read(reports/'standalone.json')
    assert smoke['ok'] and smoke['rows'] == 165 and smoke['wrongRow'] == 'spec_mismatch'
    assert set(smoke['targets']) == set(FULL) and len(smoke['tools']) == 3
    assert all(tools[k] == pin for k,pin in smoke['tools'].items())
    app = read(reports/'installed.json')
    assert app['ok'] and app['host'] == host and app['version'] == VERSION
    assert app['installed'][FULL[host]] == tools[FULL[host]]
    assert app['sum'] == 4950 and app['bill'] == 955 and app['refusal']['reason'] == 'certifier_unavailable'
    assert not app['development']['certified'] and app['development']['mode'] == 'development'
    assert set(app['commands']) == {'check','build','verify'}
    assert len({approved(row, BILL) for row in app['commands'].values()}) == 1
    assert len(app['auxiliary']) == 3
    assert all(not r['certified'] and r['reason'] == 'certifier_unavailable' for r in app['auxiliary'].values())
    return info['packages']


def integrity(folder, host, tools, previous, historical=False):
    from integrity import AUDITOR, LIN, WINHOST
    report = read(folder/('historic-integrity' if historical else 'integrity')/'report.json')
    current = read(folder/'test/inputs.json')
    assert report['host'] == host and report['ok']
    assert report['originalGate'] == AUDITOR == read(folder/'compat/inputs.json')['native/tests/native_integrity.py']
    if historical:
        assert report['role'] == digest(HERE/'broker_role.py')
    else:
        assert report['role'] == current['native/tests/cert_broker_role.py']
        deployed = read(folder/'integrity/direct.json')
        assert deployed['brokerRejections'] == {LIN:11, WINHOST:15}
        assert deployed['ok'] and deployed['standalone'] == report['actual']['standalone']
        assert deployed['rejected'] == report['actual']['rejected']
        assert deployed['workerRejections'] == report['actual']['workerRejections']
    assert report['originalHost'] == previous[FULL[host]] and report['candidateHost'] == tools[FULL[host]]
    assert 'unreviewed Linux syscall 89' in report['originalRefusals'][LIN]
    assert 'unexpected process reference call win:run' in report['originalRefusals'][WINHOST]
    assert report['mutations'] == {LIN:11,WINHOST:11}
    for role in ('original','actual'):
        info = report[role]
        assert info['ok'] and info['rejected'] == 13 and info['workerRejections'] == 18
        assert info['sources']['workerFork'] and info['sources']['workerImage']
        check = info['standalone']
        assert check['emptyPath'] and check['executedInputs'] == [0,7,100]
        assert check['changedSymbolRejected'] and check['importedImagesRejected'] == 2
    assert report['actual']['standalone'] == report['original']['standalone']
    profile = report['build']
    assert profile['controls'] == 8 and profile['emptyPath'] and profile['importedImagesRejected'] == 4
    assert profile['compiler'] == report['candidateHost']
    if host == 'windows-x64':
        assert profile['profile'] == 'combined' and profile['observer'] == 'Job Object'
        assert len(profile['results']) == 18
        assert [r['workers'] for r in profile['results']] == [0,0,0,0,4,2,0]*2+[0]*4
    else:
        assert profile['profile'] == 'cache' and profile['observer'] is None
        assert len(profile['results']) == 12 and all(r['workers'] is None for r in profile['results'])
    return dict(oldGate=AUDITOR, profile=report['extension'], brokerMutations=22, controls=13,
                workerControls=18, builds=len(profile['results']), buildControls=8)


def boot(folder, host, tools, issuers):
    other = next(t for t in FULL if t != host)
    one, prior, two = [read(folder/(s+'.json')) for s in ('boot','prior','matching')]
    for origin, row in [('rc2',one),('rc3',prior),('project/native/build',two)]:
        repeat = origin=='project/native/build'
        assert row['host'] == host and row['ok'] and row['generations'] == 4
        assert row['matching'] == bool(repeat) and row['path'] == ''
        assert row['source'] == 'project/native'
        assert row['issuers'] == origin
        assert row['peer'] == ('project/native/build' if repeat else None)
        source = tools if repeat else issuers if origin=='rc2' else read(folder/'test/previous.json')
        assert row['fullIssuer'] == source[FULL[host]] and row['seedIssuer'] == source[SEED[host]]
        assert len(row['uninstalledRefusals']) == 2
        for trial in row['uninstalledRefusals']:
            assert trial['decision'] == dict(ok=False,certified=False,mode='policy',reason='certifier_unavailable')
        p = row['products']
        assert p['full'] == p['optimized'] == tools[FULL[host]]
        assert p['seed'] == tools[SEED[host]] and p['history'] == tools['gyeol-history.exe']
        assert p['fullCross'] == tools[FULL[other]] and p['seedCross'] == tools[SEED[other]]
    assert one['products'] == prior['products'] == two['products']
    return dict(generations=[r['generations'] for r in (one,prior,two)],
                calls=[r['calls'] for r in (one,prior,two)], issuers=['rc2','rc3','candidate'],
                products=one['products'])


def provenance(folder, host, commit):
    t = folder/'test'
    meta = read(t/'commit.json')
    assert meta['host'] == host and meta['version'] == VERSION
    assert meta['commit'] == commit and re.fullmatch('[0-9a-f]{40}', commit)
    assert re.fullmatch('[0-9a-f]{40}', meta['tree'])
    assert meta['products'] == digest(t/'tools.json') and meta['projectInputs'] == digest(t/'inputs.json')
    for f in FIXED:
        if f in ('baseline.json', 'order.json', 'development.py', 'unextended.json'):
            assert digest(t/f) == digest(HERE/f)
    inputs = read(t/'inputs.json')
    original = read(HERE/'baseline.json')['publicTests']
    paired_inputs = read(folder/'compat/inputs.json')
    assert len(original) == 336 and all(paired_inputs[k] == v for k,v in original.items())
    release_audit.lineage(folder)
    settings = read(t/'post-freeze.json')
    assert settings['commit'] == commit and settings['policy'] == BILL
    assert settings['fixture'] == inputs['native/examples/certified-bill/bill.gy']
    assert re.fullmatch(r'[a-f0-9]{64}', settings['salt'])
    products = read(t/'tools.json')
    assert len(products) == 9 and all(re.fullmatch('[0-9a-f]{64}',v) for v in products.values())
    previous = read(t/'issuers.json')
    assert len(previous) == 4
    for target, _, full, seed in ARCHIVES.values():
        assert previous[FULL[target]] == full and previous[SEED[target]] == seed
        installed = settings['installations'][target]
        assert installed['policySha256'] == BILL and installed['target'] == target
        assert installed['sha256'][FULL[target]] == products[FULL[target]]
        name = 'gyeol-verify' + ('.exe' if target=='windows-x64' else '')
        assert installed['sha256'][name] == products[name]
    return meta, settings, products, previous


def gate(folder, host, commit):
    meta, settings, tools, previous = provenance(folder, host, commit)
    paths = {p.relative_to(folder).as_posix():p for p in folder.rglob('*') if p.is_file()}
    entries = {path:file.read_bytes() for path,file in paths.items() if path != 'SHA256SUMS'}
    assert paths['SHA256SUMS'].read_bytes() == manifest(entries)
    allowed = set(REPORTS) | {'boot.json','prior.json','matching.json'} | {'test/'+k for k in FIXED}
    allowed.update('compat/'+k for k in COMPAT)
    if host == 'linux-x64':
        allowed.update(f'{p}/{t}-{i}.trace' for p in ('workers','direct-workers') for t in FULL for i in range(1,5))
    assert allowed <= set(entries)
    assert all(p.startswith('compat/round/') for p in set(entries)-allowed)
    suite = audit_suite(folder/'compat', folder/'compat/round', lineage=read(folder/'test/lineage.json'))
    assert suite['host'] == host and suite['allIncludingCLI'] and suite['mode'] == 'paired'
    assert suite['checks'] == suite['baselineChecks']+14 and suite['suites'] == 174 and suite['cli'] == 146
    if host == 'windows-x64':
        assert read(folder/'compat/round/summary.json')['suites']['binary'] == 637
    workers = audit_workers(folder/'compat', folder/'workers')
    assert workers['passed'] and workers['host'] == host and workers['functions'] == 70000
    assert workers['matchedImages'] == 8 and workers['verifiedExecutions'] == 16
    assert [g['observed'] for g in workers['schedules'] if g['requested']==4] == [[4,4],[4,4]]
    release = release_audit.evaluate(folder,host,tools,workers,settings)
    assert release['publicCLI']['checks']==suite['checks']
    return dict(metadata=meta, manifest=digest(paths['SHA256SUMS']), products=tools, packages=packages(folder,host,tools),
                release=release, priorIntegrity=integrity(folder,host,read(folder/'test/previous.json'),previous,True),
                integrity=integrity(folder,host,tools,previous),
                boot=boot(folder,host,tools,previous), regression=suite, workers=workers,
                certification=examples(folder,host,settings,meta,tools), diagnostics=diagnostics(folder,host,tools,previous),
                dependency=structures(folder,settings['installations'][host]), applications=apps(folder,host,settings,meta,tools))

def qualify(windows, linux, commit):
    roots = {'windows-x64':windows, 'linux-x64':linux}
    reports = {host:gate(path, host, commit) for host,path in roots.items()}
    first, second = reports.values()
    assert first['products'] == second['products'] and first['packages'] == second['packages']
    assert read(windows/'test/inputs.json') == read(linux/'test/inputs.json')
    assert read(windows/'test/post-freeze.json')['salt'] != read(linux/'test/post-freeze.json')['salt']
    assert first['metadata']['tree'] == second['metadata']['tree']
    assert read(windows/'additional/report.json')['draw']!=read(linux/'additional/report.json')['draw']
    assert first['release']['additional']==second['release']['additional']
    assert first['release']['lineage']==second['release']['lineage']
    assert read(windows/'test/lineage.json')==read(linux/'test/lineage.json')
    assert read(windows/'delivery/packages.json')==read(linux/'delivery/packages.json')
    assert first['metadata']['run'] == second['metadata']['run']
    assert first['workers']['artifactHashes'] == second['workers']['artifactHashes']
    assert first['workers']['source'] == second['workers']['source']
    assert read(windows/'acceptance/report.json')['artifacts'] == read(linux/'acceptance/report.json')['artifacts']
    for item in ('products','packages'):
        for row in reports.values():
            del row[item]
    return dict(version=VERSION, commit=commit, tree=first['metadata']['tree'],
                run=first['metadata']['run'], rc2=read(HERE/'baseline.json')['rc2'],
                products=read(windows/'test/tools.json'), packages=read(windows/'delivery/packages.json')['packages'],
                sourceManifestSHA256=read(linux/'delivery/packages.json')['sourceManifestSHA256'],
                scope='closed-scalar-v1', policyProfiles=['closed-i64-v1','closed-i64-v2'], hosts=reports, ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('windows', type=Path)
    parser.add_argument('linux', type=Path)
    parser.add_argument('--commit', required=True)
    parser.add_argument('--summary', type=Path, help='compare a published verification.json')
    parser.add_argument('--require-all', required=True, action='store_true')
    args = parser.parse_args()
    result = qualify(args.windows, args.linux, args.commit)
    if args.summary:
        assert read(args.summary) == result
    print(json.dumps(result, sort_keys=True))
