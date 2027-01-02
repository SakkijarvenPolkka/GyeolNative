"""Build an external inventory application with a post-freeze random domain.

The reviewer defines signed net availability: bundles delivered in new cases
plus loose bundles, minus individual reservations. Negative availability
means back orders. A packaging contract change alters units per case.
This CI fixture does not accept or auto-approve third-party policies.
"""
from pathlib import Path
from itertools import product
import hashlib
import json
import os
import subprocess
import sys
import time

if not __debug__:
    raise RuntimeError('Assertions are required')

APPROVED = {
    "nursery_pots": [
        "28eda5636074e2bdecee756b2dda63e5c9a0c226b2d183c0afc8c28d0c81b58e",
        "f6af3da1eac7e3444b6f879de25657be58032375f6164b60457a8f7a76a3584f"
    ],
    "print_labels": [
        "ca437c22acdcb09805c655d6c05a78eb7207c97593601042f0f1794a52dfdc10",
        "067fa615d190113d521451c28f3278e3c761cdb41ef9d80718ee228d49d17d50"
    ],
    "clinic_swabs": [
        "d4a40270b454b687ceaa03e7e3c7d90c6cb3b1e57783361223e1f4d33d5368a1",
        "0c7b84e5fb2749d9a2c522a4df70e34fbccfed2ec2506b254d8edfc389bdb508"
    ],
    "library_cards": [
        "4424a48d2deba21c2b2a6315e33baee1dd043541e64bac299a288a21a063c208",
        "436ef26b21c5fe550abb4ffbdf91b5564bc7a0b14934a146878fe24ce763eab7"
    ]
}

# These are explicit reviewer fixtures, separate from source generation.
# (project, base units per bundle, standard and revised bundles per case)
DOMAINS = [('nursery_pots', 6, 7, 9), ('print_labels', 12, 5, 7),
           ('clinic_swabs', 10, 11, 13), ('library_cards', 25, 4, 6)]


def policy(domain, revision):
    project, bundle, old, new = domain
    case = (old if revision == 1 else new) * bundle
    req = dict(schema='gyeol.project', version=1, revision=revision, project=project,
        profile='closed-i64-v1', targets=['windows-x64', 'linux-x64'],
        nmh=dict(mode='data', suite='grammar-v1', holdoutFamilies=2),
        constants=[dict(name='CONTENTS', kind='table', values=[bundle, case])],
        functions=[dict(name='main', ranges=[[0, 5], [0, 3], [0, 4]],
            result=f'sub(add(mul(x0,{case}),mul(x1,{bundle})),x2)', calls=[],
            proof='exhaustive', nmh='data',
            budget=dict(maxBytes=112, maxInstructions=28, maxLiterals=6, maxBranches=0,
                        maxRodataBytes=0, branchless=True))])
    return (json.dumps(req, indent=2) + '\n').encode()


def oracle(domain, revision):
    # Count physical pieces by unpacking each shipment. The checker
    # neither parses the application nor evaluates its specification.
    _, pieces, old, new = domain
    result = []
    for boxes, loose, reservations in product(range(6), range(4), range(5)):
        unpack = [pieces for _ in range(loose)]
        for _ in range(boxes):
            unpack.extend([pieces] * (old if revision == 1 else new))
        result.append([boxes, loose, reservations, sum(unpack, -reservations)])
    return result


def source(domain, revision, style):
    _, bundle, old, new = domain
    full = (old if revision == 1 else new) * bundle
    # Build two implementations without inspecting the policy bytes.
    bodies = [
        'let available=cases*CONTENTS[1]+loose*CONTENTS[0]; return available-reserved;',
        'let open=CONTENTS[0]*loose-reserved; return open+CONTENTS[1]*cases;'
    ]
    return f'''const CONTENTS = [{bundle},{full}];
@spec {{ range0:0 5 range1:0 3 range2:0 4 proof:exhaustive nmh:data result:sub(add(mul(x0,{full}),mul(x1,{bundle})),x2) }}
@machine_contract {{ target:x86_64 max_bytes:112 max_instructions:28 max_branches:0 max_literals:6 max_rodata_bytes:0 branchless:true }}
fn main(cases:i64,loose:i64,reserved:i64)->i64 {{
    {bodies[style]}
}}
'''.encode()


def sha(b):
    return hashlib.sha256(b).hexdigest()


def invoke(args, cwd, good=True):
    p = subprocess.run(args, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, timeout=150)
    assert (p.returncode == 0) == good and not p.stderr, (args[1:4], p.returncode, p.stdout[:400], p.stderr[:370])
    return p.stdout


def exercise(home, out, choice=None):
    out.mkdir()
    frozen = json.loads((home / 'test/post-freeze.json').read_bytes())
    entropy = bytes.fromhex(frozen['salt']) + bytes.fromhex(frozen['commit'])
    pick = int(sha(entropy + b'inventory'), 16) % len(DOMAINS)
    domain = DOMAINS[pick if choice is None else choice]
    win = os.name == 'nt'
    exe = 'gyeol.exe' if win else 'gyeol-linux-x64'
    ext = '.exe' if win else ''
    n = home / 'project/native'
    compiler = n / 'build' / exe
    pins = json.loads((home / 'test/tools.json').read_bytes())
    assert sha(compiler.read_bytes()) == pins[exe]
    report = dict(domain=domain[0], compiler=pins[exe], commit=frozen['commit'], versions=[])
    work = out / 'warehouse'
    work.mkdir()
    src = work / 'stock.gy'
    rules = work / 'gyeol.policy.json'
    cache = work / 'stock.gic'
    for revision in (1, 2):
        pin = APPROVED[domain[0]][revision-1]
        requested = policy(domain, revision)
        expected = oracle(domain, revision)
        assert sha(requested) == pin
        rules.write_bytes(requested)
        tools = out / ('review' + str(revision))
        invoke([sys.executable, '-IBS', 'bootstrap/certify.py', '--compiler', compiler, '--out', tools,
                '--policy', rules, '--approve-sha256', pin], n)
        cc = tools / exe
        assert sha(cc.read_bytes()) == pins[exe]
        row = dict(revision=revision, approved=pin, builds=[], checks=[])
        report['versions'].append(row)
        def refused(code, why, target):
            src.write_bytes(code)
            state = {p.name:sha(p.read_bytes()) for p in work.iterdir() if p.is_file()}
            raw = invoke([cc, 'build', src.name, '-o', target + ext, '--incremental', cache.name], work, False)
            x = json.loads(raw)
            assert not x['certified'] and not x['ok'] and x.get('cause', x)['reason'] == why, x
            assert state == {p.name:sha(p.read_bytes()) for p in work.iterdir() if p.is_file()}
            assert not (work / (target + ext)).exists() and not (work / (target + ext + '.gyeol.json')).exists()
            row['checks'].append(x)
        if revision == 2:
            assert cache.is_file()
            refused(source(domain, 1, 0), 'constant_mismatch', 'old')
            # A pre-existing snapshot belongs to its original owner. Probe
            # the changed policy against it and demand a fresh computation,
            # then retain that file and use a new name to test a real hit.
            prior = sha(cache.read_bytes())
            src.write_bytes(source(domain, revision, 0))
            artifact = work / ('prior' + ext)
            stale = json.loads(invoke([cc, 'build', src.name, '-o', artifact.name, '--incremental', cache.name], work))
            assert stale['certified'] and stale['policySha256'] == pin
            assert stale['developmentEngine']['incremental']['cache'] == 'written'
            assert not stale['cacheSnapshotPresent'] and sha(cache.read_bytes()) == prior
            assert sha(artifact.read_bytes()) == stale['imageSha256']
            row['previousSnapshot'] = stale
            cache = work / 'revised.gic'
        for label, style, mode in [('fresh', 0, 'written'), ('cached', 0, 'hit'), ('reordered', 1, None)]:
            src.write_bytes(source(domain, revision, style))
            image = work / (label + str(revision) + ext)
            tic = time.perf_counter_ns()
            decision = json.loads(invoke([cc, 'build', src.name, '-o', image.name,
                *(['--incremental', cache.name] if mode else [])], work))
            ns = time.perf_counter_ns() - tic
            assert decision['certified'] and decision['policySha256'] == pin
            if mode:
                assert decision['developmentEngine']['incremental']['cache'] == mode
            check = json.loads(invoke([cc, 'verify', src.name, '-o', image.name], work))
            assert check['certified'] and check['policySha256'] == pin
            assert sha(image.read_bytes()) == decision['imageSha256'] == check['imageSha256']
            values = []
            for a, b, c, value in expected:
                raw = invoke([image, str(a), str(b), str(c)], work)
                assert int(raw) == value, (a, b, c, value, raw)
                values.append([a, b, c, int(raw)])
            row['builds'].append(dict(label=label, ns=ns, decision=decision, verify=check, values=values,
                                      source=src.read_text('ascii')))
        assert row['builds'][0]['decision']['imageSha256'] == row['builds'][1]['decision']['imageSha256']
        if revision == 2:
            assert row['previousSnapshot']['imageSha256'] == row['builds'][0]['decision']['imageSha256']
        faulty = source(domain, revision, 0).replace(b'available-reserved', b'available+reserved')
        refused(faulty, 'spec_mismatch', 'wrong')
        print('Inventory:', domain[0], revision, len(expected) * len(row['builds']), flush=True)
    assert len(report['versions']) == 2
    report.update(ok=True, unmodifiedChoice=choice is None)
    (out / 'result.json').write_bytes((json.dumps(report, sort_keys=True, indent=2) + '\n').encode())


if __name__ == '__main__':
    exercise(*(Path(a).resolve() for a in sys.argv[1:]))
