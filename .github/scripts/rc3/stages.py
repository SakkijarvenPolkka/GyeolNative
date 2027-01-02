"""Execute a single qualification phase. Every subprocess must complete successfully."""
from pathlib import Path
import json
import os
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from assemble import HOST, FULL, PY, digest, read, run, record
from audit_cli import read_trace, wire, nodes, decision_evidence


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
    sample = n/'examples/certified-bill'
    tools = home/HOST
    def test(script, *args, seconds=1200):
        path = t/(script+'.py')
        assert digest(path) == digest(HERE/path.name)
        run(n, *PY, path, *args, timeout=seconds)
    if which == 'integrity':
        test('integrity', n, home/'integrity', '--archives', home/'rc2', '--build')
    elif which == 'cert':
        run(n, *PY, 'tests/certification.py', '--tools', tools, '--out', home/'acceptance')
        test('trace_cli', tools, sample, home/'trace')
        test('omissions', tools, sample, home/'nodes')
        test('wire', n, home/'rc2', home/'wire')
        cc = FULL[HOST]
        result = dict(commands=read_trace(home/'trace', HOST=='linux-x64'),
                      functions=nodes(read(home/'nodes/coverage.json')),
                      differential=wire(read(home/'wire/wire.json'), products[cc], issuers[cc]),
                      decisions=decision_evidence(home/'acceptance/report.json'))
        record(home/'cert.json', result)
    elif which == 'applications':
        test('boundaries', tools, sample, home/'boundaries')
        test('holdout', t/'post-freeze.json', sample, tools, home/'holdout')
        test('field', home, home/'field')
    elif which == 'diagnostics':
        test('diagnostics')
    elif which == 'suite':
        test('regression', 'round', 'paired', seconds=6000)
        test('audit_run', t, t/'round', '--require-all')
    elif which == 'workers':
        test('workers', n, home/'rc2', home/'workers', '70000', '2064', seconds=2100)
        test('audit_workers', t, home/'workers', '--require-all')
    elif which == 'delivery':
        test('delivery', home)
    else:
        raise ValueError(which)
    print('Passed', which, HOST, flush=True)


if __name__ == '__main__':
    root = Path(sys.argv[1]).resolve(strict=True)
    for phase_name in sys.argv[2:]:
        phase(root, phase_name)
