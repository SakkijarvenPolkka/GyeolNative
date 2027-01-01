"""Compare P37's lane syntax and scalar proof budgets at adjacent inputs.

This test requires the reference CLI on the same host. It compares the complete
response and proof bytes for unchanged cases. Larger boxes now use automatic
proof selection and deep lane formulas reach verification. Validate both sides.
"""
import argparse
import json
from math import prod
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_stage1_compat import digest, targets
from variants import cc, host, invoke, root


def specimens():
    # These examples span different boundaries. 65536 is not an exhaustive
    # work error when the offending number is a lane formula literal.
    rgba = (root / 'examples/premultiply_rgba8_asm.gy').read_text('ascii')
    rule = next(line for line in rgba.splitlines() if line.startswith('@spec'))
    pcm = (root / 'examples/pcm_double.gy').read_text('ascii')
    for value in (65535, 65536):
        term = str(value)
        colour = rgba.replace(rule, '@spec { layout: rgba8 rgb: ' + term + ' alpha: a }')
        clip = pcm.replace('mul(s,2)', 'min(mul(s,2),' + term + ')')
        if value == 65535:
            yield 'rgba-' + term, colour, dict(reason='spec_domain', c=0, a=0)
            yield 'pcm-' + term, clip, dict(method='exhaustive', total=2**16, cases=2**16)
        else:
            yield 'rgba-' + term, colour, dict(token=term)
            yield 'pcm-' + term, clip, dict(token=term)

    for depth in (12, 13):
        ref = 'add(0,'*depth + 'c' + ')'*depth
        text = rgba.replace(rule, '@spec { layout: rgba8 rgb: ' + ref + ' alpha: a }')
        failure = dict(reason='spec_mismatch', c=1, a=0, actual=0, expected=1)
        if depth > 12:
            failure['legacy'] = dict(token='0')
        yield 'depth-' + str(depth), text, failure

    for count in (65535, 65536, 65537):
        high = 2**63 - 1
        text = ('@spec { range0:%d %d result:x0 }' % (high + 1 - count, high) +
                '\nfn probe(x:i64)->i64 {return x;}\n')
        expected = (dict(method='exhaustive', total=count, cases=count) if count <= 65536
                    else dict(method='polynomial', total=count, cases=2, grid=[2]))
        yield 'width-' + str(count), text, expected

    # A distinct final value catches dropping the last case of the sweep.
    text = ('@spec { range0:0 65535 result:min(x0,65534) }\n'
            'fn probe(x:i64)->i64 {return x;}\n')
    yield 'last', text, dict(reason='spec_mismatch', inputs=[65535], expected=65534, actual=65535)
    bounds = ' '.join('range%d:%d %d' % (i, -2**63, 2**63 - 1) for i in range(3))
    text = '@spec { ' + bounds + ' proof:poly result:x0 }\nfn cube(x:i64,y:i64,z:i64)->i64{return x;}\n'
    yield 'cube', text, dict(method='polynomial', total=2**192, cases=2, grid=[2, 1, 1])
    yield 'cube-no-poly', text.replace('proof:poly ', ''), dict(
        method='polynomial', total=2**192, cases=2, grid=[2, 1, 1])


def validate(source, wanted, raw, proof):
    status = json.loads(raw)
    if 'token' in wanted:
        span = status['span']
        assert status['code'] == 'S357' and proof is None
        assert source[span['start']:span['end']] == wanted['token'].encode('ascii'), status
    elif 'reason' in wanted:
        assert status['code'] == 'S324' and proof is None
        failure = status['contractFailure']
        assert all(failure[k] == v for k, v in wanted.items()), (failure, wanted)
    elif proof is not None:
        entry, = json.loads(proof)['exports']
        assert entry['arithmetic'] == wanted['method']
        spec = entry['spec']
        if 'result' in spec:
            total = prod(axis['max'] - axis['min'] + 1 for axis in entry['inputRanges'])
            checked = spec['cases']
        else:
            assert spec['layout'] == 'pcm16'
            total, checked = 2**16, spec['casesPerPath']
        assert spec.get('grid') == wanted.get('grid')
        assert (total, checked) == (wanted['total'], wanted['cases'])
        assert checked == (prod(spec['grid']) if 'grid' in spec else total)
    else:
        assert status == {'ok': True}, status


def main(reference, candidate, out):
    out.mkdir(exist_ok=False)
    rows = []
    tools = {'p37': reference, 'candidate': candidate}
    hashes = {k: digest(p.read_bytes()) for k, p in tools.items()}
    # Generic formula diagnostics include the current scalar input list.
    # Verify that each matches its own CLI and compare every other field.
    messages = {k: json.loads(invoke([exe,'explain','S357'],root).stdout)['message']
                for k, exe in tools.items()}
    for name, text, wanted in specimens():
        legacy = wanted.pop('legacy', None)
        folder = out / name
        folder.mkdir()
        path = folder / 'case.gy'
        source = ('// 경계 검사\n' + text).encode('utf8')
        path.write_bytes(source)
        for target in targets:
            for mode in ('check', 'proof'):
                results = {}
                for label, exe in tools.items():
                    dest = folder / (label + '-' + target + '.json')
                    opts = ['check', '--export', path, '--json'] if mode == 'check' else [
                        'proof', path, '-o', dest]
                    p = invoke([exe, *opts, '--target', target], folder, None, timeout=120)
                    product = dest.read_bytes() if mode == 'proof' and dest.exists() else None
                    (folder / (label + '-' + target + '-' + mode + '.out')).write_bytes(p.stdout)
                    results[label] = p.returncode, p.stdout, product
                    automatic = (wanted.get('method') == 'polynomial' and 'proof:poly' not in text)
                    expected = legacy if legacy and label == 'p37' else wanted
                    if automatic and label == 'p37':
                        expected = dict(reason='spec_budget', actual=min(2**63-1,wanted['total']), limit=65536)
                    assert p.returncode == int('method' not in expected)
                    assert dest.exists() == (mode == 'proof' and not p.returncode)
                    validate(source, expected, p.stdout, product)
                a, b = results.values()
                diagnostic = False
                if a != b and 'token' in wanted:
                    normalized = []
                    for label, (_, raw, _) in results.items():
                        diag = json.loads(raw)
                        message = diag.pop('message')
                        assert message == messages[label]
                        last = message.split('x0..x',1)[1].split()[0]
                        assert last.isdigit() and 'x0..x'+last in diag['hint']
                        diag['hint'] = diag['hint'].replace('x0..x'+last, 'x0..xN')
                        normalized.append(diag)
                    diagnostic = normalized[0] == normalized[1]
                rows.append(dict(name=name, target=target, mode=mode, identical=a == b,
                                 automatic=automatic, diagnostic=diagnostic, expanded=bool(legacy),
                                 status=[a[0], b[0]], response=[digest(a[1]), digest(b[1])],
                                 proof=[digest(r[2]) if r[2] is not None else None for r in (a, b)]))
    assert hashes == {k: digest(p.read_bytes()) for k, p in tools.items()}
    changed = [r for r in rows if not r['identical']]
    failed = [r for r in changed if not r['automatic'] and not r['diagnostic'] and not r['expanded']]
    result = dict(compilers=hashes, host=host, comparisons=len(rows), differences=len(changed),
                  unexpected=len(failed), rows=rows)
    (out / 'report.json').write_bytes((json.dumps(result, indent=2) + '\n').encode())
    print(json.dumps(dict(host=host, comparisons=len(rows), differences=len(changed), unexpected=len(failed))))
    return int(bool(failed))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--reference', required=True, type=Path)
    ap.add_argument('--compiler', default=cc, type=Path)
    ap.add_argument('--out', required=True, type=Path)
    args = ap.parse_args()
    if not __debug__:
        ap.error('enable assertions')
    raise SystemExit(main(args.reference.resolve(strict=True), args.compiler.resolve(strict=True), args.out.resolve()))
