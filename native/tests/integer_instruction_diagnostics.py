"""Check typed instruction diagnostics and the two signed arithmetic rules."""
import argparse
from functools import partial
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root

TARGETS = ('linux-x64', 'windows-x64')
OUTPUTS = ('build', 'object', 'header', 'proof')
LOW, HIGH = -(1 << 63), (1 << 63) - 1


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def span(text, focus):
    start = text.encode().index(focus.encode())
    return dict(start=start, end=start+len(focus.encode()))


def depth_limits(build, work):
    # All these forms share the argument parser. Extra recursive frames
    # formerly caused a generic S501 even below the expression depth limit.
    cases = [('array_find([0,1],', ')', 0, '[')]
    for name, left, right in (
        ('min', 0, 0), ('max', 1, 1),
        ('i64.add', 64, 64), ('i64.sub', -64, 0),
        ('i64.and', 0, 0), ('i64.or', 1, 1),
    ):
        cases.append((name+'(', ',1)', left, '0'))
        cases.append((name+'(1,', ')', right, '1'))
    for opening, closing, expected, first in cases:
        head = 'fn main()->i64{return '
        good = head + opening*64 + '0' + closing*64 + ';}'
        build(good, 'check')
        assert int(invoke([build(good)], work).stdout) == expected, opening
        bad = head + opening*65 + '0' + closing*65 + ';}'
        at = len(head) + 64*len(opening) + opening.index('(') + 1
        assert bad[at] == first
        for verb in ('check', 'build'):
            err = build(bad, verb, 'S402')
            assert err['span'] == dict(start=at, end=at+1), err
    return len(cases)


def test(work, compiler):
    builder = ModuleBuilder(work, require)
    build = partial(builder, compiler=compiler)
    unit = work/'unit.gy'
    extra = 0

    def check(*flags):
        nonlocal extra
        extra += 1
        return json.loads(invoke([compiler, 'dev', 'check', *flags], work, 1).stdout)

    # Ensure an export is available so every writer checks the ordinary
    # caller. The recovery path must neither lose nor invent a later error.
    lead = ('\ufeff// 결 🌱\r\n@spec { range0:0 3 result:x0 }\r\n'
            'fn ident(x:i64)->i64 {return x;}\r\nfn main()->i64 {\r\n')
    tail = 'let t=i64.sub(3,false); return ident(2);}'
    for op in ('add', 'sub', 'and', 'or', 'unknown'):
        bad = lead + f'i64 . {op}(1,2);\r\n' + tail
        code = 'S361' if op == 'unknown' else 'S317'
        first = build(bad, 'check', code)
        assert first['span'] == span(bad, op) and first['offset'] == first['span']['start'], first
        assert (first['line'], first['column']) == (5, 7), first
        assert ('i64.add' if op == 'unknown' else 'discard') in first['hint'], first
        batch = check(unit, '--json', '--fix-suggestions')
        one, two = batch['diagnostics']
        assert one == first and not batch['complete'], batch
        assert (two['code'], two['symbol'], two['argIndex']) == ('S305', 'sub', 2), two
        assert (two['expected'], two['actual'], two['span']) == ('i64', 'bool', span(bad, 'false')), two
        for target in TARGETS:
            assert check('--export', unit, '--json', '--target', target) == first
            for verb in OUTPUTS:
                assert build(bad, verb, code, target) == first
        if op != 'unknown':
            fixed = lead + f'_ = i64.{op}(1,2); return ident(2);}}'
            assert invoke([build(fixed)], work).stdout.strip() == b'2'

    # A semicolon inside an unfinished call is not a recovery boundary.
    unit.write_bytes((lead + 'i64.add(1,2; ' + tail).encode())
    batch = check(unit, '--json', '--fix-suggestions')
    assert len(batch['diagnostics']) == 1 and not batch['complete'], batch

    # Valid i64 literals at the signed boundaries can wrap at runtime.
    # The mathematical reference in an exhaustive @spec cannot overflow.
    for op, end, wrapped in (('add', HIGH, LOW), ('sub', LOW, HIGH)):
        body = f'fn calc(x:i64)->i64 {{return i64.{op}(x,1);}}\n'
        main = 'fn main(x:i64)->i64 {return calc(x);}'
        program = build(body + main)
        assert int(invoke([program, str(end)], work).stdout) == wrapped
        base = f'@spec {{range0:{end} {end} result:{op}(x0,1)}}\n'
        for target in TARGETS:
            for verb in ('check', *OUTPUTS):
                err = build(base + body + main, verb, 'S324', target)
                fail = err['contractFailure']
                assert fail['reason'] == 'spec_domain' and fail['inputs'] == [end], err
                assert err['span'] == span(base, 'spec'), err

    for literal in (str(LOW-1), str(HIGH+1), '-0x8000000000000001', '0x8000000000000000'):
        source = lead + f'return i64.or(0,{literal});}}'
        for verb in ('check', *OUTPUTS):
            err = build(source, verb, 'S104')
            assert err['span'] == span(source, literal.lstrip('-')), err
    depths = depth_limits(build, work)
    return dict(host=host, passed=builder.serial+extra, compilerRuns=builder.serial+extra, repairedExecutions=4,
                depth64Executions=depths, depth65Refusals=2*depths,
                signedWraps=2, rejectedReferenceOverflows=20, rejectedLiterals=20)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    options = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    with TemporaryDirectory(dir=root/'build', prefix='integer-diagnostics-') as folder:
        print(json.dumps(test(Path(folder), options.compiler.resolve(strict=True))))
