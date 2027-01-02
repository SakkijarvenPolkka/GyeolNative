"""Independent scalar counterexamples and optional P41 infix comparisons."""
import argparse
from itertools import product
import json
import operator
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root, suffix


OPS = (
    ('add', '+', operator.add, 'add', 'sub'),
    ('sub', '-', operator.sub, 'sub', 'add'),
    ('and', '&', operator.and_, 'band', 'or'),
    ('or', '|', operator.or_, 'bor', 'and'),
)
EDGE = 1 << 63


def require(ok, details):
    if not ok:
        raise AssertionError(details)


def word(n):
    return (n + EDGE) % (2 * EDGE) - EDGE


def type_errors(work):
    # A same-named user function in file one cannot capture the typed
    # instruction. Diagnostics must stay relative to file two, BOM included.
    lib, entry = work/'lib.gy', work/'entry.gy'
    runs = 0
    for op, *_ in OPS:
        lib.write_bytes(f'fn {op}(x:bool,y:str)->i64 {{return 7;}}'.encode())
        for index, value, ty in ((1, '1 < 2', 'bool'), (2, '"결"', 'str')):
            args = [value, '1'] if index == 1 else ['1', value]
            text = ('\ufeff// 합 🌱\r\nfn main()->i64 {return i64.' + op + '(' + ','.join(args) + ');}')
            entry.write_bytes(text.encode())
            at = text.encode().index(value.encode())
            out = work/f'refused-{op}-{index}{suffix}'
            for args in (['check-many', lib, entry, '--json'], ['build-many', '-o', out, lib, entry]):
                err = json.loads(invoke([cc, 'dev', *args], work, 1).stdout)
                assert not out.exists() and err['code'] == 'S305' and err['fileIndex'] == 2, err
                assert (err['symbol'], err['argIndex'], err['expected'], err['actual']) == (op, index, 'i64', ty), err
                assert err['span'] == dict(start=at, end=at+len(value.encode())), err
                runs += 1
    return runs


def review(work, reference):
    build = ModuleBuilder(work, require)
    # docs/scalar-proof-v1.md specifies argument zero varying fastest.
    pairs = [(x, y) for y in range(4) for x in range(4)]
    evaluators = {op: fn for op, _, fn, _, _ in OPS}
    rejected = 0
    for op, sign, fn, ref, other in OPS:
        prefix = ('\ufeff// 결 · 값\r\n@spec {range0:0 3 range1:0 3 result:' + ref + '(x0,x1)}\r\n'
                  'fn calc(a:i64,b:i64)->i64 {return ')
        tail = ';}\r\nfn main()->i64 {return calc(3,2);}\r\n'
        good = prefix + f'i64.{op}(a,b)' + tail
        wrong = prefix + f'i64.{other}(a,b)' + tail
        at = len((prefix + 'i64.').encode())
        # The wrong operation agrees at (0,0). Find the first disagreement
        # by evaluation, including noncommutative subtraction.
        x, y = next((a, b) for a, b in pairs if fn(a, b) != evaluators[other](a, b))
        for target in ('linux-x64', 'windows-x64'):
            row, = build(good, 'proof', target=target)['exports']
            assert row['spec']['cases'] == len(pairs)
            if reference:
                infix = prefix + f'a{sign}b' + tail
                assert build(good, 'object', target=target) == build(
                    infix, 'object', target=target, compiler=reference, historical=True)
            for verb in ('check', 'build', 'object', 'header', 'proof'):
                err = build(wrong, verb, 'S324', target)
                assert err['span'] == dict(start=at, end=at+len(other)), err
                failure = err['contractFailure']
                assert failure['reason'] == 'spec_mismatch' and failure['inputs'] == [x, y], err
                assert (failure['expected'], failure['actual']) == (fn(x, y), evaluators[other](x, y)), err
                rejected += 1

    # Each pair of operators appears with both a nested left and a nested
    # right operand. Exercise sign extension and carry across the high bit.
    typed, infix, models = [], [], []
    for (outer, sign, f, _, _), (inner, token, g, _, _) in product(OPS, repeat=2):
        typed.append(f'i64.{outer}(i64.{inner}(a,b),i64.{inner}(b,1))')
        infix.append(f'((a{token}b){sign}(b{token}1))')
        models.append((f, g))

    def program(exprs):
        return 'fn main(a:i64,b:i64)->unit {' + ''.join(f'print({e});' for e in exprs) + '}'

    executables = [build(program(typed))]
    if reference:
        executables.append(build(program(infix), compiler=reference, historical=True))
    values = (-EDGE, -EDGE+1, -(1 << 32), -1, 0, 1, 1 << 32, EDGE-2, EDGE-1)
    for a, b in product(values, repeat=2):
        expected = [word(f(word(g(a, b)), word(g(b, 1)))) for f, g in models]
        for app in executables:
            out = invoke([app, str(a), str(b)], work).stdout
            assert list(map(int, out.split())) == expected, (app, a, b, out)

    def nested(n):
        return 'fn main()->i64{return ' + 'i64.add(1,'*n + '0' + ')'*n + ';}'

    assert invoke([build(nested(64))], work).stdout.strip() == b'64'
    err = build(nested(65), 'build', 'S402')
    # The first operand of the innermost pair already exceeds the budget.
    limit = nested(65).rindex('1,0')
    assert err['span'] == dict(start=limit, end=limit+1), err
    diagnostics = type_errors(work)
    return dict(host=host, passed=build.serial+diagnostics, compilerRuns=build.serial+diagnostics, counterexampleChecks=rejected,
                multiFileTypeErrors=diagnostics,
                arithmeticValuesPerCompiler=len(models)*len(values)**2,
                referenceObjects=2*len(OPS) if reference else 0, acceptedDepth=64, rejectedDepth=65)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', type=Path, help='released P41 host compiler')
    args = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    with TemporaryDirectory(dir=root/'build', prefix='integer-review-') as directory:
        peer = args.reference.resolve(strict=True) if args.reference else None
        print(json.dumps(review(Path(directory), peer)))
