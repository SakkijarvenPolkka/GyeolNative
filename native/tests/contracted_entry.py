"""Keep certified entry points on the ordinary Gyeol source path.

Run with --tools pointing to a trusted bill or parcel installation. No
installation is created and no input policy is enrolled by this test.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from certification import (BILL, BROKER, COMPILER, FAMILIES, HOST, ROOT, SUFFIX,
                           VERIFIER, digest, invoke)


def run(work, *cmd, status=0):
    p, _ = invoke(work, *cmd)
    assert p.returncode == status, (cmd, status, p.returncode, p.stdout[:500], p.stderr[:200])
    if status == 0:
        assert not p.stderr, (cmd, p.stderr[:200])
    return p.stdout + p.stderr


def part(source, span):
    assert 0 <= span['start'] < span['end'] <= len(source), span
    return source[span['start']:span['end']]


def project(work, tools, info, source):
    cc = tools / COMPILER
    policy = work / 'gyeol.policy.json'
    subject = work / 'subject.gy'
    subject.write_bytes(source)
    stage = work / 'gyeol-stage-1'
    stage.mkdir()
    (stage / 'policy.json').write_bytes(policy.read_bytes())
    (stage / 'original.gy').write_bytes(source)
    args = [stage.name, HOST, digest(policy), digest(cc), digest(tools / VERIFIER),
            info['challenge'], digest(subject)]
    assert run(work, tools / VERIFIER, '--project-plan', *args).strip() == b'gyeol.project-plan/1'
    variants = [(stage / f'u{i}.gy').read_bytes() for i in range(len(FAMILIES))]
    assert variants[0] == source and len(set(variants)) == len(FAMILIES)
    table = re.compile(rb'(\w+)\[\s*(\d+)\s*\]')
    for trial in variants:
        assert trial.count(b'fn main(') == 1 and b'certified_entry' not in trial
        assert trial.startswith(source[:source.index(b'@spec')])
        assert sorted(table.findall(trial)) == sorted(table.findall(source))
    for prefix, expected in [((), True), (('dev',), False)]:
        check = json.loads(run(work, cc, *prefix, 'check', subject.name, '--json'))
        assert check['ok'] and check['certified'] is expected, check
    image = work / ('guarded' + SUFFIX)
    report = work / 'proof.json'
    obj = work / 'leaf.obj'
    for verb, dest in [('build', image), ('proof', report), ('object', obj), ('header', work / 'leaf.h')]:
        plain = work / ('dev-' + dest.name)
        for prefix, path, expected in [((), dest, True), (('dev',), plain, False)]:
            value = json.loads(run(work, cc, *prefix, verb, subject.name, '-o', path.name, '--target', HOST))
            assert value['ok'] and value['certified'] is expected, value
            assert (work / (path.name + '.gyeol.json')).exists() is expected
        assert dest.read_bytes() == plain.read_bytes(), verb
        if verb != 'build':
            # Historical standalone exports default to ELF on both hosts.
            # Test that rule independently from the explicit host comparison.
            legacy = work / ('implicit-' + dest.name)
            explicit = work / ('linux-' + dest.name)
            for path, target in ((legacy, ()), (explicit, ('--target', 'linux-x64'))):
                decision = json.loads(run(work, cc, 'dev', verb, subject.name, '-o', path.name, *target))
                assert decision['ok'] and decision['certified'] is False
            assert legacy.read_bytes() == explicit.read_bytes(), verb
    replay = json.loads(run(work, cc, 'verify', subject.name, '-o', image.name))
    assert replay['certified'] and replay['imageSha256'] == digest(image)
    receipt = json.loads((work / (image.name + '.gyeol.json')).read_bytes())
    assert [r['family'] for r in receipt['cases']] == FAMILIES
    assert [r['loweredSha256'] for r in receipt['cases']] == [sha256(v).hexdigest() for v in variants]
    assert receipt['sourceSha256'] == receipt['cases'][0]['loweredSha256'] == digest(subject)
    symbols = json.loads(run(work, cc, 'inspect', subject.name, '--symbols'))['functions']
    entry, root = symbols[0], symbols[-1]
    assert entry['name'] == 'main' and root['name'] == 'certified_entry'
    assert len(entry['calls']) == 1 and entry['calls'][0]['target'] == root['index']
    assert part(source, entry['calls'][0]['span']) == b'main'
    assert entry['span'] == root['span'] and entry['body'] == root['body']
    for symbol in (entry, root):
        selector = [subject.name, '--function', symbol['name']]
        assert run(work, cc, 'extract', *selector) == part(source, symbol['span'])
        query = json.loads(run(work, cc, 'query', *selector))
        assert query['symbol'] == symbol
        if symbol is root:
            assert [c['name'] for c in query['callers']] == ['main']
    exports = json.loads(report.read_bytes())['exports']
    assert [row['symbol'] for row in exports] == [s['name'] for s in symbols[1:]]
    for row, symbol in zip(exports, symbols[1:]):
        code = bytes.fromhex(row['hex'])
        assert code == part(image.read_bytes(), symbol['machine']['leaf'])
        assert code == obj.read_bytes()[row['offset']:row['offset'] + len(code)]
    ranges = json.loads(policy.read_bytes())['functions'][-1]['ranges']
    good = [low for low, _ in ranges]
    start = source.index(b'fn main(') + len(b'fn main(')
    for i, (low, high) in enumerate(ranges):
        name = entry['parameters'][i]['name'].encode()
        pos = source.index(name + b':i64', start)
        line = source[:pos].count(b'\n') + 1
        column = pos - source.rfind(b'\n', 0, pos)
        for invalid in (low - 1, high + 1):
            args = good.copy()
            args[i] = invalid
            result = run(work, image, *args, status=2)
            assert result.startswith(f'R008 {line}:{column} '.encode()), (args, result)
    return dict(sourceSha256=digest(subject), imageSha256=digest(image),
                leafBytes=sum(len(bytes.fromhex(e['hex'])) for e in exports),
                variants=len(variants), guards=2 * len(ranges))


def development(work, cc):
    # Independent data and formula. Neither the example declarations nor
    # their names, coordinates or policy are involved in these checks.
    example = b"""const GRID = [2,13,-5];
const SLOT = 1;
const FIXED = 31;
@spec {range0:-4 4 proof:exhaustive nmh:data result:add(mul(x0,13),31)}
@machine_contract {target:x86_64 max_bytes:88 max_instructions:17 max_branches:0 max_literals:4 max_rodata_bytes:0 branchless:true}
fn main(p:i64)->i64 {return p * GRID[1] + FIXED;}
"""
    source = work / 'generic.gy'
    before, marker, after = example.partition(b'GRID[1]')
    assert marker
    def slot(expr):
        return before + b'GRID[' + expr + b']' + after

    for i, idx in enumerate((b'1', b'SLOT', b'2-1', b'(SLOT)', b'GRID[0] - 1')):
        source.write_bytes(slot(idx))
        name = 'generic' + str(i) + SUFFIX
        run(work, cc, 'dev', 'build', source.name, '-o', name)
        for value in range(-4, 5):
            assert int(run(work, work / name, value)) == 13 * value + 31
    for invalid in (b'p', b'-1', b'3', b'1 + 7', b'p & 0'):
        source.write_bytes(slot(invalid))
        result = json.loads(run(work, cc, 'dev', 'check', source.name, '--json', status=1))
        assert result['code'] == 'S350' and part(source.read_bytes(), result['span']) == invalid, result
    tests = [
        (slot(b'2'), 'S324', 'spec_mismatch'),
        (example.replace(b'max_bytes:88', b'max_bytes:1'), 'S324', 'max_bytes'),
        (example.replace(b'{return', b'{let GRID=0; return'), 'S350', None),
        (example + b'fn certified_entry()->i64 {return 0;}', 'S351', None),
        (example.replace(b'GRID[1]', b'GRID[p]'), 'S350', None),
        (example[example.index(b'@machine_contract'):].replace(b'p * GRID[1] + FIXED', b'p'), 'S324', None),
    ]
    for raw, code, reason in tests:
        source.write_bytes(raw)
        for verb, ext in [('check', ''), ('build', SUFFIX), ('object', '.obj'), ('header', '.h'), ('proof', '.json')]:
            path = work / ('refused' + ext)
            tail = ['--json'] if verb == 'check' else ['-o', path.name]
            data = json.loads(run(work, cc, 'dev', verb, source.name, *tail, status=1))
            assert data['code'] == code and not path.exists(), data
            if reason:
                failure = data['contractFailure']
                assert failure['reason'] == reason
                if reason == 'spec_mismatch':
                    value, = failure['inputs']
                    assert failure['expected'] == 13 * value + 31 != failure['actual'] == -5 * value + 31
    # Outside a contracted startup the name is still a regular user name.
    source.write_bytes(b'fn certified_entry(x:i64)->i64{return x;} fn main(x:i64)->i64{return certified_entry(x);}')
    name = 'regular' + SUFFIX
    run(work, cc, 'dev', 'build', source.name, '-o', name)
    assert int(run(work, work / name, 9)) == 9


def main():
    if not __debug__:
        raise RuntimeError('Assertions are required.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tools', type=Path, required=True)
    tools = parser.parse_args().tools.resolve(strict=True)
    info = json.loads((tools / 'installation.json').read_bytes())
    assert info['target'] == HOST
    for name in [COMPILER, BROKER, VERIFIER]:
        assert digest(tools / name) == info['sha256'][name]
    fixture, = [folder for folder in [BILL, ROOT / 'examples/certified-parcel']
                if digest(folder / 'gyeol.policy.json') == info['policySha256']]
    source, = fixture.glob('*.gy')
    raw = source.read_bytes()
    moved = (b'// shift both coordinates\n\n' + raw.replace(b'fn main(', b'fn main(\n    '))
    moved = moved.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n').rstrip() + b' // end'
    annotated = ('\ufeff// 한글 주석과 경계값 é 🤲\r\n'.encode() +
                 moved.replace(b'fn main(', 'fn main(// 입력 😀\r\n'.encode()) + ' 마지막 줄 界'.encode())
    reports = []
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        for i, body in enumerate((raw, moved, annotated)):
            work = root / str(i)
            work.mkdir()
            (work / 'gyeol.policy.json').write_bytes((fixture / 'gyeol.policy.json').read_bytes())
            reports.append(project(work, tools, info, body))
        # Invalid, truncated, overlong, surrogate and out-of-range byte
        # sequences, NUL and non-ASCII syntax remain outside the profile.
        bad = [b'\x80', b'\xc0\x80', b'\xe0\x80\x80', b'\xed\xa0\x80', b'\xf0\x80\x80\x80',
               b'\xf4\x90\x80\x80', b'\xf5', b'\xf1\x90\x91', b'\xe1\x90x', b'\0']
        invalid = [raw + b'\n// ' + data for data in bad] + ['이름 '.encode()+raw]
        for i, data in enumerate(invalid):
            path = work/f'invalid{i}.gy'
            path.write_bytes(data)
            before = {x.name for x in work.iterdir()}
            p, _ = invoke(work, tools/COMPILER, 'build', path.name, '-o', 'denied'+SUFFIX)
            assert p.returncode in (1, 2) and not p.stderr, (p.stdout, p.stderr)
            refusal = json.loads(p.stdout)
            assert refusal['certified'] is refusal['ok'] is False, refusal
            assert refusal['cause']['reason'] == 'unsupported_profile', refusal
            assert path.read_bytes() == data and before == {x.name for x in work.iterdir()}
        development(root, tools / COMPILER)
    print(json.dumps(dict(ok=True, host=HOST, fixture=fixture.name, cases=reports, invalid=len(invalid))))


if __name__ == '__main__':
    main()
