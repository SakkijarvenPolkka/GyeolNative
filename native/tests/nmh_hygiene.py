"""Exercise fresh names, ordered calls and regenerated holdouts with the real verifier."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from project_named import HOST, A, B, CC, EXT, digest, fixture, function, issue, source
from certification import FAMILIES, VERIFIER


def examples():
    # Names bind in source even if they look like implementation temporaries.
    policy = fixture([function('main', 'add(x0,x1)', B, limits=(7, 3, 0))])
    body = 'let pcvresult=x; let pcv0_hold=pcvresult; let pcv1_local=y; return pcv0_hold+pcv1_local;'
    yield 'names', policy, source(policy, ['add(x0,x1)'], [body]), 1, lambda x, y: x+y
    # The number of semantic nodes exceeds the number of nibbles in one digest.
    chain = ['let pcv0_tmp=x;']
    chain += [f'let pcv{i}_tmp=pcv{i-1}_tmp+0;' for i in range(1, 35)]
    chain += ['return pcv34_tmp+y;']
    yield 'chain', policy, source(policy, ['add(x0,x1)'], [' '.join(chain)]), 1, lambda x, y: x+y
    policy = fixture([function('pcv0_scale', 'mul(x0,10)', A),
                      function('pcv1_step', 'mul(x0,7)', A),
                      function('main', 'add(add(call(pcv0_scale),call(pcv1_step)),const(pcv2_fee))',
                               A, ['pcv0_scale', 'pcv1_step'], limits=(128, 32, 6))], pcv2_fee=500)
    code = source(policy, ['mul(x0,10)', 'mul(x0,7)', 'add(mul(x0,17),500)'],
                  ['return x*10;', 'return x*7;', 'return pcv0_scale(x)+pcv1_step(x)+pcv2_fee;'])
    yield 'order', policy, code, 3, lambda x: 17*x+500
    policy = fixture([function('main', 'x0', A, limits=(12, 4, 0))])
    yield 'input', policy, source(policy, ['x0'], ['return x;']), 0, lambda x: x


def run(cwd, *args, expect=0):
    p = subprocess.run(args, cwd=cwd, capture_output=True, timeout=120)
    assert p.returncode == expect and not p.stderr, (args, p.returncode, p.stdout[:800], p.stderr[:300])
    return p.stdout


def suite(folder, compiler, name, policy, program, captures, oracle):
    d = folder / name
    d.mkdir()
    path = d / 'gyeol.policy.json'
    path.write_bytes((json.dumps(policy, indent=2)+'\n').encode())
    src = d / 'in.gy'
    src.write_bytes(program)
    tools = folder / ('tools-'+name)
    info = issue(compiler, HOST, tools, path, digest(path))
    cc, verifier = tools / CC, tools / VERIFIER
    decisions = []
    for i in range(3):
        stage = d / ('gyeol-stage-'+str(100+i))
        stage.mkdir()
        (stage / 'policy.json').write_bytes(path.read_bytes())
        (stage / 'original.gy').write_bytes(program)
        seed = info['challenge'] if i < 2 else hashlib.sha256(info['challenge'].encode()).hexdigest()
        args = [stage.name, HOST, digest(path), digest(cc), digest(verifier), seed, digest(src)]
        assert run(d, verifier, '--project-plan', *args).strip() == b'gyeol.project-plan/1'
        rows = [(stage / f'u{j}.gy').read_bytes() for j in range(len(FAMILIES))]
        assert rows[0] == program and len(set(rows)) == len(FAMILIES)
        if name == 'order':
            for row in rows:
                entry = row.split(b'fn main(')[1]
                assert entry.count(b'pcv0_scale(') == entry.count(b'pcv1_step(') == 1
                assert entry.index(b'pcv0_scale(') < entry.index(b'pcv1_step(')
        if name == 'names':
            assert b'let pcvresult=x;' in rows[2] and rows[2].count(b'let pcvresult=') == 1
            assert not re.findall(rb'\bpcv[01]_[0-9a-f]{10}', rows[1])
        if name == 'chain':
            assert b'pcv35_' in rows[1]
        extracted = re.findall(rb'let pcv[0-9]+_[0-9a-f]{10}e[0-9]+=', rows[4])
        assert len(extracted) == captures, (name, extracted, rows[4][:600])
        assert b'let ' in rows[4]
        decisions.append([hashlib.sha256(row).hexdigest() for row in rows])
    assert decisions[0] == decisions[1] and decisions[2][0] == decisions[0][0]
    assert all(x != y for x, y in zip(decisions[0][1:], decisions[2][1:], strict=True))
    image = d / ('program'+EXT)
    result = json.loads(run(d, cc, 'build', src.name, '-o', image.name))
    assert result['certified'] is True and result['ok']
    report = json.loads((d / (image.name+'.gyeol.json')).read_bytes())
    assert [c['loweredSha256'] for c in report['cases']] == decisions[0]
    assert [c['purpose'] for c in report['cases']] == ['shipment'] + ['equivalence'] * (len(FAMILIES)-1)
    assert [c['family'] for c in report['cases']] == FAMILIES
    assert json.loads(run(d, cc, 'verify', src.name, '-o', image.name))['certified'] is True
    count = 0
    for inputs in itertools.product(*(range(lo, hi+1) for lo, hi in policy['functions'][-1]['ranges'])):
        assert run(d, image, *map(str, inputs)).splitlines() == [str(oracle(*inputs)).encode()]
        count += 1
    return dict(name=name, source=digest(src), captures=captures, cases=decisions, runs=count)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    cli = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        results = [suite(Path(folder), cli.compiler.resolve(strict=True), *row) for row in examples()]
    print(json.dumps(dict(ok=True, host=HOST, results=results), indent=2))
