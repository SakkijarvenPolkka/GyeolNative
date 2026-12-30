"""Regression for checked quotient/remainder sharing across plain word moves."""
from pathlib import Path
from tempfile import TemporaryDirectory
from random import Random
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, root, host, invoke, suffix

compiler = Path(sys.argv[1]).resolve(strict=True) if len(sys.argv) > 1 else cc
checks = 0
serial = 0
minimum = -(1 << 63)
maximum = (1 << 63) - 1


def check(ok, detail):
    global checks
    assert ok, detail
    checks += 1


def bounded(value):
    return (value - minimum) % (1 << 64) + minimum


def arithmetic(a, b):
    q = abs(a) // abs(b)
    if (a < 0) != (b < 0):
        q = -q
    return bounded(q), a-q*b


def build(source, pairs):
    global serial
    serial += 1
    src = work/f'p{serial}.gy'
    exe = src.with_suffix(suffix)
    src.write_bytes(source.encode())
    invoke([compiler, 'build', src, '-o', exe], work)
    if pairs:
        info = json.loads(invoke([compiler, 'inspect', src, '--symbols'], work).stdout)
        main = next(f for f in info['functions'] if f['name']=='main')['machine']
        check(main['ir']['scheduledLoops'] == 1 and main['ir']['constantDivisions'] == 0, main)
        bounds = main['body']
        code = exe.read_bytes()[bounds['start']:bounds['end']]
        # CQO followed by IDIV R10 in this emitter. The numerical oracle
        # below checks both results independently of this structural count.
        check(code.count(bytes.fromhex('489949f7fa')) == pairs, code.hex())
    return exe


def execute(exe, args, expected):
    p = invoke([exe, *map(str, args)], work)
    actual = list(map(int, p.stdout.splitlines()))
    check(actual == expected, (args, actual, expected))


def trap(exe, args, source, operator):
    p = invoke([exe, *map(str, args)], work, 2)
    pos = source.index(operator)
    line = source[:pos].count('\n')+1
    column = pos - source.rfind('\n', 0, pos)
    check(not p.stdout and p.stderr.startswith(f'R001 {line}:{column} '.encode()), (args, p.stderr))


with TemporaryDirectory(dir=root/'build', prefix='div-pairs-') as folder:
    work = Path(folder)
    rng = Random(4319)
    values = [minimum, minimum+1, -4294967297, -5, -1, 0, 1, 2, maximum]
    cases = [(a, b) for a in values for b in values if b]
    cases.extend((rng.randint(minimum, maximum), rng.randint(minimum, maximum) or 1)
                 for _ in range(24))
    for left, right in [('/', '%'), ('%', '/')]:
        source = f"""fn main(a:i64,b:i64,n:i64)->unit {{
    var first=0;
    var second=0;
    for i in 0..n {{
        let u=a {left} b;
        let v=a {right} b;
        first=first+u; second=second+v;
    }}
    print(first);print(second);
}}"""
        exe = build(source, 1)
        for i, (a, b) in enumerate(cases):
            q, r = arithmetic(a, b)
            steps = i%4+1
            order = [q, r] if left=='/' else [r, q]
            execute(exe, [a, b, steps], [bounded(steps*v) for v in order])
        for n in (-1, 0):
            execute(exe, [minimum, 0, n], [0, 0])
        trap(exe, [minimum, 0, 1], source, left)

    # Multiple independent pairs, varying numerators and frame locals.
    source = """fn main(n:i64,w:i64,start:i64,d:i64)->i64 {
    var s=0; let bias=17;
    for i in 0..n {
        let z=start+i;let a=z%w;let b=z/w;
        let c=i/d;let e=i%d;
        s=s*bias+a-b+3*c-7*e;
    }
    return s;
}"""
    pair = build(source, 2)
    for i, (a, w) in enumerate(cases[:25]):
        n = i*3+7
        d = values[i%len(values)] or 3
        total = 0
        for j in range(n):
            quotient, rem = arithmetic(bounded(a+j), w)
            c, e = arithmetic(j, d)
            total = bounded(total*17+rem-quotient+3*c-7*e)
        execute(pair, [n, w, a, d], [total])
    trap(pair, [1, 0, 1, 0], source, '%')
    trap(pair, [1, 2, 1, 0], source, '/d')
    # Assignment, control flow and a change of operand identity preclude reuse.
    for between, last, want in [('d=c;', 'a/d', 8), ('', 'a/c', 8), ('', 'b/a', 2)]:
        source = f"""fn main(a:i64,b:i64,c:i64)->i64 {{
    var s=0;var d=b;
    for i in 0..2 {{
        let r=a%d;{between}
        let q={last};s=s+r+q;
        d=b;
    }}
    return s;
}}"""
        exe = build(source, 0)
        execute(exe, [13, 4, 4], [want])
        if last != 'b/a':
            execute(exe, [13, 4, 6], [6])
            trap(exe, [13, 4, 0], source, '/')
    guarded = """fn main(n:i64,w:i64)->i64 {
    var s=0;
    for i in 0..n {
        if i<3 {continue;}
        let x=i%w;let y=i/w;s=s+x-y;
    }
    return s;
}"""
    exe = build(guarded, 0)
    execute(exe, [3, 0], [0])
    trap(exe, [4, 0], guarded, '%')
print(json.dumps(dict(host=host, passed=checks, programs=serial)))
