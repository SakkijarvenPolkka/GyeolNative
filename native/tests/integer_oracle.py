"""Independent integer oracles for the hosted typed operations."""
from itertools import product
import json
import operator
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, host, invoke, root


OPS = {'add': operator.add, 'sub': operator.sub, 'and': operator.and_, 'or': operator.or_}
NAMES = ('a', 'b', 'sum', 'diff')
WORDS = (-(1 << 63), -(1 << 32)-1, -1, 0, 1, 2, (1 << 32)+1,
         0x5555555555555555, (1 << 63)-1)
SELECTIONS = tuple(product(OPS, range(4), range(4)))


def signed(n):
    return (n & ((1 << 63)-1)) - (n & (1 << 63))


def inputs():
    yield from product(WORDS, repeat=2)
    yield from ((7, 3), (0, 0), (-1, -1), (-(1 << 63), -1), ((1 << 63)-1, 1),
                (-1, 1 << 32), ((1 << 32)-1, 1), (0x123456789abcdef, -0x1122334455667788))
    for bit in range(64):
        yield signed(1 << bit), (1 << bit)-1


def program():
    lines = ['\ufeff// 결 · 정수 연산', 'distinct Count = i64;',
             'fn tag(n:i64,x:i64)->i64 {print(n);return x;}',
             'fn main(a:i64,b:i64)->unit {',
             'let sum=a+b;let diff=a-b;',
             'print(i64.sub(tag(101,a),i64.sub(tag(102,b),tag(103,a))));',
             'print(i64.add(i64(Count(a)),b));']
    for op, i, j in SELECTIONS:
        lines.append(f'print(i64.{op}({NAMES[i]},{NAMES[j]}));')
    lines.extend(['print(a);print(b);', '}'])
    return '\r\n'.join(lines)


def expected(a, b):
    values = a, b, signed(a+b), signed(a-b)
    yield from (101, 102, 103, signed(2*a-b), values[2])
    for op, i, j in SELECTIONS:
        yield signed(OPS[op](values[i], values[j]))
    yield from (a, b)


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def verify(work):
    build = ModuleBuilder(work, require)
    src = program()
    targets = ('windows-x64', 'linux-x64')
    for target in targets:
        build(src, 'check', target=target)
        exe = build(src, target=target)
        if target == host:
            local = exe

    def errors(app, x, y):
        lines = invoke([app, str(x), str(y)], work).stdout.splitlines()
        wanted = list(expected(x, y))
        require(len(lines) == len(wanted), (x, y, lines, wanted))
        return [(i, w, int(line)) for i, (w, line) in enumerate(zip(wanted, lines)) if int(line) != w]

    # A skipped operand is still checked for purity. A bare type is syntax.
    rejections = 0
    for expr, code in (('i64.add(1,2) == 3', 'S381'), ('true || i64.sub(2,1) == 1', 'S381'),
                       ('i64(Count(1)) == 1', 'S381'), ('i64', 'S204')):
        unit = f'distinct Count = i64; static_assert({expr}); fn main()->unit {{}}'
        start = unit.index('i64', unit.index('static_assert'))
        for verb in ('check', 'build'):
            info = build(unit, verb, code)
            require(info['span'] == dict(start=start, end=start+3), info)
            rejections += 1

    pairs = list(dict.fromkeys(inputs()))
    for x, y in pairs:
        diff = errors(local, x, y)
        require(not diff, (x, y, diff))
    # Different operations on these two inputs have distinct results.
    for op, replacement in zip(OPS, ('sub', 'and', 'or', 'add')):
        original = f'i64.{op}(a,b)'
        require(src.count(original) == 1, op)
        other = build(src.replace(original, f'i64.{replacement}(a,b)'))
        diff = errors(other, 7, 3)
        index = 5 + SELECTIONS.index((op, 0, 1))
        require(diff == [(index, OPS[op](7, 3), OPS[replacement](7, 3))], (op, diff))
    return dict(host=host, passed=len(pairs)+len(OPS)+rejections, purityChecks=rejections, pairs=len(pairs), mutants=len(OPS),
                typedResults=len(SELECTIONS)*len(pairs), targets=targets)


if __name__ == '__main__':
    with TemporaryDirectory(dir=root/'build', prefix='integer-oracle-') as folder:
        print(json.dumps(verify(Path(folder))))
