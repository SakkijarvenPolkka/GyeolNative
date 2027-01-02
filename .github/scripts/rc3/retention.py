"""Compare native test sources, the ordered released plan and raw replies without command rewriting."""
from collections import Counter
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
import ast
import json
import re
import subprocess as run


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ORIGIN = 'e44e374a164f6cbd492ba4b99e7acbc65aca7946'
BASE = '14a8ae40bfd4718e0eb1ccaa4e15cc4b77d168f5197ab120d472f61b0595b889'
HISTORY = '9f4e1bcf372c9ab3d5a1bcace70e4b0cd1135687369f4fee3e6002cdf064f8b8'
SYSTEMS = ('windows-x64', 'linux-x64')


def sha(b):
    return sha256(b).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def history():
    raw = (HERE / 'baseline.json').read_bytes()
    assert sha(raw) == BASE
    prior = json.loads(raw)
    assert len(prior['publicTests']) == 336
    assert prior['rc2'] == '24d7e767ec4e5da26f81ae3dbea241dc99c356ff'
    return prior


def bytes_at(commit, *folders):
    assert re.fullmatch('[0-9a-f]{40}', commit)
    raw = run.check_output(['git', 'archive', '--format=zip', commit, *folders], cwd=ROOT)
    with ZipFile(BytesIO(raw)) as z:
        assert z.comment == commit.encode()
        entries = [p for p in z.infolist() if not p.is_dir()]
        assert len(entries) == len({p.filename.casefold() for p in entries})
        assert all(not ((p.external_attr >> 16) & 0o170000) == 0o120000 for p in entries)
        return {p.filename: z.read(p) for p in entries}


def assertions(data, name):
    counts = Counter()
    for node in ast.walk(ast.parse(data, filename=name)):
        if isinstance(node, (ast.Assert, ast.Raise)):
            counts[type(node).__name__] += 1
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id in ('check', 'require', 'invoke', 'expect'):
                counts[node.func.id] += 1
    return counts


def hint_bank(program):
    values = re.findall(rb'^\|(\d{3}) (.+)$', program, re.M)
    bank = {k.decode(): sha(v) for k, v in values}
    assert values and len(values) == len(bank)
    return bank


def inventory(rev):
    if not __debug__:
        raise RuntimeError('assertions required')
    run.run(['git', 'merge-base', '--is-ancestor', ORIGIN, rev], check=True, cwd=ROOT)
    old = bytes_at(ORIGIN, 'native/tests', 'native/host/program.gya')
    new = bytes_at(rev, 'native/tests', 'native/host/program.gya')
    before = hint_bank(old.pop('native/host/program.gya'))
    current = hint_bank(new.pop('native/host/program.gya'))
    assert before.items() <= current.items()
    diff = sorted(set(current) - set(before))
    assert len(diff) == 7
    loop = new['native/tests/state_layout.py'].decode().split('for row in rows:\n', 1)[1].split('\ncheck(', 1)[0]
    assert loop.count('    check(') == 2
    assert len(old) == 337 and old.keys() <= new.keys()
    prior = {p: sha(data) for p, data in old.items()}
    after = {p: sha(data) for p, data in new.items()}
    public_tests = history()['publicTests'].copy()
    profile = '.github/scripts/rc2_cli.py'
    expected = public_tests.pop(profile)
    assert sha(bytes_at(ORIGIN, profile)[profile]) == expected == sha(bytes_at(rev, profile)[profile])
    assert len(public_tests) == 335 and public_tests.items() <= prior.items()
    changed = sorted(p for p in prior if prior[p] != after[p])
    for p in changed:
        if p.endswith('.py'):
            assert not assertions(old[p], p) - assertions(new[p], p), p
    # Bind both sides of every reviewed edit. Added tests are committed and
    # shipped in the same manifest but cannot displace a published test.
    edits = read(HERE / 'test_migration.json')
    assert edits['base'] == ORIGIN and edits['initial'] == prior
    assert edits['replacement'] == {p: after[p] for p in changed}
    return dict(base=ORIGIN, initial=prior, current=after, changed=changed,
                oldDiagnostics=before, currentDiagnostics=current, added=diff,
                checksPerMessage=2)


def compare(host, data, plan, calls, audit):
    old = history()['hosts'][host]
    released = old['rc2']
    assert len(old['rc1']['suites']) == 146
    assert len(released['suites']) == 174
    assert set(released['suites']) == set(old['rc1']['suites']) | set(old['added'])
    assert sum(released['suites'].values()) == released['checks'] == (47678 if host == SYSTEMS[0] else 47631)
    order = read(HERE / 'order.json')[host]
    assert len(set(order)) == len(order)
    assert set(order) == set(old['plan']) == set(released['suites']) | set(released['separate'])
    assert list(plan['plan']) == order
    assert plan == dict(mode='dev', host='win32' if host == SYSTEMS[0] else 'linux', partial=False,
                        optionalSkipped=released['optionalSkipped'], plan=old['plan'])
    assert [row['suite'] for row in calls[:-1]] == order
    summary = calls[-1]
    assert data['dev'] == summary
    assert summary['host'] == plan['host'] and summary['mode'] == 'dev'
    assert summary['ok'] and not summary['partial'] and not summary['failed']
    assert summary['optionalSkipped'] == released['optionalSkipped']
    assert summary['separate'] == released['separate']
    observed = {}
    separate = []
    for row in calls[:-1]:
        assert row['suite'] in old['plan'] and set(row) == {'category', 'report', 'suite'}
        detail = row['report']
        assert isinstance(detail, dict) and detail.get('ok', True) is True
        if row['category'] != 'current' or row['suite'] == 'isolated':
            separate.append(row['suite'])
        else:
            checks = detail.get('passed', detail.get('historyChecks'))
            assert type(checks) is int and checks >= 1
            observed[row['suite']] = checks
    assert separate == released['separate'] and observed == summary['suites']
    desired = released['suites'].copy()
    assert audit['oldDiagnostics'].items() <= audit['currentDiagnostics'].items()
    assert audit['added'] == sorted(set(audit['currentDiagnostics']) - set(audit['oldDiagnostics']))
    extra = len(audit['added']) * audit['checksPerMessage']
    assert extra == 14 and audit['checksPerMessage'] == 2
    desired['state_layout'] += extra
    assert observed == desired, {k: (desired.get(k), observed.get(k)) for k in set(desired) | set(observed)
                                 if desired.get(k) != observed.get(k)}
    assert sum(observed.values()) == summary['checks'] == released['checks'] + extra
    return dict(host=host, suites=len(observed), checks=summary['checks'], separate=separate,
                baselineChecks=released['checks'], added=extra, ordered=len(order), passed=True)
