"""Public CLI regression for issue 12 on the current native-next scalar profiles."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, dev_command

TARGETS = ('linux-x64', 'windows-x64')
WRITERS = ('build', 'object', 'header', 'proof')
MODES = ('check', 'export', 'fix', 'many', 'inspect', *WRITERS)
MACHINE = '@machine_contract { target: x86_64 max_bytes: 64 }\n'
ADD4 = ('fn add4(a:i64, b:i64, c:i64, d:i64)->i64 {\n'
        '    return a + b + c + d;\n}\n')
RANGES = 'range0: 0 1 range1: 0 1 range2: 0 1'
THREE = '@spec { ' + RANGES + ' result: add(add(x0,x1),x2) }\n'
FOUR = '@spec { ' + RANGES + ' range3: 0 1 result: add(add(x0,x1),add(x2,x3)) }\n'
LIMIT = 'at most six scalar parameters'


class Suite:
    def __init__(self, compiler, work):
        self.compiler = compiler
        self.work = work
        self.counts = Counter()
        self.other = work / 'first.gy'
        self.other.write_bytes(b'fn unrelated(n:i64)->i64{return n;}\n')

    def run(self, source, target, mode, error=None):
        unit = self.work / 'add4.gy'
        unit.write_bytes(source.encode())
        out = self.work / (str(sum(self.counts.values())) + ('.exe' if target == 'windows-x64' else '.out'))
        if mode in WRITERS:
            args = [mode, unit, '-o', out]
        elif mode == 'many':
            args = ['check-many', self.other, unit, '--json']
        elif mode == 'inspect':
            args = ['inspect', unit, '--symbols', '--json']
        else:
            args = ['check', *(['--export'] if mode == 'export' else []), unit, '--json']
            if mode == 'fix':
                args.append('--fix-suggestions')
        proc = invoke(dev_command(self.compiler, *args, '--target', target), self.work, int(bool(error)))
        reply = json.loads(proc.stdout)
        assert unit.read_bytes() == source.encode() and reply['ok'] is (not error), reply
        assert out.exists() == (mode in WRITERS and not error), (mode, reply)
        if error:
            if mode == 'fix':
                assert reply['complete'] is False and reply['limitReached'] is False, reply
                reply, = reply['diagnostics']
            if mode == 'many':
                assert reply['fileIndex'] == 2, reply
            assert reply['ok'] is False and reply['code'] == error, reply
            self.counts['refusedWithoutArtifact' if mode in WRITERS else 'refused'] += 1
        else:
            self.counts['accepted'] += 1
        return reply, out

    def reject(self, source, target, code, token, modes=('check',), *, origin=None, detail=None):
        raw = source.encode()
        start = raw.index(token.encode())
        end = start + len(token.split(':')[0].encode())
        lines = raw[:start].removeprefix(b'\xef\xbb\xbf').split(b'\n')
        for mode in modes:
            doc, _ = self.run(source, target, mode, code)
            assert doc['span'] == dict(start=start, end=end) and doc['offset'] == start, doc
            assert (doc['line'], doc['column']) == (len(lines), len(lines[-1])+1), doc
            assert doc.get('origin') == origin and 'contractFailure' not in doc, doc
            message, hint = doc['message'], doc.get('hint', '')
            if detail:
                expected, action = detail
                assert expected in message and action in hint, doc
                assert not any(word in (message + hint).lower() for word in ('branch', 'kernel', 'invalid term')), doc
            assert LIMIT not in message + hint, doc

    def published_limits(self):
        def cli(*args):
            result = invoke(dev_command(self.compiler, *args), self.work)
            self.counts['reference'] += 1
            return result.stdout

        for code in ('S320', 'S350', 'S357'):
            doc = json.loads(cli('explain', code))
            assert doc['code'] == code and 'one or more scalar parameters' in doc['message'], doc
        assert 'Count from range0' in json.loads(cli('explain', 'S353'))['message']
        spec = json.loads(cli('spec', '--json'))
        machine = json.loads(cli('capabilities', '--json'))['machine']
        assert machine == spec['machine'] and 'function signature' in machine['scalarSpec']
        lines = spec['grammar'] + spec['exportGrammar']
        guide = cli('context', '--budget', '1000000').decode()
        assert all(line in guide for line in lines)
        rules = dict(line.split(' = ', 1) for line in lines)
        assert 'scalarParam,{",",scalarParam}' in rules['scalarExport']
        assert 'scalarRange,{scalarRange}' in rules['scalarSpec']
        assert '"range",digits' in rules['scalarRange']
        assert '["nmh",":","data"]' in rules['scalarSpec']
        assert machine['scalarChecks']['portableInputs'] == 'signature'
        assert 'inputRange' in rules['scalarField']
        assert '"auto"' in rules['scalarSpec'] and '"poly"' in rules['scalarSpec']
        assert '"range",digits' in rules['inputRange']
        assert '"x",digits' in rules['scalarFormula']
        assert '"x3"' in rules['formula']

    def signatures(self, target):
        one = '@spec { range0: 0 1 result: x0 }\n'
        fn = 'fn same(a:i64)->i64 {return a;}\n'
        for declaration in (one, MACHINE, one + MACHINE):
            self.reject(declaration + 'fn same()->i64{return 0;}', target, 'S320', ')',
                        ('check', 'proof'), detail=('at least one scalar', 'a:i64'))
            for ty in ('bool', 'u32', 'i32'):
                modes = MODES if ty == 'bool' else ('check', 'proof')
                self.reject(declaration + fn.replace(':i64', ':' + ty), target, 'S350', ty, modes,
                            detail=('parameter must have type i64', 'name:i64'))
                self.reject(declaration + fn.replace('->i64', '->' + ty), target, 'S324', ty, modes,
                            detail=('must return i64', '->i64'))
            # A mixed signature is legal, but a wrong result still points
            # to the expression. No implicit integer/float coercion.
            for ty in ('f32', 'f64'):
                for mark in (':', '->'):
                    bad = fn.replace(mark+'i64', mark+ty)
                    for mode in ('check', 'proof'):
                        error, _ = self.run(declaration + bad, target, mode, 'S305')
                        assert error['offset'] == (declaration + bad).index('a;'), error
                        assert {error['expected'], error['actual']} == {ty, 'i64'}, error
            self.reject(declaration + fn.replace(':i64', ':unknown'), target, 'S202', 'unknown',
                        detail=('Unknown type', 'name:i64'))
        self.reject(THREE + 'fn add3(a:i64,b:bool,c:i64)->i64{return a+c;}', target, 'S350', 'bool',
                    ('check', 'proof'), detail=('parameter must have type i64', 'name:i64'))
        self.reject(MACHINE + fn.replace('->i64', '->unit'), target, 'S202', 'unit',
                    detail=('Unknown type', '->i64'))

        # A valid position can exceed the current signature.
        for x in ('x1', 'x2'):
            formula = one.replace('x0', f'add(x0,mul({x},1))')
            self.reject(formula + fn, target, 'S357', x, MODES, detail=('no matching parameter', 'from x0'))
        for x in ('x', 'x00', 'x03'):
            self.reject(one.replace('x0', x) + fn, target, 'S357', x,
                        detail=('Malformed scalar input', 'starting at x0'))
        for field in ('range1', 'range2'):
            key = field + ': 0 1'
            for tag in (one.replace('result:', key + ' result:'), MACHINE.replace(' }', ' ' + key + ' }')):
                self.reject(tag + fn, target, 'S353', field, ('check', 'proof'),
                            detail=('no matching scalar parameter', 'range0'))
        for bad in ('range01', 'rangeFoo'):
            self.reject(one.replace('range0', bad) + fn, target, 'S353', bad,
                        detail=('Malformed input range', 'range0'))
            self.reject(MACHINE.replace(' }', ' ' + bad + ': 0 1 }') + fn, target, 'S323', bad,
                        detail=('Malformed input range', 'range0'))
        for declaration in (one, MACHINE.replace(' }', ' range0: 0 1 }')):
            for text, token, message, hint in (
                    ('range0: 0 1 range0: 0 2', 'range0: 0 2', 'declared twice', 'one rangeN'),
                    ('range0 0 1', 'range0', 'missing its colon', 'rangeN:'),
                    ('range0: 2 1', 'range0', 'lower bound exceeds', 'LOW <= HIGH'),
                    ('range0: 0 bad', 'bad', 'two integer bounds', 'integer literals')):
                self.reject(declaration.replace('range0: 0 1', text) + fn, target, 'S353', token,
                            ('check', 'proof'), detail=(message, hint))
        self.reject(one + MACHINE.replace(' }', ' range0: 0 2 }') + fn, target, 'S353', 'range0: 0 2',
                    detail=('already owns', 'once in @spec'))
        self.reject(one.replace('range0: 0 1 ', '') + fn, target, 'S353', 'a:i64',
                    detail=('no @spec range', 'before result'))

    def admitted_four(self, target, source, expression, expected, axes, cases):
        files = {}
        for mode in ('check', 'export', 'object', 'header', 'proof'):
            _, files[mode] = self.run(source, target, mode)
        row, = json.loads(files['proof'].read_bytes())['exports']
        assert len(row['inputRanges']) == axes, row
        if cases is None:
            assert row['arithmetic'] == 'unverified' and 'spec' not in row, row
        else:
            assert row['arithmetic'] == 'exhaustive' and row['spec']['cases'] == cases, row
        code, offset = bytes.fromhex(row['hex']), row['offset']
        assert code and files['object'].read_bytes()[offset:offset+len(code)] == code
        assert row['symbol'].encode() in files['header'].read_bytes()
        _, exe = self.run(source + '\nfn main()->i64{return ' + expression + ';}\n', target, 'build')
        assert code in exe.read_bytes()
        if target == host:
            assert int(invoke([exe], self.work).stdout) == expected
            self.counts['executed'] += 1

    def current_limit(self, target):
        # A and B now fit. C still lacks the fourth range.
        self.admitted_four(target, MACHINE + ADD4, 'add4(1,2,3,4)', 10, 0, None)
        self.admitted_four(target, FOUR + ADD4, 'add4(0,1,1,0)', 2, 4, 16)
        self.admitted_four(target, FOUR + MACHINE + ADD4, 'add4(0,1,1,0)', 2, 4, 16)
        ranges = RANGES + ' range3: 0 1'
        limits = MACHINE.replace(' }', ' ' + ranges + ' }')
        self.admitted_four(target, limits + ADD4, 'add4(0,1,1,0)', 2, 4, None)
        for suffix in ('', MACHINE):
            self.reject(THREE + suffix + ADD4, target, 'S353', 'd:i64', MODES,
                        detail=('no @spec range', 'before result'))
        self.reject(FOUR + ADD4.replace('d:i64', 'd:bool'), target, 'S350', 'bool', MODES,
                    detail=('parameter must have type i64', 'name:i64'))
        self.reject(MACHINE + ADD4.replace('d:i64', 'd:bool'), target, 'S350', 'bool', MODES,
                    detail=('parameter must have type i64', 'name:i64'))
        grid = ('@spec { range0:0 6 range1:0 6 range2:0 6 range3:0 6 '
                'result:mul(add(max(sub(x0,x2),sub(x2,x0)),max(sub(x1,x3),sub(x3,x1))),40) }\n'
                'fn pop_delay(x:i64,y:i64,ox:i64,oy:i64)->i64 {'
                'return (max(x-ox,ox-x)+max(y-oy,oy-y))*40;}')
        self.admitted_four(target, grid, 'pop_delay(0,0,6,6)', 480, 4, 2401)
        boundary = FOUR.replace('0 1', '0 15')
        self.admitted_four(target, boundary + ADD4, 'add4(0,1,2,3)', 6, 4, 65536)
        too_wide = boundary.replace('range3: 0 15', 'range3: 0 16')
        for method in ('', 'proof:auto ', 'proof:poly '):
            _, proof = self.run(too_wide.replace('result:', method+'result:') + ADD4,
                                target, 'proof')
            row, = json.loads(proof.read_bytes())['exports']
            assert row['arithmetic'] == 'polynomial' and row['spec']['grid'] == [2]*4
            self.reject(THREE.replace('result:', method+'result:') + ADD4,
                        target, 'S353', 'd:i64', ('check', 'proof'),
                        detail=('no @spec range', 'before result'))
        wrong, _ = self.run(FOUR + ADD4.replace('+ d;', '+ d + 1;'), target, 'proof', 'S324')
        failure = wrong['contractFailure']
        assert failure['reason'] == 'spec_mismatch' and failure['inputs'] == [0,0,0,0], failure
        assert (failure['expected'], failure['actual']) == (0, 1), failure

    def errors(self, target):
        self.current_limit(target)
        self.signatures(target)
        seven = ADD4.replace('d:i64', 'd:i64, e:i64, f:i64, extra:i64')
        complete = FOUR.replace('result:', 'range4:0 1 range5:0 1 range6:0 1 result:')
        for declaration in (MACHINE, complete, complete + MACHINE):
            for mode in MODES:
                source = declaration + seven
                if mode == 'build':
                    source += 'fn main()->i64{return add4(1,0,1,1,0,1,0);}'
                self.run(source, target, mode)
            self.reject(declaration + seven.replace('extra:i64', 'extra:u32'), target, 'S350', 'u32', MODES,
                        detail=('parameter must have type i64', 'name:i64'))
        three = 'fn add3(a:i64,b:i64,c:i64)->i64{return a+b+c;}\n'
        four_ranges = RANGES + ' range3: 0 1'
        for declaration in (MACHINE.replace(' }', ' ' + four_ranges + ' }'), THREE.replace(RANGES, four_ranges)):
            self.reject(declaration + three, target, 'S353', 'range3', ('check', 'proof'),
                        detail=('no matching scalar parameter', 'range0'))
        self.reject(THREE.replace('x2)', 'x3)') + three, target, 'S357', 'x3', MODES,
                    detail=('no matching parameter', 'from x0'))
        self.run(MACHINE.replace(' }', ' range6:0 1 }') + seven, target, 'proof')
        self.reject(MACHINE.replace(' }', ' range7:0 1 }') + seven, target, 'S353', 'range7',
                    detail=('no matching scalar parameter', 'range0'))
        self.reject(THREE.replace(RANGES, four_ranges + ' range6:0 1') + seven, target, 'S353', 'e:i64',
                    detail=('no @spec range', 'range4:'))
        for x in ('x6', 'x7', 'x123456789012345678901'):
            self.reject(THREE.replace('x2)', x + ')') + three, target, 'S357', x)
        for x in ('x03', 'x3plus', 'x6(x1,x2)', 'x3_'):
            self.reject(THREE.replace('x2)', x + ')') + three, target, 'S357', x.split('(')[0])
        self.reject(FOUR.replace('range0: 0 1', 'range0: 1 0') + ADD4, target, 'S353', 'range0')
        self.reject(THREE.replace(' range1: 0 1', '') + three, target, 'S353', 'b:i64',
                    detail=('no @spec range', 'before result'))
        self.reject(THREE.replace('x2)', 'bogus)') + ADD4, target, 'S357', 'bogus')
        # Match the actual token in a different physical input after a UTF-8 map and CRLF.
        body = ('// 결 · 산술\n' + MACHINE + seven.replace('extra:i64', 'extra:u32')).replace('\n', '\r\n')
        pos = body.encode().index(b'u32')
        mapped = f'\ufeff//%gy1 1\r\n//% {pos} {pos+3} 17 407 416\r\n' + body
        self.reject(mapped, target, 'S350', 'u32', ('many', 'fix'), origin=dict(file=17, start=407, end=416))

    def positive(self, target):
        plain = ADD4 + '\nfn main()->i64 { return add4(1,2,3,4); }\n'
        self.run(plain, target, 'check')
        _, exe = self.run(plain, target, 'build')
        if target == host:
            assert invoke([exe], self.work).stdout.strip() == b'10'
            self.counts['executed'] += 1
        for n, ref in enumerate(('x0', 'add(x0,x1)', 'add(add(x0,x1),x2)'), 1):
            fields = ' '.join(f'range{i}: 0 3' for i in range(n))
            spec = '@spec { ' + fields + ' result: ' + ref + ' }\n'
            limits = MACHINE.replace(' }', ' ' + fields + ' }')
            names = 'abc'[:n]
            args = ','.join(p + ':i64' for p in names)
            values = ','.join('123'[:n])
            fn = (f'fn sum{n}({args})->i64 {{return {"+".join(names)};}}\n'
                  f'fn main()->i64 {{return sum{n}({values});}}\n')
            for annotation in (spec, limits, spec + MACHINE):
                files = {}
                for mode in ('check', 'export', *WRITERS):
                    _, files[mode] = self.run(annotation + fn, target, mode)
                row, = json.loads(files['proof'].read_bytes())['exports']
                assert row['symbol'] == f'sum{n}' and len(row['inputRanges']) == n, row
                if annotation == limits:
                    assert row['arithmetic'] == 'unverified' and 'spec' not in row, row
                else:
                    assert row['spec']['cases'] == 4**n and row['spec']['result'] == ref, row
                code, offset = bytes.fromhex(row['hex']), row['offset']
                assert code and files['object'].read_bytes()[offset:offset+len(code)] == code
                assert code in files['build'].read_bytes() and f'sum{n}'.encode() in files['header'].read_bytes()
                if target == host:
                    assert int(invoke([files['build']], self.work).stdout) == sum(range(1, n+1))
                    self.counts['executed'] += 1
        wrong = THREE + 'fn add3(a:i64,b:i64,c:i64)->i64{return a+b+c+1;}'
        doc, _ = self.run(wrong, target, 'proof', 'S324')
        bad = doc['contractFailure']
        assert (bad['reason'], bad['inputs'], bad['expected'], bad['actual']) == ('spec_mismatch', [0,0,0], 0, 1)
        wide = '@spec {range0:0 65536 result:x0}\nfn same(x:i64)->i64{return x;}'
        _, proof = self.run(wide, target, 'proof')
        row, = json.loads(proof.read_bytes())['exports']
        assert row['arithmetic'] == 'polynomial' and row['spec']['grid'] == [2]
        bounded = wide.replace('result:', 'work:2 proof:exhaustive result:')
        doc, _ = self.run(bounded, target, 'proof', 'S324')
        bad = doc['contractFailure']
        assert (bad['reason'], bad['actual'], bad['limit']) == ('spec_budget', 65537, 65536), doc


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('tests require assertions')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    args = parser.parse_args()
    with TemporaryDirectory(prefix='gyeol-arity-') as tmp:
        suite = Suite(args.compiler.resolve(strict=True), Path(tmp))
        for target in TARGETS:
            suite.positive(target)
            suite.errors(target)
        suite.published_limits()
        print(json.dumps(dict(passed=sum(suite.counts.values()), host=host, **suite.counts)))
