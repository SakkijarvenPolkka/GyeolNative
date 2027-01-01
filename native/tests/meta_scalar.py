"""Check equivalent scalar programs through the compiler and two native checkers.

Run from native/ with python -I -B -S tests/meta_scalar.py after bootstrap.
Only the host program runs. ELF and COFF each get an independent object replay.
"""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from itertools import product
import json
from math import prod
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix


TARGETS = ('linux-x64', 'windows-x64', 'bare-x64')
LIMIT = 1 << 16
BIAS = (1 << 53) + 101
BOUNDS = ((-2, 1), (3, 5), (-5, -4), (0, 4))


def oracle(values):
    # Python integers, independent of both source spellings and of report data.
    a, *rest = values
    return BIAS + (a + 1)**2 - 1 + sum(k*v for k, v in enumerate(rest, 3))


def forms(order, alternate):
    """Physical slot i now represents the original variable order[i]."""
    names = 'abcd'[:len(order)]
    terms = ['a*a+2*a' if alternate else 'a*(a+2)']
    x = f'x{order.index(0)}'
    ref = f'mul({x},add({x},2))' if alternate else f'add(mul({x},{x}),mul(2,{x}))'
    for i, name in enumerate(names[1:], 1):
        terms.append(f'{i+2}*{name}')
        ref = f'add({ref},mul(x{order.index(i)},{i+2}))'
    terms.append(str(BIAS))
    if alternate:
        terms.reverse()
    return ''.join(names[i] for i in order), f'add({ref},{BIAS})', '+'.join(terms)


def unit(args, bounds, ref, body, poly=False, reverse=False):
    ranges = [f'range{i}:{lo} {hi}' for i, (lo, hi) in enumerate(bounds)]
    if reverse:
        ranges.reverse()
    if poly:
        ranges.append('proof:poly')
    params = ','.join(f'{name}:i64' for name in args)
    return (f'@spec {{ {" ".join(ranges)} result:{ref} }}\n'
            f'fn metric({params})->i64 {{ return {body}; }}\n')


def driver(bounds):
    # Emit actual rows in x0-fastest order without embedding any answers.
    source = 'fn main()->unit {\n'
    for i in reversed(range(len(bounds))):
        lo, hi = bounds[i]
        source += f'for t{i} in 0..{hi-lo+1} {{ let p{i}=t{i}{lo:+d};\n'
    args = [f'p{i}' for i in range(len(bounds))]
    result = 'metric(' + ','.join(args) + ')'
    fields = ','.join(f'int_text({name})' for name in [*args, result])
    return source + f'print(str_join("","[",str_join(",",{fields}),"]"));\n' + '}'*(len(bounds)+1) + '\n'


def ranges(bounds):
    return [dict(argument=i, min=lo, max=hi) for i, (lo, hi) in enumerate(bounds)]


def exact(raw):
    def non_integer(token):
        raise AssertionError(f'expected exact integer, got {token}')
    return json.loads(raw, parse_float=non_integer, parse_constant=non_integer)


class Gate:
    def __init__(self, compiler, work):
        self.cc, self.work = compiler, work
        self.counts = Counter()
        self.verify = work / ('gyeol-verify' + suffix)
        self.recheck = work / ('gyeol-recheck' + suffix)
        for checker, source in [(self.verify, 'verify_scalar.gy'), (self.recheck, 'recheck_scalar.gy')]:
            self.call(compiler, 'build', root/source, '-o', checker)

    def call(self, program, *args, status=0, reason=None):
        p = invoke([program, *args], self.work, status)
        assert not p.stderr, (args, p.stderr)
        reply = exact(p.stdout)
        assert reply['ok'] is (status == 0), (args, reply)
        if program != self.cc:
            scope = 'scalar-io' if program == self.recheck else 'scalar-arithmetic'
            assert reply['scope'] == scope and reply.get('reason') == reason, (args, reply)
        self.counts['refused' if status else 'accepted'] += 1
        return reply

    def put(self, name, data):
        (self.work/name).write_text(json.dumps(data), encoding='ascii')
        return name

    def reject(self, target, src, code, **details):
        (self.work/'invalid.gy').write_text(src, encoding='ascii')
        path = self.work/'invalid.json'
        assert not path.exists()
        error = self.call(self.cc, 'proof', 'invalid.gy', '--target', target, '-o', path, status=1)
        assert not path.exists() and error['code'] == code, (target, src, error)
        for key, value in details.items():
            assert error['contractFailure'][key] == value, (target, src, error)

    def io(self, declaration, rows, status=0, reason=None):
        file = self.put('statement.json', declaration)
        (self.work/'rows.jsonl').write_bytes(rows)
        return self.call(self.recheck, file, 'rows.jsonl', status=status, reason=reason)

    def observations(self, source, ref, bounds, order, code, poly):
        stem = 'poly' if poly else 'full'
        (self.work/(stem+'.gy')).write_text(source+driver(bounds), encoding='ascii')
        exe = self.work / (stem + suffix)
        self.call(self.cc, 'build', stem+'.gy', '-o', exe)
        image = exe.read_bytes()
        assert code in image
        info = self.call(self.cc, 'inspect', stem+'.gy', '--symbols', '--json', '--target', host)
        assert info['target'] == host, info
        metric, = (fn for fn in info['functions'] if fn['name'] == 'metric')
        leaf = metric['machine']['leaf']
        start, end = leaf['start'], leaf['end']
        assert 0 <= start < end <= len(image) and image[start:end] == code, (source, leaf)
        self.put(stem+'-inspect.json', info)
        self.counts['namedExtents'] += 1
        raw = invoke([exe], self.work).stdout
        (self.work/(stem+'.jsonl')).write_bytes(raw)
        actual = [exact(line) for line in raw.splitlines()]
        expected = []
        for row in product(*(range(lo, hi+1) for lo, hi in reversed(bounds))):
            args = row[::-1]
            values = tuple(args[order.index(i)] for i in range(len(order)))
            expected.append([*args, oracle(values)])
        assert len(actual) == len(expected), (source, len(actual), len(expected))
        for index, (observed, wanted) in enumerate(zip(actual, expected)):
            assert observed == wanted and all(type(v) is int for v in observed), (source, index, observed, wanted)
        self.counts['hostRuns'] += 1
        self.counts['observedRows'] += len(actual)

        # v1 rows have no proof profile. Even polynomial source programs must
        # supply every row for exhaustive coverage or an explicit list.
        count = len(expected)
        common = dict(schema='gyeol.scalar-io', version=1, symbol='metric', result=ref, cases=count)
        full = dict(common, coverage='exhaustive', inputRanges=ranges(bounds))
        listed = dict(common, coverage='listed', inputs=[row[:-1] for row in reversed(expected)])
        reverse = b'\n'.join(reversed(raw.splitlines())) + b'\n'
        for claim, data in [(full, raw), (listed, reverse)]:
            if len(order) == 4:
                self.io(claim, data, 1, 'invalid_statement')
            else:
                verdict = self.io(claim, data)
                assert verdict == dict(ok=True, scope='scalar-io', symbol='metric',
                                       coverage=claim['coverage'], arity=len(order), cases=count)
        # Isolate the input limit from the formula vocabulary. The projection
        # uses only x0, even when the row has four input columns.
        if len(order) >= 3:
            for claim, points in [(full, expected), (listed, reversed(expected))]:
                identity = dict(claim, result='x0')
                rows = b''.join(json.dumps([*p[:-1], p[0]]).encode('ascii') + b'\n' for p in points)
                if len(order) == 4:
                    self.io(identity, rows, 1, 'invalid_statement')
                    self.counts['fourInputProjectionRefused'] += 1
                else:
                    reply = self.io(identity, rows)
                    assert reply['arity'] == 3 and reply['cases'] == count, reply
                    self.counts['threeInputProjectionAccepted'] += 1
        if len(order) <= 3:
            self.io(dict(full, coverage='polynomial'), raw, 2, 'unsupported_profile')
            # List a strictly smaller subset, in reverse order. Its final
            # counterexample uses the subset's index, not the grid's.
            selected = expected[::-2]
            lines = raw.splitlines()[::-2]
            assert 1 < len(selected) < count
            subset = dict(listed, cases=len(selected), inputs=[row[:-1] for row in selected])
            verdict = self.io(subset, b'\n'.join(lines))
            assert verdict == dict(ok=True, scope='scalar-io', symbol='metric',
                                   coverage='listed', arity=len(order), cases=len(selected))
            for claim, records, last in [(full, raw.splitlines(), expected[-1]), (subset, lines, selected[-1])]:
                *inputs, result = last
                broken = records[:-1] + [json.dumps([*inputs, result+1]).encode('ascii')]
                bad = self.io(claim, b'\n'.join(broken), 1, 'spec_mismatch')
                assert (bad['recordIndex'], bad['inputs'], bad['expected'], bad['actual']) == (
                    claim['cases']-1, inputs, result, result+1), bad
            self.counts['listedSubsetPairs'] += 1

    def evidence(self, target, source, bounds, ref, grid):
        stem = target + ('-poly' if grid else '-full')
        filename = stem + '.gy'
        (self.work/filename).write_text(source, encoding='ascii')
        self.call(self.cc, 'check', '--export', filename, '--json', '--target', target)

        def emit(mode):
            out = stem + '.' + mode
            self.call(self.cc, mode, filename, '--target', target, '-o', out)
            return out

        file = emit('proof')
        report = exact((self.work/file).read_bytes())
        item, = report['exports']
        count = prod(grid) if grid else prod(hi-lo+1 for lo, hi in bounds)
        method = 'polynomial' if grid else 'exhaustive'
        spec = dict(result=ref, cases=count, domain='inputRanges', evidence='decoded-x86-64')
        expected_export = dict(symbol='metric', cases=count, arithmetic=method)
        if grid:
            spec['grid'] = expected_export['grid'] = grid
        assert item['spec'] == spec and item['arithmetic'] == method, (source, item)
        assert item['symbol'] == 'metric'
        assert [{k: r[k] for k in ('argument', 'min', 'max')} for r in item['inputRanges']] == ranges(bounds)
        code = bytes.fromhex(item['hex'])
        assert code
        obj = None
        if target == 'bare-x64':
            assert report['format'] == 'gyeol-bare-arithmetic-v1'
            assert report['target'] == target and report['image'] is False
            assert report['scope'] == 'standalone-i64' and report['basis'] == 'checked-symbol'
            self.call(self.verify, file, status=2, reason='unsupported_profile')
            self.counts['bareReports'] += 1
        else:
            assert report['format'] == ('ELF64' if target == 'linux-x64' else 'COFF')
            obj = emit('object')
            raw = (self.work/obj).read_bytes()
            offset = item['offset']
            assert raw[offset:offset+len(code)] == code
            assert item['linkSymbol'].encode('ascii') in (self.work/emit('header')).read_bytes()
            verdict = self.call(self.verify, file, '--object', obj)
            assert verdict['objectCompared'] is True and verdict['manifestCompared'] is False
            assert verdict['objectSha256'] == sha256(raw).hexdigest(), verdict
            assert verdict['proofSha256'] == sha256((self.work/file).read_bytes()).hexdigest(), verdict
            assert verdict['exports'] == [expected_export], verdict
            self.counts['objectPairs'] += 1
        # No proof format is a row statement, even with a readable rows file.
        self.call(self.recheck, file, self.put('sample.jsonl', [0, 0]), status=2, reason='unsupported_version')
        return code, report, obj

    def variant(self, order, alternate, reverse_ranges):
        n = len(order)
        bounds = [BOUNDS[i] for i in order]
        args, ref, body = forms(order, alternate)
        original_code = {}
        # Vary the slowest slot. The first full slab of tuples still agrees.
        inputs = [lo for lo, hi in bounds]
        inputs[-1] += 1
        expected = oracle([inputs[order.index(i)] for i in range(n)])
        delta = f'({args[-1]}-({bounds[-1][0]}))'
        for poly in (False, True):
            source = unit(args, bounds, ref, body, poly, reverse_ranges)
            grid = [3 if axis == 0 else 2 for axis in order] if poly else None
            for target in TARGETS:
                if poly and n == 4:
                    self.reject(target, source, 'S357')
                    continue
                code, report, obj = self.evidence(target, source, bounds, ref, grid)
                if not poly:
                    original_code[target] = code
                else:
                    assert code == original_code[target], (target, source)
                if target == host:
                    self.observations(source, ref, bounds, order, code, poly)
                elif target == 'bare-x64':
                    assert code == original_code['linux-x64'], source
                self.reject(target, unit(args, bounds, ref, body+'+'+delta, poly, reverse_ranges), 'S324',
                            reason='spec_mismatch', inputs=inputs, expected=expected, actual=expected+1)
                if target == 'bare-x64':
                    continue
                claim, = report['exports']
                claim['spec']['result'] = f'add({ref},sub(x{n-1},{bounds[-1][0]}))'
                bad = self.call(self.verify, self.put('wrong.json', report), '--object', obj,
                                status=1, reason='spec_mismatch')
                assert (bad['inputs'], bad['expected'], bad['actual']) == (inputs, expected+1, expected), bad
                if n == 4:
                    claim['arithmetic'] = 'polynomial'
                    widths = [3 if axis == 0 else 2 for axis in order]
                    claim['spec'].update(result=ref, grid=widths, cases=prod(widths))
                    self.call(self.verify, self.put('poly4.json', report), '--object', obj,
                              status=2, reason='unsupported_profile')

    def boundaries(self):
        hi = (1 << 63) - 1
        lo = -(1 << 63)
        # A nonzero origin also exposes rounding through floating-point JSON.
        bounds = [(hi-LIMIT+1, hi)]
        unit_ok = unit('a', bounds, 'x0', 'a')
        too_many = [(hi-LIMIT, hi)]
        for target in TARGETS:
            # Identity on the full signed domain is provable with a two-point
            # grid. Neither of the first two arguments participates.
            whole = [(lo, hi)] * 3
            self.evidence(target, unit('abc', whole, 'x2', 'c', True), whole, 'x2', [1, 1, 2])
            _, report, obj = self.evidence(target, unit_ok, bounds, 'x0', None)
            if target != 'bare-x64':
                report['exports'][0]['inputRanges'][0]['min'] -= 1
                report['exports'][0]['spec']['cases'] = LIMIT + 1
                err = self.call(self.verify, self.put('wide.json', report), '--object',
                                obj, status=2, reason='spec_budget')
                assert (err['actual'], err['limit']) == (LIMIT+1, LIMIT)
            self.reject(target, unit('a', too_many, 'x0', 'a'), 'S324',
                        reason='spec_budget', actual=LIMIT+1, limit=LIMIT)
            self.reject(target, unit('a', bounds, 'add(x0,1)', 'a+1'), 'S324',
                        reason='spec_domain', inputs=[hi])
            self.reject(target, unit('a', [(lo, lo+1)], 'sub(x0,1)', 'a-1', True), 'S324',
                        reason='spec_path')
            self.reject(target, unit('', [(0, 1)], 'x0', '0'), 'S320')
            self.reject(target, unit('abcde', BOUNDS, 'x0', 'a'), 'S350')
        claim = dict(schema='gyeol.scalar-io', version=1, symbol='metric', coverage='exhaustive',
                     inputRanges=ranges(bounds), cases=LIMIT, result='x0')
        rows = ''.join(f'[{x},{x}]\n' for x in range(bounds[0][0], hi+1)).encode('ascii')
        assert self.io(claim, rows)['cases'] == LIMIT
        self.call(self.verify, 'statement.json', status=2, reason='unsupported_version')
        extra = f'[{hi-LIMIT},{hi-LIMIT}]\n'.encode('ascii')
        wide = dict(claim, inputRanges=ranges(too_many), cases=LIMIT+1)
        err = self.io(wide, extra+rows, 2, 'spec_budget')
        assert (err['actual'], err['limit']) == (LIMIT+1, LIMIT)


def variations(n):
    # Keep all original rotations, then vary one feature at a time.
    for turn in range(max(2, n)):
        order = tuple((i + turn) % n for i in range(n))
        yield str(turn), order, turn != 0, turn != 0
    if n >= 2:
        natural = tuple(range(n))
        yield 'expression', natural, True, False
        yield 'ranges', natural, False, True
        yield 'swap', (1, 0, *range(2, n)), False, False


def test(compiler, base):
    gate = Gate(compiler, base)
    for n in range(1, 5):
        for label, order, alternate, reverse_ranges in variations(n):
            gate.work = base / f'axes-{n}-{label}'
            gate.work.mkdir()
            gate.variant(order, alternate, reverse_ranges)
    gate.work = base / 'edges'
    gate.work.mkdir()
    gate.boundaries()
    return dict(host=host, passed=sum(gate.counts[k] for k in ('accepted', 'refused', 'hostRuns')),
                **gate.counts)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('enable assertions')
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--out', type=Path, help='Save inputs and outputs in a new directory')
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    if args.out:
        folder = args.out.resolve()
        folder.mkdir()
        result = test(compiler, folder)
    else:
        with TemporaryDirectory() as folder:
            result = test(compiler, Path(folder))
    print(json.dumps(result, sort_keys=True))
