"""Compare core else-if paths to nested blocks and a separate Python oracle."""
from functools import partial
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse, json, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root


def chain(arms, fallback=None, *, nested, mixed=False):
    """Wrap each continuation in the old grammar, or just some in a mixed chain."""
    test, body = arms[-1]
    text = f'if {test} {{ {body} }}'
    if fallback is not None:
        text += ' else { ' + fallback + ' }'
    for i, (test, body) in enumerate(reversed(arms[:-1]), 1):
        if nested or (mixed and i % 4 == 0):
            text = '{ ' + text + ' }'
        text = f'if {test} {{ {body} }} else ' + text
    return text


def trace(a, b, c):
    # Each visit is observable, including the effect of && and || on later calls.
    seen = []

    def visit(tag, flag):
        seen.append(tag)
        return flag

    if visit(1, a < 0):
        arm, value = 101, b
    elif visit(2, b > 0) and visit(3, c != 0):
        arm, value = 102, a
    elif visit(4, c < 0) or visit(5, b == 0):
        arm, value = 103, c
    else:
        arm, value = 104, -77
    return seen + [arm, 99, value]


def carry_scores(n):
    # Enumerate the selectors directly instead of unpacking the Gyeol counter.
    for c, b, a in product(range(7), range(5), range(3)):
        last, total = 1, 7
        for i in range(n):
            if i % 3 == a:
                last = 10+i
            elif i % 5 == b:
                last = 20+i
            elif i % 7 == c:
                last = 30+i
            total = 3*total + last
        yield total


def programs(branch):
    choose = branch([
        ('visit(1,a<0)', 'print(101); v=b;'),
        ('visit(2,b>0) && visit(3,c!=0)', 'print(102); v=a;'),
        ('visit(4,c<0) || visit(5,b==0)', 'print(103); v=c;')],
        'print(104); v=-77;')
    src = """fn visit(tag:i64,flag:bool)->bool { print(tag); return flag; }
fn main(a:i64,b:i64,c:i64)->i64 { var v=0;
""" + choose + '\nprint(99); return v; }'
    inputs = product((-2**63, 2**63-1), (-4, 0, 7), (-2, 0, 5))
    yield 'order', src, [(args, trace(*args)) for args in inputs]

    # A failed test mutates data read by the next one. All eight truth
    # patterns are independent, including multiple matches and no match.
    select = branch([('step(s,1,a)', 'v=11;'), ('step(s,2,b)', 'v=22;'),
                     ('step(s,3,c)', 'v=33;')])
    src = """fn step(s:[]mut u8,tag:i64,want:i64)->bool {
    s[0]=s[0]+1; s[1]=4*s[1]+tag;
    return s[0]==want;
}
fn main(a:i64,b:i64,c:i64)->i64 { let s=bytes(2); var v=-1;
""" + select + '\nprint(s[0]); print(s[1]); return v; }'
    rows = []
    for args in product((0, 1), (0, 2), (0, 3)):
        chosen = next((n for n in args if n), None)
        visits = chosen or 3
        path = 0
        for tag in range(1, visits+1):
            path = 4*path + tag
        rows.append((args, [visits, path, 11*chosen if chosen else -1]))
    yield 'state', src, rows

    # In the outer else, the sibling update belongs to that block even when
    # neither inner condition matched. The two local bindings are disjoint.
    inner = [('y<0', 'let t=3; v=t;'), ('y==0', 'let t=5; v=t;')]
    outer = branch([('x<0', 'v=11;'), ('x==0', branch(inner, 'v=7;'))],
                   branch(inner) + ' v=v+20;')
    src = 'fn main(x:i64,y:i64)->i64 { var v=1; ' + outer + ' return v*2; }'
    rows = []
    for x, y in product((-1, 0, 1), repeat=2):
        if x < 0:
            value = 11
        else:
            value = {-1: 3, 0: 5}.get(y, 7 if x == 0 else 1)
            if x > 0:
                value += 20
        rows.append(((x, y), [2*value]))
    yield 'scope', src, rows

    # If a skipped condition is evaluated, the wrong fault (or any fault)
    # is observable. These are ordinary runtime arguments, never constants.
    guards = branch([('a>0', 'return 10;'), ('20/d>0', 'return 20;'),
                     ('v[k]==4', 'return 30;')], 'return 40;')
    src = 'fn main(a:i64,d:i64,k:i64)->i64 { let v=[4,0]; ' + guards + ' }'
    # In this one-line source, wrapping the conditions moves both fault sites.
    divide = f"R001 1:{src.encode().index(b'/')+1}"
    bounds = f"R007 1:{src.encode().index(b'[k]')+1}"
    yield 'traps', src, [
        ((1, 0, -1), [10]), ((0, 0, -1), [], divide),
        ((0, 2, -1), [20]), ((0, -2, -1), [], bounds),
        ((0, -2, 0), [30]), ((0, -2, 1), [40])]

    loop = branch([('i==skip', 'continue;'), ('i==stop', 'break;'),
                   ('i==leave', 'return 100+t;')], 't=t+i;')
    src = ('fn main(skip:i64,stop:i64,leave:i64)->i64 { var t=0; '
           'for i in 0..6 { ' + loop + ' t=t+10; } return t; }')
    rows = []
    for args in [(1, 1, 4), (2, 3, 3), (3, 9, 3), (9, 9, 0), (0, 5, 2)]:
        skip, stop, leave = args
        total = 0
        for i in range(6):
            if i == skip:
                continue
            if i == stop:
                break
            if i == leave:
                total += 100
                break
            total += i + 10
        rows.append((args, [total]))
    yield 'loop', src, rows

    # All three assignments must reach the same update. Without a match,
    # the previous iteration's value must reach it instead.
    update = branch([('i%3==a', 'last=10+i;'), ('i%5==b', 'last=20+i;'),
                     ('i%7==c', 'last=30+i;')])
    src = """fn score(n:i64,a:i64,b:i64,c:i64)->i64 {
    var last=1; var total=7; var i=0;
    while i<n {
""" + update + """
        total=3*total+last;
        i=i+1;
    }
    return total;
}
fn main(n:i64)->unit {
    for q in 0..105 { print(score(n,q%3,(q/3)%5,q/15)); }
}"""
    yield 'carry', src, [((n,), list(carry_scores(n))) for n in (0, 1, 2, 7, 15, 31)]

    # Beyond the lexical nesting limit, alternate returns and jumps to the
    # common tail. Explicit wrappers and flat links share pending joins.
    arms = [(f'x=={i}', f'return {i+1};' if i % 2 else f'v={i+1};') for i in range(73)]
    choose = branch(arms, 'v=-1;', mixed=True)
    src = ('fn classify(x:i64)->i64 { var v=0; ' + choose + ' return v+1000; }'
           'fn main(lo:i64,hi:i64)->unit { for x in lo..hi { print(classify(x)); } }')
    values = [x+1 if x % 2 else x+1001 for x in range(len(arms))]
    yield 'mixed', src, [((-1, len(arms)+1), [999, *values, 999])]


def invalid(branch):
    prefix = '// 결\nfn main(x:i64)->i64 { '
    arms = [('x<0', 'return 1;'), ('x==0', 'return 2;')]
    partial_return = [arms[0], ('x==0', 'print(x);'), ('x==1', 'return 2;')]
    yield prefix + branch(partial_return, 'return 3;') + ' }', 'S309', 'main'
    yield prefix + branch(arms, 'return 3;') + ' return 4; }', 'S310', 'return'
    bad = branch([*arms, ('x+12345', 'return 2;')], 'return 3;')
    yield prefix + bad + ' }', 'S305', 'x+12345'
    leak = branch([('x<0', 'let local=1;'), ('x==0', 'return local;')])
    yield prefix + leak + ' return 0; }', 'S303', 'local'
    # Real nested bodies still consume the block depth budget.
    body = ''
    for _ in range(49):
        body = branch([('false', ''), ('true', body)])
    yield 'fn main()->unit { ' + body + ' }', 'S402', None


def exercise(work, compiler, nested, *, historical=False):
    branch = partial(chain, nested=nested)
    count = runs = 0

    def check(ok, detail):
        nonlocal count
        if not ok:
            raise AssertionError((compiler, nested, detail))
        count += 1

    make = partial(ModuleBuilder(work, check), compiler=compiler, historical=historical)
    for name, src, rows in programs(branch):
        make(src, 'check')
        exe = make(src)
        for args, expected, *fault in rows:
            p = invoke([exe, *map(str, args)], work, 2 if fault else 0)
            stdout = b''.join(f'{v}\n'.encode() for v in expected)
            stderr_ok = p.stderr.startswith(fault[0].encode()+b' ') if fault else not p.stderr
            check(p.stdout.replace(b'\r\n', b'\n') == stdout and stderr_ok,
                  (name, args, stdout, fault, p.stdout, p.stderr))
            runs += 1
    for src, code, token in invalid(branch):
        for verb in ('check', 'build'):
            info = make(src, verb, err=code)
            if token is not None:
                encoded = token.encode()
                start = src.encode().rindex(encoded)
                check(info['span'] == {'start': start, 'end': start+len(encoded)}, info)
    return count, runs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', type=Path, help='pre-certification compiler for nested blocks')
    parser.add_argument('--compiler', type=Path, default=cc, help='compiler for else if')
    args = parser.parse_args()
    checks = runs = 0
    for compiler, nested in [(args.reference or cc, True), (args.compiler, False)]:
        with TemporaryDirectory(prefix='else-if-order-', dir=root/'build') as tmp:
            count, ran = exercise(Path(tmp), compiler.resolve(), nested,
                                  historical=nested and args.reference is not None)
            checks += count
            runs += ran
    print(json.dumps(dict(host=host, passed=checks, executions=runs)))


if __name__ == '__main__':
    main()
