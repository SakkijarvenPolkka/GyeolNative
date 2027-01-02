"""Reconcile public arithmetic checks at the exhaustive limit. Use --out NEW to keep evidence."""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coff import validate_coff
from exports import validate_elf
from front64_machine import mappings
from scalar_io import box, encode
from selfhost_bootstrap_g11 import reply
from variants import cc, host, invoke, root, suffix


SOURCE = """// 결
@spec {range0:-128 127 range1:-128 127 result:sub(mul(x0,3),x1)}
fn calc(x:i64,y:i64)->i64 {
    let value = x+x+x-y;
    return value;
}
"""
DRIVER = """fn main()->unit {
    for j in 0..256 {
        let y=j-128;
        for i in 0..256 {
            let x=i-128;
            print(str_join("","[",int_text(x),",",int_text(y),",",int_text(calc(x,y)),"]"));
        }
    }
}
"""
WRONG = SOURCE.replace('return value;', 'if x==127 { if y==127 { return value+1; } } return value;')
OVER = """// 결
@spec {range0:-32768 32768 work:2 proof:exhaustive result:x0}
fn calc(x:i64)->i64 {return x;}
"""
BARE = 'bare-x64'
TARGETS = ('linux-x64', 'windows-x64')


def image_name(target, stem):
    return stem + ('.exe' if target == 'windows-x64' else '.elf')


def exercise(compiler, work):
    events = []
    # Confirm that the whole native help block is printed, including the tail.
    assembly = root/'host'/('linux.gya' if host == 'linux-x64' else 'windows.gya')
    banner, = [line for line in assembly.read_bytes().splitlines() if b'--version|--help' in line]
    expected = re.sub(rb'\\([a-fA-F0-9]{2})', lambda m: bytes([int(m[1], 16)]),
                      banner.split(b' ', 2)[2]).removesuffix(b'\0')
    actual = invoke([compiler, '--help'], work).stdout.replace(b'\r\n', b'\n')
    assert actual == expected and b'proof FILE -o NEW --target bare-x64' in actual
    (work/'help.txt').write_bytes(actual)
    events.append(dict(kind='--help', target=host, exit=0, verdict='passed',
                       sha256=sha256(actual).hexdigest()))

    def check(kind, target, cmd, status=0, reason=None):
        p = invoke(cmd, work, status)
        assert not p.stderr and p.stdout.count(b'\n') == 1, (cmd, p.stderr)
        result = reply(p.stdout)
        observed = result.get('contractFailure', {}).get('reason') or result.get('reason') or result.get('code')
        assert result['ok'] is (status == 0) and observed == reason, (cmd, result)
        verdict = {None: 'passed', 'unsupported_profile': 'unsupported', 'S362': 'unsupported',
                   'spec_budget': 'over-budget', 'S501': 'unavailable'}.get(observed, 'rejected')
        if kind in ('verify', 'recheck'):
            assert result['scope'] == ('scalar-arithmetic' if kind == 'verify' else 'scalar-io')
        event = dict(kind=kind, target=target, exit=p.returncode, verdict=verdict,
                     argv=[arg.name if isinstance(arg, Path) else arg for arg in cmd],
                     code=result.get('code'), reason=observed, scope=result.get('scope'))
        detail = result.get('contractFailure', result)
        for key in ('actual', 'expected', 'limit', 'inputs', 'recordIndex'):
            if key in detail:
                event[key] = detail[key]
        if 'span' in result:
            event['span'] = result['span']
        events.append(event)
        return result

    def compile_one(target, verb, source, name=None, reason=None):
        args = [compiler, 'dev', *verb.split(), source]
        if name:
            assert not (work/name).exists()
            args += ['-o', name]
        else:
            args += ['--json']
        result = check(verb, target, [*args, '--target', target], int(bool(reason)), reason)
        if name:
            if reason:
                assert not (work/name).exists()
            else:
                assert (work/name).is_file()
        if reason in ('spec_mismatch', 'spec_budget'):
            token = b'if x' if reason == 'spec_mismatch' else b'spec'
            start = (work/source).read_bytes().index(token)
            assert result['code'] == 'S324' and result['offset'] == start
            assert result['span'] == dict(start=start, end=start+len(token.split()[0]))
            return result['contractFailure']
        return result

    def mismatch(record):
        assert (record['inputs'], record['expected'], record['actual']) == ([127, 127], 254, 255)

    def budget(record):
        assert (record['actual'], record['limit']) == (65537, 65536)

    for name, text in [('bare', SOURCE), ('hosted', SOURCE+DRIVER), ('wrong', WRONG),
                       ('wrong-hosted', WRONG+DRIVER), ('over', OVER)]:
        (work/(name+'.gy')).write_bytes(text.replace('\n', '\r\n').encode('utf-8'))
    # Fix the trusted input statement independently of any generated report.
    statement = box('sub(mul(x0,3),x1)', [(-128, 127), (-128, 127)])
    (work/'statement.json').write_bytes(encode(statement))
    (work/'over.json').write_bytes(encode(box('x0', [(-32768, 32768)])))
    verify, recheck = work/('verify'+suffix), work/('recheck'+suffix)
    for tool, src in [(verify, 'verify_scalar.gy'), (recheck, 'recheck_scalar.gy')]:
        compile_one(host, 'build', root/src, tool.name)

    compile_one(BARE, 'check', 'bare.gy')
    compile_one(BARE, 'check --export', 'bare.gy')
    compile_one(BARE, 'proof', 'bare.gy', 'bare.json')
    bare = json.loads((work/'bare.json').read_bytes())
    assert bare['scope'] == 'standalone-i64' and bare['image'] is False and bare['target'] == BARE
    assert bare['format'] == 'gyeol-bare-arithmetic-v1' and bare['basis'] == 'checked-symbol'
    leaf, = bare['exports']
    assert leaf['inputRanges'] == statement['inputRanges'] and leaf['symbol'] == statement['symbol']
    assert leaf['arithmetic'] == 'exhaustive' and leaf['performance'] == 'unmeasured'
    assert leaf['spec'] == dict(result=statement['result'], cases=65536,
                                evidence='decoded-x86-64', domain='inputRanges')
    events[-1].update(scope=bare['scope'], cases=65536, image=False)
    for verb in ('build', 'object', 'header'):
        compile_one(BARE, verb, 'bare.gy', 'absent', 'S362')
    check('verify', BARE, [verify, 'bare.json'], 2, 'unsupported_profile')
    compile_one(BARE, 'proof', 'missing.gy', 'absent', 'S501')
    for target in (*TARGETS, BARE):
        bad = 'wrong.gy' if target == BARE else 'wrong-hosted.gy'
        for verb in ('check', 'check --export'):
            mismatch(compile_one(target, verb, bad, reason='spec_mismatch'))
        for verb in (('proof',) if target == BARE else ('build', 'proof', 'header', 'object')):
            output = image_name(target, 'absent') if verb == 'build' else 'absent'
            mismatch(compile_one(target, verb, bad, output, 'spec_mismatch'))
        budget(compile_one(target, 'proof', 'over.gy', 'absent', 'spec_budget'))

    images = {}
    proofs = {}
    for target in TARGETS:
        src = 'hosted.gy'
        compile_one(target, 'check', src)
        compile_one(target, 'check --export', src)
        image = image_name(target, target)
        compile_one(target, 'build', src, image)
        for verb in ('header', 'object', 'proof'):
            compile_one(target, verb, src, target+'.'+verb)
        raw = (work/(target+'.proof')).read_bytes()
        obj = (work/(target+'.object')).read_bytes()
        header = (work/(target+'.header')).read_text('ascii')
        report = proofs[target] = json.loads(raw)
        if target == 'linux-x64':
            validate_elf(obj, report, results={'calc': 65536})
        else:
            validate_coff(obj, report, header, proofs['linux-x64'])
        row, = report['exports']
        assert row['linkSymbol'] in header and row['symbol'] == 'calc'
        assert row['spec'] == leaf['spec'] and row['hex'] == leaf['hex']
        assert row['inputRanges'] == [dict(r, check='GYEOL_DEBUG header') for r in statement['inputRanges']]
        info = check('inspect', target, [compiler, 'inspect', src, '--json', '--target', target])
        assert info['target'] == target
        span, = [f['machine']['leaf'] for f in info['functions'] if f['name'] == 'calc']
        a, b = span['start'], span['end']
        program = (work/image).read_bytes()
        assert any(rx and off <= a < b <= off+n for _, off, _, n, rx in mappings(program, target))
        assert program[a:b] == bytes.fromhex(row['hex']) == obj[row['offset']:row['offset']+b-a]
        images[target] = dict(image=sha256(program).hexdigest(), leaf=span, executed=target == host)
        verified = check('verify', target, [verify, target+'.proof', '--object', target+'.object'])
        assert verified == dict(ok=True, scope='scalar-arithmetic', objectCompared=True, manifestCompared=False,
                                proofSha256=sha256(raw).hexdigest(), objectSha256=sha256(obj).hexdigest(),
                                exports=[dict(symbol='calc', arithmetic='exhaustive', cases=65536)])
        events[-1].update(cases=65536, objectCompared=True, manifestCompared=False)
        if target == host:
            observed = invoke([work/image], work).stdout

    check('verify', 'linux-x64', [verify, 'linux-x64.proof', '--object', 'windows-x64.object'],
          1, 'object_mismatch')
    (work/'existing.json').write_bytes(b'preserve')
    check('proof', BARE, [compiler, 'dev', 'proof', 'bare.gy', '-o', 'existing.json', '--target', BARE], 1, 'S503')
    assert (work/'existing.json').read_bytes() == b'preserve'
    lines = observed.splitlines()
    assert len(lines) == 65536
    for i, line in enumerate(lines):
        x, y = i % 256 - 128, i // 256 - 128
        values = json.loads(line)
        assert values == [x, y, 3*x-y] and all(type(v) is int for v in values), (i, line)
    (work/'observed.jsonl').write_bytes(observed)
    (work/'wrong.jsonl').write_bytes(b'\n'.join([*lines[:-1], b'[127,127,255]']) + b'\n')
    ok = check('recheck', host, [recheck, 'statement.json', 'observed.jsonl'])
    assert ok == dict(ok=True, scope='scalar-io', symbol='calc', coverage='exhaustive', arity=2, cases=65536)
    events[-1].update(cases=65536, coverage=ok['coverage'])
    wrong = check('recheck', host, [recheck, 'statement.json', 'wrong.jsonl'], 1, 'spec_mismatch')
    assert wrong['recordIndex'] == 65535
    mismatch(wrong)
    # One input, one term and one result comparison per row.
    budget(check('recheck', host, [recheck, 'over.json', 'observed.jsonl', '--work', '3'], 2, 'spec_budget'))
    return dict(host=host, compiler=sha256(compiler.read_bytes()).hexdigest(), images=images,
                observedRows=len(lines), verdicts=Counter(e['verdict'] for e in events), checks=events)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with assertions enabled.')
    cli = ArgumentParser(description=__doc__)
    cli.add_argument('--compiler', type=Path, default=cc)
    cli.add_argument('--out', type=Path, help='Save inputs, outputs and verdicts in a fresh directory.')
    args = cli.parse_args()
    if args.out:
        destination = args.out.resolve()
        destination.mkdir()
        result = exercise(args.compiler.resolve(), destination)
        (destination/'verdicts.json').write_bytes(json.dumps(result, indent=2).encode() + b'\n')
    else:
        with TemporaryDirectory() as folder:
            result = exercise(args.compiler.resolve(), Path(folder))
    print(json.dumps(dict(passed=len(result['checks']), **result)))
