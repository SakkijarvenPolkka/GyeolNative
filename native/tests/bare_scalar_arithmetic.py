"""Exercise the public CLI with standalone signed integer formulas only."""
import json
import os
import subprocess
from itertools import chain
from math import prod
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
cc = root/'build'/('gyeol.exe' if sys.platform=='win32' else 'gyeol-linux-x64')


def invoke(args, directory, expected):
    env = {k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ}
    p = subprocess.run(args, cwd=directory, env=env, capture_output=True, timeout=30)
    assert p.returncode == expected and not p.stderr, (args,p.returncode,p.stdout,p.stderr)
    return p


TARGET = 'bare-x64'
HEADER = dict(format='gyeol-bare-arithmetic-v1', target=TARGET, scope='standalone-i64',
              basis='checked-symbol', image=False)
MIN, MAX = -2**63, 2**63-1


def formula(name, bounds, result, body, grid=None):
    ranges = ' '.join(f'range{i}:{a} {b}' for i, (a, b) in enumerate(bounds))
    params = ','.join(v+':i64' for v in 'xyz'[:len(bounds)])
    mode = ' proof:poly' if grid else ''
    code = (f'@spec {{{ranges}{mode} result:{result}}}\n'
            f'fn {name}({params})->i64{{return {body};}}\n')
    return code, (name, bounds, result, grid)


def examples():
    example = (root/'examples/bare_scalar.gy').read_text('ascii')
    first = ('scaleBias', [(-8, 7), (-2, 2)], 'add(mul(x0,3),x1)', None)
    yield example, [first]
    rows = [
        formula('identity', [(-1, 1)], 'x0', 'x'),
        formula('affineBias', [(-7, 7)], 'add(mul(x0,-3),2)', '2-x*3'),
        formula('negated', [(-7, 8)], 'sub(0,x0)', '-x'),
        formula('complement', [(-8, 8)], 'bxor(x0,-1)', '~x'),
        formula('clip', [(-8, 8)], 'max(-3,min(x0,3))', 'max(-3,min(x,3))'),
        formula('maskBits', [(-8, 8)], 'bor(band(x0,3),8)', '(x & 3) | 8'),
        formula('shiftLeft', [(-8, 8)], 'shl(x0,63)', 'x << 63'),
        formula('shiftRight', [(-8, 8)], 'sar(x0,2)', 'x >> 2'),
        formula('shiftClear', [(-8, 8)], 'shr(x0,1)', 'x >>> 1'),
        formula('three', [(-3, 3), (-2, 2), (-2, 2)], 'mul(add(x0,x1),x2)', '(x+y)*z'),
        formula('quotientRef', [(-8, 8)], 'div(mul(x0,3),3)', 'x'),
        formula('remainderRef', [(-6, 6)], 'mod(x0,7)', 'x'),
        formula('upper', [(MAX-1, MAX)], 'sub(x0,4294967296)', 'x-4294967296'),
        formula('lower', [(MIN, MIN+2)], 'add(x0,4294967296)', 'x+4294967296'),
        formula('minConst', [(-1, 1)], str(MIN), str(MIN)),
        formula('budgetEdge', [(0, 255), (-128, 127)], 'add(x0,x1)', 'x+y'),
        formula('wide', [(-100000, 100000)], 'add(mul(x0,-3),2)', '2-x*3', [2]),
        formula('quad', [(-300, 300), (-250, 250)], 'mul(mul(x0,x0),x1)', 'x*x*y', [3, 2]),
        formula('whole', [(MIN, MAX)]*3, 'x0', 'x', [2, 1, 1]),
    ]
    for source, model in rows:
        yield source, [model]
    yield example + rows[-2][0], [first, rows[-2][1]]


def rejected():
    # Brackets mark the exact error span. They are absent in the source.
    def scalar(ref, body='x', bounds='-1 1'):
        return (f'@spec {{range0:{bounds} result:{ref}}}\n'
                f'fn sample(x:i64)->i64{{return {body};}}\n')
    def spec(text):
        return text.replace('@spec', '@[spec]', 1)
    def mismatch(inputs, expected, actual):
        return dict(reason='spec_mismatch', inputs=inputs, expected=expected, actual=actual)
    yield 'S324', scalar('add(x0,1)', 'x[+]2'), mismatch([-1], 0, 1)
    yield 'S324', scalar('min(x0,65534)', 'x', '0 65535').replace('return', '[return]'), mismatch([65535], 65534, 65535)
    yield ('S324', '@spec {range0:-1 2 range1:0 2 range2:-2 1 result:min(add(add(x0,x1),x2),4)}\n'
           'fn tri(x:i64,y:i64,z:i64)->i64{return (x+y)[+]z;}\n', mismatch([2, 2, 1], 4, 5))
    yield ('S324', scalar('mul(x0,x0)', 'x', '0 100000 proof:poly').replace('return', '[return]'),
           mismatch([2], 4, 2))
    good = (root/'examples/bare_scalar.gy').read_text('ascii')
    yield 'S324', good+scalar('mul(x0,2)', 'x[*]3', '0 3'), mismatch([1], 2, 3)
    yield 'S324', spec(scalar('x0', bounds='0 65536 work:2 proof:exhaustive')), dict(reason='spec_budget', actual=65537, limit=65536)
    yield 'S324', spec(scalar('x0', bounds=f'{MIN} {MAX} work:2 proof:exhaustive')), dict(reason='spec_budget', actual=MAX, limit=65536)
    for ref, body, bounds, point in [
        ('add(x0,1)', 'x+1', f'{MAX-1} {MAX}', MAX),
        ('sub(x0,1)', 'x-1', f'{MIN} {MIN+1}', MIN),
        ('mul(x0,x0)', 'x*x', '3037000499 3037000500', 3037000500),
        ('div(x0,x0)', '1', '-1 1', 0), ('mod(x0,x0)', '0', '-1 1', 0),
        ('div(x0,-1)', '-x', f'{MIN} {MIN}', MIN),
    ]:
        yield 'S324', spec(scalar(ref, body, bounds)), dict(reason='spec_domain', inputs=[point])
    yield 'S324', spec(scalar('band(x0,2)', 'x&2', '-1 1 proof:poly')), dict(reason='spec_path')
    yield 'S324', spec(scalar('add(x0,1)', 'x+1', f'{MAX-1} {MAX} proof:poly')), dict(reason='spec_path')
    yield 'S353', scalar('x0', bounds='2 1').replace('range0', '[range0]'), {}
    yield 'S353', scalar('x0', bounds='1 2 [range0]:2 3'), {}
    yield 'S353', spec(scalar('x0').replace('range0:-1 1 ', '')), {}
    yield 'S353', spec(scalar('x0').replace('x:i64', 'x:i64,y:i64')), {}
    yield 'S357', spec(scalar('x1')), {}
    yield 'S357', scalar('shl(x0,[64])', 'x+x'), {}
    yield 'S350', scalar('div(x0,2)', 'x[/]2'), {}
    yield 'S350', scalar('mod(x0,2)', 'x[%]2'), {}
    yield 'S350', scalar('mul(x0,2)', 'x<<[64]'), {}
    yield 'S362', good+'[fn] other(x:i64)->i64{return x+1;}\n', {}


def p40_examples():
    # Reuse both unmodified mathematical declarations from the P40 example.
    source = (root/'examples/scalar_branches.gy').read_bytes()
    pair, marker, _ = source.partition(b'\nfn main(')
    assert marker and pair.count(b'@spec') == 2
    yield pair.decode('utf8'), [
        ('distance', [(-128,127), (-128,127)], 'sub(max(x0,x1),min(x0,x1))', None),
        ('clipped', [(-128,127)], 'min(max(x0,-8),8)', None)]
    for name, bounds, ref, block in [
        ('absolute', [(-20,20)], 'max(x0,sub(0,x0))', 'if x<0{return -x;} return x;'),
        ('lower', [(-3,3)]*2, 'min(x0,x1)', 'if (x<=y){return x;} return y;'),
        ('higher', [(MIN,MIN+5),(MAX-3,MAX)], 'max(x0,x1)', 'if x>=y{return x;} return y;'),
        ('same', [(-3,3)]*2, 'sub(x0,x1)', 'if x==y{return 0;} return x-y;'),
        ('different', [(-3,3)]*2, 'sub(x0,x1)', 'if x!=y{return x-y;} return 0;'),
        ('rise', [(-10,10)], 'max(0,add(x0,3))', 'let t=x+3; if t<0{return 0;} return t;'),
        ('power', [(-100,100)], 'mul(x0,x0)', 'if x<0{let v= -x; return v*v;} return x*x;'),
        ('wideClip', [(-2147483652,-2147483640)], 'min(x0,-2147483648)',
         'if x> -2147483648{return -2147483648;} return x;'),
        ('translate', [(-2,2)], 'add(x0,37)', 'let k:i64=37; return x+k;'),
    ]:
        declaration, model = formula(name,bounds,ref,'x')
        yield declaration.replace('return x;',block), [model]


def p40_rejected():
    yield ('S324', '@spec {range0:0 65535 result:min(x0,65534)}\n'
           'fn endPoint(x:i64)->i64{if x [>] 65535{return 65534;} return x;}\n',
           dict(reason='spec_mismatch', inputs=[65535], actual=65535, expected=65534))
    yield ('S324', '@spec {range0:-3 3 result:max(x0,0)}\n'
           'fn shifted(x:i64)->i64{if x[<]0{return 0;} return x+1;}\n',
           dict(reason='spec_mismatch', inputs=[0], actual=1, expected=0))
    yield ('S324', f'@[spec] {{range0:{MIN} {MIN+1} result:max(x0,sub(0,x0))}}\n'
           'fn magnitude(x:i64)->i64{if x<0{return -x;} return x;}\n',
           dict(reason='spec_domain', inputs=[MIN]))
    yield ('S350', '@spec {range0:-3 3 proof:poly result:x0}\n'
           'fn sameValue(x:i64)->i64{[if] x<0{return x;} return x;}\n', {})
    yield ('S324', '@[spec] {range0:0 255 range1:0 256 work:4 proof:exhaustive result:min(x0,x1)}\n'
           'fn small(x:i64,y:i64)->i64{if x<=y{return x;} return y;}\n',
           dict(reason='spec_budget', actual=65792, limit=65536))


def verify(report, models, hosted):
    head = {k:v for k, v in report.items() if k != 'exports'}
    assert head == HEADER and report['image'] is False, head
    assert len(report['exports']) == len(hosted['exports']) == len(models)
    for row, oracle, model in zip(report['exports'], hosted['exports'], models):
        symbol, bounds, formula_text, grid = model
        ranges = [dict(argument=i, min=a, max=b) for i, (a, b) in enumerate(bounds)]
        count = prod(grid) if grid else prod(b-a+1 for a, b in bounds)
        spec = dict(result=formula_text, cases=count, domain='inputRanges', evidence='decoded-x86-64')
        if grid:
            spec['grid'] = grid
        assert row['hex'] and bytes.fromhex(row['hex']).hex() == row['hex']
        assert oracle['symbol'] == symbol and oracle['spec'] == spec, oracle['symbol']
        assert row == dict(symbol=symbol, hex=oracle['hex'], spec=spec,
                           inputRanges=ranges, arithmetic='polynomial' if grid else 'exhaustive',
                           performance='unmeasured'), row


def main():
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    accepted = refused = unavailable = runs = 0
    with TemporaryDirectory() as path:
        folder = Path(path)
        src = folder/'integer.gy'
        def cli(*opts, ok=True, target=TARGET):
            nonlocal runs
            runs += 1
            p = invoke([cc, 'dev', *opts, '--target', target], folder, 0 if ok else 1)
            answer = json.loads(p.stdout)
            assert answer['ok'] is ok, answer
            return answer
        def proof(target):
            out = folder/f'p{runs}.json'
            cli('proof', src, '-o', out, target=target)
            return json.loads(out.read_bytes())
        for text, models in chain(examples(),p40_examples()):
            src.write_bytes(text.encode())
            for extra in ([], ['--export']):
                assert cli('check', *extra, src, '--json') == {'ok': True, 'certified': False, 'mode': 'development'}
            verify(proof(TARGET), models, proof('linux-x64'))
            accepted += 1
        for code, marked, detail in chain(rejected(),p40_rejected()):
            head, rest = marked.split('[')
            token, tail = rest.split(']')
            before = ('// 정수 검증\n'+head).encode()
            src.write_bytes(before+token.encode()+tail.encode())
            span = dict(start=len(before), end=len(before)+len(token.encode()))
            out = folder/f'fail{refused}.json'
            for opts in (['check', src, '--json'], ['check', '--export', src, '--json'],
                         ['proof', src, '-o', out]):
                why = cli(*opts, ok=False)
                assert why['code'] == code and why['span'] == span, (marked, why)
                assert why['offset'] == span['start'], why
                assert all(why['contractFailure'][k] == v for k, v in detail.items()), why
                assert not out.exists()
            refused += 1
        example = root/'examples/bare_scalar.gy'
        for verb in ('object', 'header', 'build'):
            out = folder/verb
            assert cli(verb, example, '-o', out, ok=False)['code'] == 'S362'
            assert not out.exists()
            unavailable += 1
        src.write_text(formula('nextValue', [(-3, 3)], 'add(x0,1)', 'x+1')[0], encoding='ascii')
        assert cli('check-many', example, src, '--json') == {'ok': True, 'certified': False, 'mode': 'development'}
        assert cli('check', src, '--json', '--fix-suggestions') == dict(ok=True, diagnostics=[])
    print(json.dumps(dict(passed=accepted+refused+unavailable+2, accepted=accepted,
                          expectedRejections=refused, unsupportedArtifacts=unavailable,
                          extraChecks=2, cliRuns=runs)))


if __name__ == '__main__':
    main()
