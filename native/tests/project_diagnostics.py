"""Check the installed project diagnostic contract without issuing new approvals.

Run from native with python3 -IBS tests/project_diagnostics.py --tools BILL_TOOLS.
Malformed policies go directly to the independent planner in a private stage.
Only the reviewed metered-bill installation runs ordinary compiler commands.
"""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from certification import FAMILIES, HOST, Qualification, invoke, project_refusal


def check(tools, work):
    q = Qualification(tools, work)

    def read(program, *args, status=0):
        p, _ = invoke(work, program, *args)
        assert p.returncode == status and not p.stderr and len(p.stdout.splitlines()) == 1, p
        return json.loads(p.stdout)

    caps = read(q.cc, 'capabilities', '--json')['cli']['certification']
    project = read(q.verifier, 'capabilities', '--json')['project']
    for key in ('profile', 'scope', 'functions', 'inputs', 'maxTuples',
                'maxPolicyBytes', 'maxSourceBytes', 'holdoutFamilies'):
        assert project[key] == caps[key], (key, project, caps)
    assert project['trustedBrokerRequired'] is True and project['families'] == len(FAMILIES)
    assert project['scope'] == 'closed-scalar-v1'

    good = q.call('positive', 'check', q.file.name, '--json')
    assert good['scope'] == project['scope'] and not list(q.app.glob('*.gyeol.json'))
    original = q.file.read_bytes()
    base = json.loads(q.approved)
    scalar = next(c for c in base['constants'] if c['kind'] == 'scalar')
    token = str(scalar['values'][0]).encode() + b';'
    upper = str(1 << 63)
    for literal in (upper.encode(), b'- ' + str((1 << 63) + 1).encode()):
        source = original.replace(token, literal + b';', 1)
        offset = source.index(literal)
        q.file.write_bytes(source)
        rejected = q.call(literal.decode(), 'build', q.file.name, '-o', 'refused', reject='invalid_formula')
        cause = rejected['cause']
        assert cause['span'] == dict(start=offset, end=offset+len(literal)) and 'formulaOffset' not in cause
    q.file.write_bytes(original)

    # Corrupt source cannot hide a malformed policy. The planner must
    # reject each one before lexing or emitting any transformed source.
    cases = []

    def invalid(data, reason, status=2, **details):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        stage, args = q.prepare(work, HOST, raw, b'\x00', len(cases)+1)
        reply = read(q.verifier, '--project-plan', *args, status=status)
        project_refusal(reply, 'plan')
        assert reply['reason'] == reason and all(reply[k] == v for k, v in details.items()), reply
        assert {p.name for p in stage.iterdir()} == {'original.gy', 'policy.json'}
        cases.append(reason)

    invalid(b'{', 'invalid_json', 1, byteOffset=1)
    invalid(br'{"a":1,"\u0061":2}', 'invalid_json', 1, byteOffset=7)
    invalid({}, 'invalid_artifact', 1)
    leaf, root = base['functions']
    for target in base['constants']:
        bad = deepcopy(base)
        bad['functions'][-1]['calls'] = [target['name']]
        invalid(bad, 'unsupported_call')
    for calls, reason in (([], 'coverage_mismatch'), ([leaf['name']]*2, 'unsupported_call'),
                          ([root['name']], 'unsupported_call'), (['invalid"key'], 'unsupported_call')):
        bad = deepcopy(base)
        bad['functions'][-1]['calls'] = calls
        invalid(bad, reason)
    shared = deepcopy(base)
    shared['functions'].insert(1, dict(deepcopy(root), name='intermediate'))
    shared['functions'][-1]['calls'].append('intermediate')
    invalid(shared, 'coverage_mismatch')
    bad = deepcopy(base)
    bad['functions'][0]['ranges'][0] = [0, caps['maxTuples']]
    invalid(bad, 'spec_budget', axis=0, actual=caps['maxTuples']+1, limit=caps['maxTuples'])
    bad = deepcopy(base)
    bad['functions'][0]['budget']['maxLiterals'] = -1
    invalid(bad, 'budget_unacceptable', field='maxLiterals', minimum=0, actual=-1)
    bad = deepcopy(base)
    bad['functions'][0]['result'] = f'add(x0,{upper})'
    invalid(bad, 'invalid_formula', 1, formulaOffset=len('add(x0,')+len(upper)-1)
    for phase in ('plan', 'audit'):
        error = read(q.verifier, '--project-' + phase, status=2)
        project_refusal(error, phase)
        assert error['reason'] == 'usage'
    (work / 'bad.json').write_bytes(b'{')
    standalone = read(q.verifier, 'bad.json', status=1)
    assert standalone['scope'] == 'scalar-arithmetic' and standalone['reason'] == 'invalid_json'
    assert 'certified' not in standalone and 'phase' not in standalone
    return dict(ok=True, host=HOST, policyRefusals=len(cases), cliChecks=len(q.names))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Assertions are required.')
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--tools', type=Path, required=True)
    args = cli.parse_args()
    with TemporaryDirectory(prefix='project-diagnostics-') as folder:
        print(json.dumps(check(args.tools.resolve(strict=True), Path(folder)), sort_keys=True))
