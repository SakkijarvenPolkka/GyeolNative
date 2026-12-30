"""P43-02. Check pure scalar placement via the hosted compiler CLI."""
import argparse
from functools import partial
from itertools import product
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root, suffix


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def score4(a, b, c, d):
    t = c - b
    p = (c + d) ^ a
    return t + d - (p - (t - p))


# The first two expressions benefit from a different traversal. The next
# two can recompute one cheap difference. A square uses both edges at once.
EXAMPLES = (
    (2, 'return (a+a)-(b-a);', 'sub(add(x0,x0),sub(x1,x0))',
     lambda a, b: 3*a-b, 13, 5),
    (2, 'return (a*a)-(a^b);', 'sub(mul(x0,x0),bxor(x0,x1))',
     lambda a, b: a*a-(a^b), 14, 5),
    (3, 'let t=b-a; return b*(c^(b*t))-t-a;',
     'sub(sub(mul(x1,bxor(x2,mul(x1,sub(x1,x0)))),sub(x1,x0)),x0)',
     lambda a, b, c: b*(c^(b*(b-a)))-b, 27, 9),
    (4, 'let t=c-b; let p=(c+d)^a; return (t+d)-(p-(t-p));',
     'sub(add(sub(x2,x1),x3),sub(bxor(add(x2,x3),x0),sub(sub(x2,x1),bxor(add(x2,x3),x0))))',
     score4, 28, 10),
    (2, 'let t=a-b; return t*t;', 'mul(sub(x0,x1),sub(x0,x1))',
     lambda a, b: (a-b)**2, 11, 4),
    # Both original orders ran out of registers. The second case also
    # requires inexpensive literals to be available at their last use.
    (3, 'return ((((a+b)-(a+a))+((a+c)-(b+b)))+(((b+a)-(a-c))-((a+a)-(c+b))));',
     'add(add(mul(x0,-2),mul(x1,1)),mul(x2,3))',
     lambda a, b, c: -2*a+b+3*c, 64, 22),
    (1, 'let p=a&1; let q=a&2; let r=a&4; let s=a&8; let t=a&16; let u=a&32; '
        'return (p^q^r^s^t^u)+(p|q|r|s|t|u);',
     'add(band(x0,63),band(x0,63))', lambda a: 2*(a&63), 134, 32),
)


def unit(n, body, ref, size, count):
    names = 'abcd'[:n]
    ranges = ' '.join(f'range{i}:-2 2' for i in range(n))
    params = ','.join(name+':i64' for name in names)
    lines = [f'@spec {{ {ranges} result:{ref} }}',
             f'@machine_contract {{target:x86_64 max_bytes:{size} max_instructions:{count}}}',
             f'fn score({params})->i64 {{ {body} }}', 'fn main()->i64 {']
    for i, name in enumerate(names):
        lines.append(f'for i{i} in 0..5 {{ let {name}=i{i}-2;')
    lines.extend([f'print(score({",".join(names)}));', '}'*n, 'return 0;', '}'])
    return '\n'.join(lines)+'\n'


def saturated(limit):
    pred = f'min(add(x0,x1),{limit})'
    return [(2, f'if a>0 {{ if b>{limit}-a {{ return {limit}; }} }} return a+b;',
             pred, lambda a, b: min(a+b, limit)),
            (4, f'if a=={limit} {{ return {limit}+c+d; }} '
                f'if a+b>={limit} {{ return {limit}+c; }} return a+b;',
             f'add(add({pred},mul(max(sub({pred},{limit-1}),0),x2)),'
             f'mul(max(sub(x0,{limit-1}),0),x3))',
             lambda a,b,c,d: min(a+b, limit)+(c if a+b>=limit else 0)+(d if a==limit else 0))]


def independent(compiler, work, build):
    """Check both object formats with the standalone arithmetic decoder."""
    checker = work/('verify'+suffix)
    invoke([compiler,'build',root/'verify_scalar.gy','-o',checker],work)
    count = tuples = 0
    # Split each axis into three bands with repeated thresholds. The
    # specification uses quotient and remainder without those thresholds.
    for width in (2,3,5):
        limit = 3*width-1
        def bands(arg):
            return '+'.join(f'min(max({arg}-{i*width-1},0),1)' for i in (1,2))
        def distance(op):
            lo,hi = (f'{op}(x{i},{width})' for i in (0,1))
            return f'sub(max({lo},{hi}),min({lo},{hi}))'
        body = f'let h=({bands("a")})-({bands("b")}); let k=(a-b)-h*{width}; return max(k,-k)+max(h,-h);'
        formula = f'add({distance("div")},{distance("mod")})'
        cases = saturated(limit)+[(2,body,formula,
                  lambda a,b: abs(a%width-b%width)+abs(a//width-b//width))]
        for arity,body,formula,oracle in cases:
            ranges = ' '.join(f'range{i}:0 {limit}' for i in range(arity))
            args = ','.join(k+':i64' for k in 'abcd'[:arity])
            text = f'@spec {{ {ranges} result:{formula} }}\nfn value({args})->i64 {{ {body} }}\n'
            expected = (limit+1)**arity
            for target in ('linux-x64','windows-x64'):
                obj = build(text,'object',target=target)
                info = build(text,'proof',target=target)
                export, = info['exports']
                require(export['spec']['cases']==expected, export)
                (work/'data.o').write_bytes(obj)
                (work/'data.json').write_text(json.dumps(info,separators=(',',':')),encoding='ascii')
                r = json.loads(invoke([checker,'data.json','--object','data.o'],work).stdout)
                require(r['ok'] and r['objectCompared'] and r['exports'][0]['cases']==expected,r)
                # Change just the root operation. Wrapping a full-size reference
                # would test the expression limit before it tested the result.
                op = formula.split('(',1)[0]
                wrong = dict(add='sub', min='max')[op] + formula[len(op):]
                bad = text.replace('result:'+formula, 'result:'+wrong)
                err = build(bad,'proof','S324',target)['contractFailure']
                actual = oracle(*err['inputs'])
                require(err['reason']=='spec_mismatch' and err['actual']==actual and err['expected']!=actual,err)
                count += 1
                tuples += expected
    return count,tuples


def run(compiler, work):
    build = partial(ModuleBuilder(work, require), compiler=compiler)
    accepted = rejected = rows = 0
    for target in ('linux-x64', 'windows-x64'):
        for n, body, ref, oracle, size, count in EXAMPLES:
            text = unit(n, body, ref, size, count)
            build(text, 'check', target=target)
            export = [compiler, 'check', '--export', work/'unit.gy', '--json', '--target', target]
            assert json.loads(invoke(export, work).stdout) == {'ok': True}
            row, = build(text, 'proof', target=target)['exports']
            assert row['arithmetic'] == 'exhaustive'
            assert row['spec']['result'] == ref and row['spec']['cases'] == 5**n
            cost = row['proof']
            assert cost['bytes'] <= cost['maxBytes'] == size
            assert cost['instructions'] <= cost['maxInstructions'] == count
            code = bytes.fromhex(row['hex'])
            obj = build(text, 'object', target=target)
            assert len(code) == cost['bytes']
            assert obj[row['offset']:row['offset']+len(code)] == code
            assert b'gyeol_valid_score' in build(text, 'header', target=target)
            exe = build(text, 'build', target=target)
            assert code in exe.read_bytes()
            if target == host:
                expected = [oracle(*point) for point in product(range(-2,3), repeat=n)]
                actual = list(map(int, invoke([exe], work).stdout.split()))
                assert actual == expected+[0], (body, actual[:5])
                rows += len(expected)
            accepted += 1
            # A wrong reference must still fail even when the body fits.
            for reason, formula, limit, budget in (
                ('spec_mismatch', f'add({ref},1)', size, count),
                ('max_bytes', ref, cost['bytes']-1, count),
                ('max_instructions', ref, size, cost['instructions']-1),
            ):
                bad = unit(n, body, formula, limit, budget)
                for mode in ('check', 'proof', 'object', 'header', 'build'):
                    why = build(bad, mode, 'S324', target)['contractFailure']
                    assert why['reason'] == reason, (body, why)
                    if reason == 'spec_mismatch':
                        value = oracle(*([-2]*n))
                        assert why['inputs'] == [-2]*n
                        assert (why['expected'], why['actual']) == (value+1, value)
                    else:
                        field = 'bytes' if reason == 'max_bytes' else 'instructions'
                        assert (why['limit'], why['actual']) == (cost[field]-1, cost[field])
                    rejected += 1
        # Failed trials must restore all original source locations.
        pressure = unit(3, 'return (((((a+b)-(b+a))-((c+c)+(b-b)))-(((a-a)+(b+b))-((a+a)+(a-b))))'
                        '-((((c+b)+(c-c))+((c+c)-(b-c)))+(((a+b)+(a+b))+((c-a)+(b-b)))));',
                        'add(add(mul(x0,2),mul(x1,-5)),mul(x2,-7))', 512, 128)
        for mode in ('check', 'proof', 'object', 'header', 'build'):
            diag = build(pressure, mode, 'S325', target)
            assert diag['span'] == {'start': 274, 'end': 275}
            detail = diag['registerPressure']
            assert (detail['class'], detail['phase']) == ('gpr', 'leaf')
            assert (detail['available'], detail['requiredAtSite']) == (6, 7)
            assert detail['liveDefinitions'] == [173, 179, 185, 280, 226, 291]
            rejected += 1
    objects, points = independent(compiler, work, build)
    return dict(ok=True, passed=accepted+rejected+objects, host=host, accepted=accepted,
                replayedObjects=objects, replayedTuples=points,
                rejected=rejected, rows=rows)


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--compiler', type=Path, default=cc)
    args = ap.parse_args()
    if not __debug__:
        ap.error('enable assertions')
    with TemporaryDirectory(prefix='scalar-placement-') as tmp:
        print(json.dumps(run(args.compiler.resolve(strict=True), Path(tmp))))
