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
BIAS = (1 << 53) + 101
BOUNDS = ((-2, 1), (3, 5), (-5, -4), (0, 4))


def oracle(values):
    # Python integers, independent of both source spellings and of report data.
    a, *rest = values
    return BIAS + (a + 1)**2 - 1 + sum(k*v for k, v in enumerate(rest, 3))


def forms(order, alternate):
    """Physical slot i now represents the original variable order[i]."""
    names = [f'a{i}' for i in range(len(order))]
    terms = ['a0*a0+2*a0' if alternate else 'a0*(a0+2)']
    x = f'x{order.index(0)}'
    ref = f'mul({x},add({x},2))' if alternate else f'add(mul({x},{x}),mul(2,{x}))'
    for i, name in enumerate(names[1:], 1):
        terms.append(f'{i+2}*{name}')
        ref = f'add({ref},mul(x{order.index(i)},{i+2}))'
    terms.append(str(BIAS))
    if alternate:
        terms.reverse()
    return [names[i] for i in order], f'add({ref},{BIAS})', '+'.join(terms)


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
            self.call(compiler, 'dev', 'build', root/source, '-o', checker)
        self.proof_caps = exact(invoke([self.verify, 'capabilities', '--json'], work).stdout)
        self.io_caps = exact(invoke([self.recheck, 'capabilities', '--json'], work).stdout)
        assert self.io_caps['statementVersion'] == 1 and self.io_caps['maxInputs'] == 'statement'
        assert self.proof_caps['caseLimitRole'] == 'autoThreshold'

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
        error = self.call(self.cc, 'dev', 'proof', 'invalid.gy', '--target', target, '-o', path, status=1)
        assert not path.exists() and error['code'] == code, (target, src, error)
        for key, value in details.items():
            assert error['contractFailure'][key] == value, (target, src, error)

    def io(self, declaration, rows, status=0, reason=None, work=None):
        file = self.put('statement.json', declaration)
        (self.work/'rows.jsonl').write_bytes(rows)
        options = [] if work is None else ['--work', str(work)]
        return self.call(self.recheck, file, 'rows.jsonl', *options, status=status, reason=reason)

    def observations(self, source, ref, bounds, order, code, poly):
        stem = 'poly' if poly else 'full'
        (self.work/(stem+'.gy')).write_text(source+driver(bounds), encoding='ascii')
        exe = self.work / (stem + suffix)
        self.call(self.cc, 'dev', 'build', stem+'.gy', '-o', exe)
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
            verdict = self.io(claim, data)
            assert verdict == dict(ok=True, scope='scalar-io', symbol='metric',
                                   coverage=claim['coverage'], arity=len(order), cases=count)
        # A projection still consumes the entire input tuple. Drop its last
        # argument in one row to distinguish shape validation from evaluation.
        if len(order) >= 3:
            for claim, points in [(full, expected), (listed, reversed(expected))]:
                identity = dict(claim, result='x0')
                records = [[*p[:-1], p[0]] for p in points]
                rows = b''.join(json.dumps(p).encode('ascii') + b'\n' for p in records)
                reply = self.io(identity, rows)
                assert reply['arity'] == len(order) and reply['cases'] == count, reply
                self.counts['projectionsAccepted'] += 1
                first = records[0]
                truncated = json.dumps([*first[:-2], first[-1]]).encode('ascii')
                bad = self.io(identity, truncated + rows[rows.index(b'\n'):], 1, 'invalid_record')
                assert bad['recordIndex'] == 0, bad
                self.counts['truncatedRowsRefused'] += 1
            # Reject dimensions that disagree inside the statement itself.
            inconsistent = [*listed['inputs'][:-1], listed['inputs'][-1][:-1]]
            self.io(dict(listed, inputs=inconsistent, result='x0'), reverse, 1, 'invalid_statement')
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

    def companion(self, file, obj, report, verdict, version):
        # Construct the expected companion independently of the adapter.
        # A neighboring wire version must be refused even with exact digests.
        assert version in self.proof_caps['manifestVersions']
        fields = ('symbol', 'linkSymbol', 'arithmetic', 'inputRanges', 'spec')
        manifest = dict(schema='gyeol.scalar-proof', version=version,
                        exports=[{k: item[k] for k in fields} for item in report['exports']])
        for source, keys in [(report, ('format', 'abi', 'objectBytes')),
                             (verdict, ('proofSha256', 'objectSha256'))]:
            manifest.update((key, source[key]) for key in keys)
        args = [self.verify, file, '--object', obj, '--manifest']
        ok = self.call(*args, self.put('claim.json', manifest))
        assert ok['manifestCompared'] and ok['exports'] == verdict['exports'], ok
        manifest['version'] += 1 if version == 1 else -1
        self.call(*args, self.put('stale.json', manifest), status=2, reason='unsupported_version')
        self.counts['companionPairs'] += 1

    def evidence(self, target, source, bounds, ref, grid, version=None):
        stem = target + ('-poly-' if grid else '-full-') + str(self.counts['accepted'])
        filename = stem + '.gy'
        (self.work/filename).write_text(source, encoding='ascii')
        self.call(self.cc, 'dev', 'check', '--export', filename, '--json', '--target', target)

        def emit(mode):
            out = stem + '.' + mode
            self.call(self.cc, 'dev', mode, filename, '--target', target, '-o', out)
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
            if version is not None:
                self.companion(file, obj, report, verdict, version)
        # No proof format is a row statement, even with a readable rows file.
        self.call(self.recheck, file, self.put('sample.jsonl', [0, 0]), status=2, reason='unsupported_version')
        return code, report, obj

    def variant(self, order, alternate, reverse_ranges):
        n = len(order)
        bounds = [BOUNDS[i] if i < len(BOUNDS) else (i, i+1) for i in order]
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
                # Restoring the arithmetic alone cannot convert a sweep
                # into a grid. The original declaration binds the method.
                if n >= 4:
                    claim['arithmetic'] = 'polynomial'
                    widths = [3 if axis == 0 else 2 for axis in order]
                    claim['spec'].update(result=ref, grid=widths, cases=prod(widths))
                    if not poly:
                        self.call(self.verify, self.put('retagged.json', report), '--object', obj,
                                  status=1, reason='binding_mismatch')
                    widths[-1] += 1
                    self.call(self.verify, self.put('wrong-grid.json', report), '--object', obj,
                              status=1, reason='evidence_mismatch')

    def versions(self, target):
        # Exercise each integer signature transition and each floating ABI
        # profile with the same short nonempty schedule.
        for n, poly, version in [(3, False, 1), (4, False, 2), (4, True, 3),
                                 (5, True, 4), (7, True, 8)]:
            args = [f'a{i}' for i in range(n)]
            ref = f'x{n-1}'
            bounds = [(0, 1)] * n
            grid = [1] * (n-1) + [2] if poly else None
            source = unit(args, bounds, ref, args[-1], poly, reverse=True)
            self.evidence(target, source, bounds, ref, grid, version)
            self.reject(target, unit(args, bounds, f'x{n}', args[-1], poly), 'S357')
        if target == 'bare-x64':
            return
        bounds = [(0, 1)]
        for arg, result, body, ref, version in [
                ('i64', 'i64', 'f64_bits(f64_from_bits(a)+f64_from_bits(a))', 'f64add(x0,x0)', 5),
                ('f32', 'f32', 'a', 'x0', 6),
                ('f64', 'i64', 'f64_bits(a)', 'x0', 7)]:
            source = (f'@spec {{ range0:0 1 proof:exhaustive result:{ref} }}\n'
                      f'fn metric(a:{arg})->{result} {{ return {body}; }}\n')
            self.evidence(target, source, bounds, ref, None, version)

    def boundaries(self):
        hi = (1 << 63) - 1
        lo = -(1 << 63)
        # An identity costs two operations per tuple, so an explicit
        # two-unit quota admits workUnitSize rows.
        limit = self.proof_caps['workUnitSize']
        bounds = [(hi-limit+1, hi)]
        wider = [(hi-limit, hi)]

        def sweep(domain, units):
            return unit('a', domain, 'x0', 'a').replace('result:', f'work:{units} proof:exhaustive result:')

        for target in TARGETS:
            self.versions(target)
            # Full-width unused axes do not inflate a polynomial grid.
            whole = [(lo, hi)] * 3
            self.evidence(target, unit('abc', whole, 'x2', 'c', True), whole, 'x2', [1, 1, 2])
            # The v1/v3 wire transition is independent of local work policy.
            legacy = 1 << 16
            self.evidence(target, sweep(bounds, 2), bounds, 'x0', None,
                          version=1 if limit <= legacy else 3)
            _, report, obj = self.evidence(target, sweep(wider, 4), wider, 'x0', None,
                                           version=1 if limit+1 <= legacy else 3)
            if target != 'bare-x64':
                # Replay the valid larger object with a smaller local quota.
                err = self.call(self.verify, self.put('wider.json', report), '--object', obj,
                                '--work', '2', status=2, reason='spec_budget')
                assert (err['actual'], err['limit']) == (limit+1, limit)
                # The former oversized-range mutant now fits. It must still
                # fail the declaration checksum when the bounds are changed.
                report['exports'][0]['inputRanges'][0]['min'] += 1
                report['exports'][0]['spec']['cases'] -= 1
                self.call(self.verify, self.put('resized.json', report), '--object', obj,
                          status=1, reason='binding_mismatch')
            self.reject(target, sweep(wider, 2), 'S324',
                        reason='spec_budget', actual=limit+1, limit=limit)
            threshold = self.proof_caps['caseLimit']
            automatic = [(hi-threshold, hi)]
            self.evidence(target, unit('a', automatic, 'x0', 'a'), automatic, 'x0', [2])
            overflow = unit('a', bounds, 'add(x0,1)', 'a+1').replace('result:', 'proof:exhaustive result:')
            self.reject(target, overflow, 'S324', reason='spec_domain', inputs=[hi])
            self.reject(target, unit('a', [(lo, lo+1)], 'sub(x0,1)', 'a-1', True), 'S324',
                        reason='spec_path')
            self.reject(target, unit('', [(0, 1)], 'x0', '0'), 'S320')
            self.reject(target, unit('abcde', BOUNDS, 'x0', 'a'), 'S353')
            wrong_type = unit('abcde', [*BOUNDS, (0, 1)], 'x0', 'a').replace('e:i64', 'e:bool')
            self.reject(target, wrong_type, 'S350')

        # A scalar-io identity charges one input, one term and one result.
        # Keep a nonzero origin to expose rounding through floating-point JSON.
        limit = self.io_caps['workUnitSize']
        bounds = [(hi-limit+1, hi)]
        claim = dict(schema='gyeol.scalar-io', version=1, symbol='metric', coverage='exhaustive',
                     inputRanges=ranges(bounds), cases=limit, result='x0')
        rows = ''.join(f'[{x},{x}]\n' for x in range(bounds[0][0], hi+1)).encode('ascii')
        self.io(dict(claim, inputRanges=[]), rows, 1, 'invalid_statement')
        self.io(dict(claim, version=2), rows, 2, 'unsupported_version')
        assert self.io(claim, rows, work=3)['cases'] == limit
        self.call(self.verify, 'statement.json', status=2, reason='unsupported_version')
        extra = f'[{hi-limit},{hi-limit}]\n'.encode('ascii')
        wide = dict(claim, inputRanges=ranges([(hi-limit, hi)]), cases=limit+1)
        assert self.io(wide, extra+rows)['cases'] == limit+1
        err = self.io(wide, extra+rows, 2, 'spec_budget', work=3)
        assert (err['actual'], err['limit']) == (limit+1, limit)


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
    for n in range(1, len(BOUNDS)+1):
        for label, order, alternate, reverse_ranges in variations(n):
            gate.work = base / f'axes-{n}-{label}'
            gate.work.mkdir()
            gate.variant(order, alternate, reverse_ranges)
    # Put the quadratic input in a stack slot and vary the final column.
    gate.work = base / 'stack'
    gate.work.mkdir()
    gate.variant(tuple(reversed(range(7))), True, True)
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
