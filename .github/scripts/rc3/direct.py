"""Qualify the public command paths from one self-contained platform archive."""
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from assemble import BILL, FULL, HOST, PY, VERSION, WIN, digest, read, record, run, sha
from check_packages import LABEL
from retention import compare


def check(home, level):
    n = home/'project/native'
    scripts = home/'project/.github/scripts/stable'
    platform = 'win64' if WIN else HOST
    archive = home/'assets'/(LABEL+platform+'-offline.zip')
    packages = read(home/'delivery/packages.json')['packages']
    pin = packages[archive.name]['sha256']
    assert digest(archive)==pin
    dest = home/('direct' if level=='all' else 'smoke')
    run(n, *PY, scripts/'install.py', archive, pin, dest, level, timeout=11600)
    box = dest/'설치 시험/native'
    data = read(dest/'kit.json')
    cc = box/'build'/FULL[HOST]
    assert digest(cc)==data['compiler']==read(home/'test/tools.json')[cc.name]
    web = json.loads(run(n, *PY, scripts/'website.py', '--root', home/'project',
                         '--native', box, capture=True))
    assert web['version']==VERSION and web['commands']
    record(dest/'website.json',web)
    run(n, *PY, 'bootstrap/portable.py', '--write')
    run(n, *PY, scripts/'profile.py', '--native', n, '--report', dest/'profile.json')
    version = json.loads(run(box, *PY, 'tests/release_version.py', capture=True))
    assert version['ok'] and version['accepted'] and version['rejected']
    record(dest/'versions.json',version)
    emitted = read(dest/'issue.out')
    assert emitted['sha256'][cc.name]==digest(cc)
    assert all(digest(dest/'설치 시험/approved-tools'/k)==v for k,v in emitted['sha256'].items())
    if level=='all':
        acceptance = dest/'설치 시험/certification-evidence/report.json'
        assert digest(acceptance)==data['certified']['reportSha256']
        assert read(acceptance)['ok'] and len(read(acceptance)['tests'])==data['certified']['checks']
        report = audit(dest, HOST, read(home/'test/tools.json'), packages, read(home/'test/lineage.json'))
        print('Verified clean installation', report, flush=True)


STREAMS = ['plan','dev','unissued','issue','certified','build','verify','run']
FILES = ['kit.json','website.json','profile.json','versions.json'] + [x+'.out' for x in STREAMS]


def audit(d, host, tools, packages, lineage):
    receipt = read(d/'kit.json')
    platform = 'win64' if host=='windows-x64' else host
    name = LABEL+platform+'-offline.zip'
    assert receipt['passed'] and receipt['host']==platform and receipt['level']=='all'
    assert receipt['archive']==name and receipt['sha256']==packages[name]['sha256']
    assert receipt['compiler']==tools[FULL[host]]
    assert [c['name'] for c in receipt['commands']]==STREAMS
    for cmd in receipt['commands']:
        key = cmd['name']
        assert digest(d/(key+'.out'))==cmd['stdout'] and cmd['stderr']==sha(b'')
        assert cmd['exit']==(2 if key=='unissued' else 0) and cmd['seconds']>=0
        if key in ('dev','plan','certified'):
            mode = 'certified' if key=='certified' else 'dev'
            assert cmd['argv'][:7]==['python','-I','-B','-S','tests/run.py','--mode',mode]
            if key=='dev':
                assert len(cmd['argv'])==7
            elif key=='plan':
                assert cmd['argv'][7:]==['--list']
            else:
                assert cmd['argv'][7:]==['--tools','../approved-tools','--out','../certification-evidence']
    plan = read(d/'plan.out')
    calls = [json.loads(line) for line in (d/'dev.out').read_bytes().splitlines()]
    summary = compare(host, receipt, plan, calls, lineage)
    unissued = read(d/'unissued.out')
    assert unissued['ok'] is False and unissued['certified'] is False and unissued['reason']=='certifier_unavailable'
    issued = read(d/'issue.out')
    assert issued['target']==host and issued['policySha256']==BILL and issued['sha256'][FULL[host]]==receipt['compiler']
    certified = read(d/'certified.out')
    assert certified==receipt['certified'] and certified['ok'] and certified['host']==host
    assert certified['mode']=='certified' and certified['checks']==(158 if platform=='win64' else 157)
    for verb in ('build','verify'):
        status = read(d/(verb+'.out'))
        assert status==receipt[verb] and status['ok'] is True and status['certified'] is True
        assert status['scope']=='closed-scalar-v1' and status['command']==verb and status['policySha256']==BILL
        assert status['imageSha256']==receipt['image']==status['artifactSha256']
    assert receipt['value']==int((d/'run.out').read_bytes())==955
    assert read(d/'versions.json')==dict(ok=True,accepted=7,rejected=29)
    site = read(d/'website.json')
    assert site['version']==VERSION and site['commands']['compiler']==receipt['compiler']
    assert len(site['static']['downloads'])==10 and site['static']['anchors']>0
    profile = read(d/'profile.json')
    assert profile['ok'] and profile['host']==host and profile['products']==tools
    assert len(profile['cases'])==26 and profile['commands']==sum(len(row['commands']) for row in profile['cases'])==146
    return dict(**summary, certified=certified['checks'], image=receipt['image'], example=receipt['value'],
                archive=receipt['sha256'], cli=profile['commands'], website=site['static'])


if __name__=='__main__':
    assert __debug__ and sys.argv[2:] in (['all'],['smoke'])
    check(Path(sys.argv[1]).resolve(strict=True),sys.argv[2])
