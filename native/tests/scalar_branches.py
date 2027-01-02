"""Pure i64 branch contracts. Run from native with python3 -I -B -S."""
import argparse
from functools import partial
from itertools import product
from math import prod
import json
import operator
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root, dev_success


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def unit(body, ref='x0', bounds='-2 2', mode=''):
    return (f'// 결 🌱\r\n@spec {{ range0:{bounds} {mode}result:{ref} }}\r\n'
            f'fn pick(x:i64)->i64 {{ {body} }}\r\n'
            'fn main(n:i64)->i64 { return pick(n); }\r\n')


def test(compiler, work):
    builder = ModuleBuilder(work, require)
    compile_one = partial(builder, compiler=compiler)
    # Count one completed export scenario, program invocation or negative
    # source as a check. Keep the tuple and CLI totals separate.
    totals = dict(passed=0, exports=0, tuples=0, nativeValues=0, refusals=0)

    def exported(text, expected, target=host):
        compile_one(text, 'check', target=target)
        assert json.loads(invoke([compiler, 'dev', 'check', '--export', work/'unit.gy',
                                  '--json', '--target', target], work).stdout) == dev_success()
        rows = compile_one(text, 'proof', target=target)['exports']
        obj = compile_one(text, 'object', target=target)
        header = compile_one(text, 'header', target=target)
        program = compile_one(text, 'build', target=target)
        data = program.read_bytes()
        assert [r['symbol'] for r in rows] == list(expected), rows
        for row in rows:
            name = row['symbol']
            ref, cases = expected[name]
            assert row['arithmetic'] == 'exhaustive'
            spec = row['spec']
            assert (spec['result'], spec['cases']) == (ref, cases), spec
            assert spec['evidence'] == 'decoded-x86-64' and spec['domain'] == 'inputRanges'
            axes = row['inputRanges']
            assert 1 <= len(axes) <= 3
            assert [a['argument'] for a in axes] == list(range(len(axes)))
            assert all(type(a[k]) is int for a in axes for k in ('min', 'max'))
            assert all(-(1 << 63) <= a['min'] <= a['max'] < 1 << 63 for a in axes)
            assert prod(a['max'] - a['min'] + 1 for a in axes) == cases
            code = bytes.fromhex(row['hex'])
            start = row['offset']
            assert code and obj[start:start+len(code)] == code and code in data, name
            assert row['linkSymbol'].encode('ascii') in header, name
            totals['exports'] += 1
            totals['tuples'] += cases
        totals['passed'] += 1
        return program

    def outputs(program, wanted, *args):
        actual = list(map(int, invoke([program, *map(str, args)], work).stdout.split()))
        assert len(actual) == len(wanted), (len(actual), len(wanted))
        for i, value in enumerate(wanted):
            assert actual[i] == value, (i, value, actual[i])
        totals['nativeValues'] += len(wanted)
        totals['passed'] += 1

    example = (root/'examples/scalar_branches.gy').read_text('ascii')
    specs = dict(distance=('sub(max(x0,x1),min(x0,x1))', 65536),
                 clipped=('min(max(x0,-8),8)', 256))
    for target in ('linux-x64', 'windows-x64'):
        program = exported(example, specs, target)
        if target == host:
            outputs(program, [42])
    sweep = example.split('fn main')[0] + """
fn main()->i64 {
    for i in 0..256 {
        for j in 0..256 { print(distance(i - 128,j - 128)); }
        print(clipped(i - 128));
    }
    return 0;
}"""
    values = []
    for i in range(-128, 128):
        values.extend(abs(i-j) for j in range(-128, 128))
        values.append(min(max(i, -8), 8))
    outputs(compile_one(sweep), values + [0])

    # Formula arithmetic here is bounded. Python comparisons provide the
    # independent oracle, including ties where strictness changes the result.
    less = 'min(max(sub(x1,x0),0),1)'
    greater = 'min(max(sub(x0,x1),0),1)'
    unequal = 'min(max(sub(x1,x0),sub(x0,x1)),1)'
    comparisons = [('<', operator.lt, less), ('>', operator.gt, greater),
                   ('!=', operator.ne, unequal), ('==', operator.eq, f'sub(1,{unequal})'),
                   ('>=', operator.ge, f'sub(1,{less})'), ('<=', operator.le, f'sub(1,{greater})')]
    declarations, specs, oracles = [], {}, []
    for op, predicate, bit in comparisons:
        for explicit in (True, False):
            name = 'choose' + str(len(specs))
            formula = f'add(sub(x2,7),mul(16,{bit}))'
            specs[name] = formula, 125
            oracles.append(predicate)
            test = f'((x {op} y))' if explicit else f'(x+1) {op} (y+1)'
            other = 'let v=z-7; return v;'
            if explicit:
                other = 'else {' + other + '}'
            declarations.append(
                f'@spec {{range0:-2 2 range1:-2 2 range2:-2 2 result:{formula}}}\n'
                f'fn {name}(x:i64,y:i64,z:i64)->i64 {{if {test} '
                f'{{let v:i64=z+9; return v;}} {other}}}\n')
    main = ('fn main()->i64 {for a in 0..5 {for b in 0..5 {for c in 0..5 {'
            + ''.join(f'print({n}(a-2,b-2,c-2));' for n in specs) + '}}}return 0;}')
    wanted = [z+9 if pred(x,y) else z-7 for x,y,z in product(range(-2,3), repeat=3)
              for pred in oracles]
    outputs(exported(''.join(declarations)+main, specs), wanted+[0])

    # No input subtraction can safely compare both extremes. These cases
    # also distinguish an XOR of exactly INT64_MIN from a zero difference.
    lo, hi = -(1 << 63), (1 << 63)-1
    for x, y in [(lo,hi), (hi,lo), (lo,0), (0,lo), (lo,lo), (hi,hi)]:
        for op, pred, _ in comparisons:
            value = 17 if pred(x,y) else -6
            text = unit(f'if x {op} {y} {{return 17;}} return -6;', str(value), f'{x} {x}')
            outputs(compile_one(text), [value], x)

    # A missing inner else can reach the continuation of the outer block.
    # In the last example both inner decisions are true on x=-2. The first
    # return must win over the later, different result.
    clip = 'min(max(x0,-1),1)'
    for body in [
        'let n=x; if n<0 {if n < -1 {return -1;} return n;} if n>1 {return 1;} return n;',
        'if x<0 {if x < -1 {return -1;}} else if x>1 {return 1;} return x;',
        'if x<0 {if x < -1 {return -1;}} else {if x>1 {return 1;}} return x;',
        'if x<0 {if x < -1 {return -1;}} if x>0 {if x>1 {return 1;}} return x;',
        'if x<0 {if x < -1 {return -1;}} else {return min(x,1);} let y=x; return y;',
        'if x<=0 {if x<0 {if x<0 {return -1;}} if x>=0 {return 0;}} return 1;',
        'if x<0 {if x < -1 {return -1;}} if x!=0 {if x!=1 {return min(x,1);}} return x;',
    ]:
        program = exported(unit(body, clip), dict(pick=(clip, 5)))
        for x in range(-2, 3):
            outputs(program, [min(max(x, -1), 1)], x)

    # A comparison on each axis must be checked on their Cartesian product.
    agreement = ('@spec {range0:-2 2 range1:-2 2 result:min(max(min(x0,x1),0),1)}\n'
                 'fn both(x:i64,y:i64)->i64 {if x>0 {if y>0 {return 1;}} return 0;}\n'
                 'fn main(x:i64,y:i64)->i64 {return both(x,y);}')
    program = exported(agreement, dict(both=('min(max(min(x0,x1),0),1)', 25)))
    for x, y in product(range(-2, 3), repeat=2):
        outputs(program, [int(x > 0 and y > 0)], x, y)

    # Both operands of a repeated operation are significant. Reversed
    # subtraction must stay distinct even when addition can commute.
    for body, ref, oracle in [
        ('if ((x+1) < 0) {return 1+x;} return 0;', 'min(add(x0,1),0)', lambda x: min(x+1, 0)),
        ('if x-1 < 0 {return 1-x;} return 0;', 'max(sub(1,x0),0)', lambda x: max(1-x, 0)),
        ('if (((x&1) == 0)) {return x;} else {return x-1;}', 'sub(x0,band(x0,1))',
         lambda x: x-x%2),
    ]:
        program = exported(unit(body, ref, '-4 3'), dict(pick=(ref, 8)))
        for x in range(-4, 4):
            outputs(program, [oracle(x)], x)

    # Native i64 operands wrap before the signed comparison. The separate
    # reference expression is defined over the entire declared interval.
    for body, ref, start, want in [
        ('if x+1<x {return x-1;} return x;', f'min(x0,{hi-1})', hi-1, hi-1),
        ('if x-1>x {return x+1;} return x;', f'max(x0,{lo+1})', lo, lo+1),
    ]:
        bounds = f'{start} {start+1}'
        program = exported(unit(body, ref, bounds), dict(pick=(ref, 2)))
        for x in (start, start+1):
            outputs(program, [want], x)

    # Partial returns on independent axes. Cover the continuation of the
    # true arm, the false arm and two successive guards that both match.
    for body, ref, oracle in [
        ('if x<=0 {if 0>=y {return 1;} else if z>0 {return 2;}} return 0;',
         'mul(sub(1,x0),add(sub(1,x1),mul(2,mul(x1,x2))))',
         lambda x, y, z: 0 if x else 1 if not y else 2 if z else 0),
        ('if x>0 {if y>0 {return 1;}} else {if z>0 {return 2;}} return 0;',
         'add(mul(x0,x1),mul(2,mul(sub(1,x0),x2)))',
         lambda x, y, z: 1 if x and y else 2 if not x and z else 0),
        ('if x>0 {if y>0 {return -1;}} if z>0 {return 2;} return 0;',
         'add(mul(2,x2),mul(mul(x0,x1),sub(-1,mul(2,x2))))',
         lambda x, y, z: -1 if x and y else 2 if z else 0),
        ('if x>0 {return 1;} else if y>0 {if z>0 {return 2;}} return 0;',
         'add(x0,mul(2,mul(sub(1,x0),mul(x1,x2))))',
         lambda x, y, z: 1 if x else 2 if y and z else 0),
    ]:
        text = (f'@spec {{range0:0 1 range1:0 1 range2:0 1 result:{ref}}}\n'
                f'fn pick(x:i64,y:i64,z:i64)->i64 {{{body}}}\n'
                'fn main(a:i64,b:i64,c:i64)->i64 {return pick(a,b,c);}')
        program = exported(text, dict(pick=(ref, 8)))
        for args in product((0, 1), repeat=3):
            outputs(program, [oracle(*args)], *args)

    def reject(source, code, *, token=None, **failure):
        for verb in ('check', 'proof', 'object', 'header', 'build'):
            diag = compile_one(source, verb, code)
            if verb == 'check':
                args = [compiler, 'dev', 'check', '--export', work/'unit.gy', '--json']
                assert json.loads(invoke(args, work, 1).stdout) == diag
                totals['refusals'] += 1
            if token:
                raw = source.encode()
                start = raw.index(token.encode(), raw.index(b'@spec'))
                assert diag['span'] == dict(start=start, end=start+len(token.encode())), diag
            if failure:
                found = diag['contractFailure']
                assert all(found[k] == v for k, v in failure.items()), (found, failure)
            totals['refusals'] += 1
        totals['passed'] += 1

    reject(unit('if x < 0 { return x-1; } return x;'), 'S324', token='<',
           reason='spec_mismatch', inputs=[-2], expected=-2, actual=-3)
    reject(unit('if x <= 0 { return x; } else {return x+1;}'), 'S324', token='<=',
           reason='spec_mismatch', inputs=[1], expected=1, actual=2)
    reject(unit('if x<=0 {if x<0 {return x;}} return x+1;'), 'S324',
           reason='spec_mismatch', inputs=[0], expected=0, actual=1)
    reject(unit('if x != 65535 {return x;} return x-1;', bounds='0 65535'), 'S324',
           reason='spec_mismatch', inputs=[65535], expected=65535, actual=65534)
    corner = ('@spec {range0:0 255 range1:0 255 result:add(x0,x1)}\n'
              'fn pick(x:i64,y:i64)->i64 {if x==255 {if y==255 {return 0;}} return x+y;}\n'
              'fn main(a:i64,b:i64)->i64 {return pick(a,b);}')
    reject(corner, 'S324', reason='spec_mismatch', inputs=[255, 255], expected=510, actual=0)
    valid = 'if x == 0 {return 0;} return x;'
    reject(unit(valid, mode='work:8 proof:exhaustive ', bounds=f'{lo} {hi}'), 'S324', reason='spec_budget', actual=hi, limit=65536)
    reject(unit(valid, ref='add(x0,1)', bounds=f'{hi} {hi}'), 'S324',
           reason='spec_domain', inputs=[hi])
    reject(unit(valid, mode='work:8 proof:exhaustive ', bounds='0 65536'), 'S324', reason='spec_budget', actual=65537, limit=65536)
    reject(unit(valid, ref='div(x0,x0)', bounds='0 2'), 'S324', reason='spec_domain', inputs=[0])
    reject(unit(valid, mode='proof:poly '), 'S350', token='if')
    reject(unit(valid, ref='x0<1'), 'S357', token='<')
    reject(unit('if x<0 {return x;}'), 'S350')
    reject(unit('if x==x {return x;}'), 'S350')
    reject(unit('if x<0 {if x < -1 {return -1;}} else if x>1 {return 1;}'), 'S350')
    reject(unit('if x<0 {if x < -1 {return -1;}} else {if x>1 {return 1;}}'), 'S350')
    reject(unit('if x<0 {return x;} else {return x;} return x;'), 'S350')
    reject(unit('if x<0 {let inside=x; return inside;} return inside;'), 'S303')
    reject(unit('if x<0 {let x=0; return x;} return x;'), 'S302')
    reject(unit('if x<0 {} else {return x;} return x;'), 'S350')
    reject(unit('if x<0 {let y=x;} else {return x;} return x;'), 'S350')
    reject(unit('if x==0 {return x;} else if x!=0 {return x;}'), 'S350')
    reject(unit('if x {return x;} return x;'), 'S350')
    reject(unit('if x<0<1 {return x;} return x;'), 'S350')
    reject(unit('if x<0 {let a=x; return a;} else {return a;}'), 'S303')
    for body, token in [
        ('if x==x {return x;} else {let bad=x/0; return x;}', '/'),
        ('if x/1<0 {return x;} return x;', '/'),
        ('if x%2==0 {return x;} return x;', '%'),
        ('if (x<0)==(x<0) {return x;} return x;', '=='),
        ('if x==x {return x;} return x/2;', '/'),
        ('if x!=x {let dead=x<<width; return dead;} return x;', 'width'),
        ('var y=x; if x<0 {y=0; return y;} return x;', None),
        ('if x<0 && x>1 {return 1;} return x;', '&&'),
        ('if x<0 || x>1 {return 1;} return x;', '||'),
        ('if true {return x;} return x;', 'true'),
    ]:
        reject(unit(body), 'S350', token=token)
    outputs(compile_one(unit('if x<0 {return x;}'*47 + 'return x;')), [-2], -2)
    for depth in (48,129,1025):
        outputs(compile_one(unit('if x<0 {return x;}'*depth + 'return x;')), [-2], -2)

    def grouped(n):
        return unit('if ' + '('*n + 'x<0' + ')'*n + ' {return x;} return x;')

    outputs(compile_one(grouped(64)), [-2], -2)
    outputs(compile_one(grouped(2048)), [-2], -2)
    return dict(ok=True, host=host, **totals)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    args = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    with TemporaryDirectory(dir=root/'build', prefix='scalar-branches-') as tmp:
        print(json.dumps(test(args.compiler.resolve(strict=True), Path(tmp))))
