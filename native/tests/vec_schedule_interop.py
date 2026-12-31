"""Check P43 fill and division plans where they meet numeric vec loops."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vec_numeric_loops import MAX, MIN, Suite, bits, dot, dot_result, host, invoke, ordered, root, samples, word


FILL = """fn calc(v:mut vec[f64],b:mut vec[f64],n:i64,x:f64,y:f64)->unit {
    for i in 0..n { vec_push(v,x); vec_push(b,y); }
    for i in 0..n { v[i]=v[i]+x*b[i]; }
}
fn main(n:i64,x:i64,y:i64)->unit {
    vec v:f64; vec b:f64;
    vec_push(v,123.0);
    for i in 0..33 { vec_push(b,to_f64(i)); }
    vec_clear(v); vec_clear(b);
    calc(v,b,n,f64_from_bits(x),f64_from_bits(y));
    print(vec_len(v)); print(vec_len(b));
    for i in 0..n { print(f64_bits(v[i])); print(f64_bits(b[i])); }
}"""


def packed(loops, ir):
    # Both the fill and the update must be scheduled. Check the arithmetic
    # independently of the IR count in the emitted machine body.
    assert ir['scheduledLoops'] == 2 and ir['flags'] & 4, ir
    assert any(b'\x66\x0f\x59' in loop and b'\x66\x0f\x58' in loop for loop in loops)


def mixed(first, left):
    read = 'let t=v[i];'
    divide = 'let q=a/b; let r=a%b;'
    if left == '%':
        divide = 'let r=a%b; let q=a/b;'
    work = read+divide if first else divide+read
    return f"""fn calc(v:mut vec[i64],n:i64,a:i64,b:i64)->unit {{
    for i in 0..n {{
        {work}
        v[i]=t+3*q-r;
    }}
}}
fn main(n:i64,a:i64,b:i64)->unit {{
    vec v:i64;
    for i in 0..5 {{ vec_push(v,i); }}
    calc(v,n,a,b);
    for i in 0..5 {{ print(v[i]); }}
}}"""


def no_pair(loops, ir):
    # The saved remainder in RDX cannot survive a descriptor access.
    assert ir['scheduledLoops'] == 0, ir


def check_fault(tests, source, args, op):
    pos = source.index('[i]' if op == '[' else op)
    line = source[:pos].count('\n')+1
    column = pos-source.rfind('\n', 0, pos)
    code = 'R007' if op == '[' else 'R001'
    details = set()
    for program in tests.programs.values():
        p = invoke([program, *map(str, args)], tests.work, 2)
        assert not p.stdout, (args, p.stdout)
        details.add(p.stderr)
    assert len(details) == 1 and details.pop().startswith(f'{code} {line}:{column} '.encode()), (args, code, line, column)
    tests.counts[code] += 1


def suite(work, peer):
    tests = Suite(work, peer)
    # Check both sides of the trip-count cutover, the old page-span
    # boundary, a constant index, reverse walks and near-overflow starts.
    length = 131073
    tests.module('sparse', dot('f64', 'for', length), ordered)
    for step in (0, 255, 256, 257, 512, 768, 1024, 1536, 2048, 4096):
        for n in (31, 32, 33, 48, 128, 129, 130):
            for lo, stride in ((0, step), (-n+1, -step)):
                args = (lo, lo+n, 0, stride)
                tests.compare(args, dot_result('f64', *args, length=length))
    for n in (32, 33, 256):
        for lo, start, step in ((0, length-(n-1)*256, 256), (0, (n-1)*256-1, -256),
                                (MIN, 0, 256), (MAX-n, (n+1)*256, 256),
                                (0, 0, MIN), (0, 7, MAX-255)):
            args = (lo, lo+n, start, step)
            tests.compare(args, dot_result('f64', *args, length=length))
    tests.module('fill-update', FILL, packed)
    for n in (-1, 0, 1, 2, 3, 17, 33, 255, 256, 257):
        size = max(n, 0)
        tests.compare((n, bits(2.0), bits(3.0)), [size, size]+[bits(8.0), bits(3.0)]*size)
        for x, y in samples():
            tests.compare((n, x, y), 'differential')
    # Exercise both orders of the variable operands and the first possible
    # fault. Only the operator and subscript in calc have runtime sites.
    for first in (False, True):
        for op in ('/', '%'):
            text = mixed(first, op)
            tests.module('div'+str(int(first))+('q' if op == '/' else 'r'), text, no_pair)
            for a, b in ((MIN, -1), (MAX, MIN), (-7, 3), (13, -2), (MIN, 5), (MAX, 1)):
                q = abs(a)//abs(b)
                if (a < 0) != (b < 0):
                    q = -q
                r = a-q*b
                for n in (-1, 0, 1, 4, 5, 6):
                    expected = [word(i+3*q-r) if i < n else i for i in range(5)]
                    tests.compare((n, a, b), expected if n < 6 else None)
            tests.compare((0, MIN, 0), list(range(5)))
            check_fault(tests, text, (1, MIN, 0), op)
            empty = text.replace('in 0..5 { vec_push', 'in 0..0 { vec_push')
            tests.module('empty'+str(int(first))+('q' if op == '/' else 'r'), empty, no_pair)
            check_fault(tests, empty, (1, MAX, 0), '[' if first else op)
    return dict(host=host, profiles=list(tests.compilers), **tests.counts)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path)
    with TemporaryDirectory(dir=root/'build') as tmp:
        print(json.dumps(suite(Path(tmp), parser.parse_args().baseline)))
