"""Execute a single qualification phase. Every subprocess must complete successfully."""
from pathlib import Path
import json
import os
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from assemble import HOST, FULL, PY, digest, read, run, record
from audit_cli import read_trace, pipeline, wire, nodes, decision_evidence


def phase(home, which):
    n = home / 'project/native'
    t = home / 'test'
    products = read(t/'tools.json')
    issuers = read(t/'issuers.json')
    stamp = read(t/'commit.json')
    assert stamp['host'] == HOST and stamp['commit'] == os.environ.get('GITHUB_SHA', stamp['commit'])
    for file, pin in read(t/'inputs.json').items():
        assert digest(home/'project'/file) == pin, file
    for file, pin in products.items():
        assert digest(n/'build'/file) == pin, file
    for file, pin in issuers.items():
        assert digest(home/'rc2'/file) == pin, file
    lab = home/'compat'
    paired = lab/'test'
    old = home/'history/project/native'
    for file, pin in read(t/'previous.json').items():
        assert digest(home/'rc3'/file) == pin, file
    for file, pin in read(paired/'inputs.json').items():
        assert digest(lab/'project'/file) == pin, file
    for file, pin in products.items():
        assert digest(lab/'project/native/build'/file) == pin, file
    sample = n/'examples/certified-bill'
    tools = home/HOST
    def test(script, *args, seconds=1200, scripts=t):
        path = scripts/(script+'.py')
        assert digest(path) == digest(HERE/path.name)
        run(n, *PY, path, *args, timeout=seconds)
    if which == 'integrity':
        original = home/'history/test'
        assert read(original/'tools.json') == read(t/'previous.json')
        assert digest(old/'build'/FULL[HOST]) == read(t/'previous.json')[FULL[HOST]]
        for item in ('assemble.py','baseline.json','broker_role.py','development.py','integrity.py','legacy.py'):
            assert digest(original/item)==digest(HERE/item)
        test('integrity', old, home/'historic-integrity', '--archives', home/'rc2', '--build', scripts=original)
        test('integrity', lab/'project/native', home/'integrity', '--archives', home/'rc2', '--build', '--candidate')
        data = json.loads(run(n, *PY, 'tests/native_integrity.py', '--standalone', capture=True))
        assert data['ok'] and data['brokerRejections'] == {'host/linux.gya':11, 'host/windows.gya':15}
        record(home/'integrity/direct.json', data)
    elif which == 'cert':
        run(n, *PY, 'tests/certification.py', '--tools', tools, '--out', home/'acceptance')
        test('compat', home, 'trace')
        run(n, *PY, 'tests/cert_pipeline.py', tools, sample, home/'pipeline')
        checks = json.loads(run(n, *PY, 'tests/certification_evidence.py', '--tools', tools,
                                '--acceptance', home/'acceptance', capture=True))
        assert checks['ok'] and checks['host'] == HOST
        record(home/'acceptance/archived.json', checks)
        test('omissions', tools, sample, home/'nodes')
        test('wire', n, home/'rc2', home/'wire')
        cc = FULL[HOST]
        result = dict(commands=pipeline(home/'pipeline', HOST=='linux-x64'),
                      historical=read_trace(home/'trace', HOST=='linux-x64'),
                      functions=nodes(read(home/'nodes/coverage.json')),
                      differential=wire(read(home/'wire/wire.json'), products[cc], issuers[cc]),
                      decisions=decision_evidence(home/'acceptance/report.json'))
        record(home/'cert.json', result)
    elif which == 'applications':
        test('boundaries', tools, sample, home/'boundaries')
        test('holdout', t/'post-freeze.json', sample, tools, home/'holdout')
        test('field', home, home/'field')
    elif which == 'additional':
        test('additional', home, seconds=3600)
    elif which == 'diagnostics':
        test('diagnostics', scripts=paired)
    elif which == 'suite':
        test('regression', 'round', 'paired', seconds=6000, scripts=paired)
        from audit_run import audit
        result = audit(paired, paired/'round', lineage=read(t/'lineage.json'))
        print(result, flush=True)
        assert result['allIncludingCLI']
    elif which == 'workers':
        test('workers', lab/'project/native', home/'rc2', home/'workers', '70000', '2064', seconds=2100, scripts=paired)
        test('audit_workers', paired, home/'workers', '--require-all')
        from retention import HISTORY
        compiler = FULL[HOST]
        evidence = home/'direct-workers'
        flags = ['--verification', home/'rc3/verification.json', '--verification-sha256', HISTORY,
                 '--compiler-sha256', products[compiler]]
        run(n, *PY, 'tests/parallel_large.py', '--compiler', n/'build'/compiler, '--full',
            '--out', evidence, '--reference', home/'rc2'/compiler, *flags, '--reserve-mib', '2064', timeout=2100)
        receipt = json.loads(run(n, *PY, 'tests/parallel_receipt.py', '--run', evidence, *flags,
                                 '--require-all', capture=True))
        assert receipt['workerStarts'] == 36 and receipt['imagesCompared'] == 8 and receipt['nativeOutputs'] == 16
        record(evidence/'receipt.json', receipt)
    elif which == 'delivery':
        test('delivery', home)
    elif which in ('direct', 'smoke'):
        test('direct', home, 'all' if which=='direct' else 'smoke', seconds=11900)
    else:
        raise ValueError(which)
    print('Passed', which, HOST, flush=True)


if __name__ == '__main__':
    root = Path(sys.argv[1]).resolve(strict=True)
    for phase_name in sys.argv[2:]:
        phase(root, phase_name)
