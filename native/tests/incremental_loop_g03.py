"""Compare counted loop decisions with the public CLI and physical GIC2."""
from argparse import ArgumentParser
from pathlib import Path
from struct import iter_unpack, unpack_from
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from incremental_g03_audit import Audit, HOST, machine, snapshot


def program(bias, step, upper):
    return f'''fn raise_by(x:i64)->i64 {{ return x+{bias}; }}
fn anchor(x:i64)->i64 {{ return x*7; }}
fn sum_loops(n:i64)->i64 {{
    var i:i64=0;
    var acc:i64=0;
    while i<n {{ acc=acc+{step}; i=i+1; }}
    var j:i64=0;
    while {upper}>j {{ j=j+1; acc=acc+j; }}
    return acc;
}}
fn main(n:i64)->i64 {{ return sum_loops(n)+raise_by(n)+anchor(n); }}
'''


def plans(cache, image, source, upper):
    raw = cache.read_bytes()
    q = unpack_from('<26Q', raw)
    assert q[1] == len(raw) and q[4] == 2 and q[14] == 4
    text = 208+q[6]+q[8]+q[9]+q[10]*16
    table = text+q[11]
    assert raw[text:table] == source
    assert raw[table+q[15]:] == image
    at = table+144*q[14]
    loops = []
    for ident in range(q[14]):
        row = unpack_from('<18Q', raw, table+144*ident)
        at += 8*row[9]
        end = at+40*row[13]
        assert end <= table+q[15]
        sites = set()
        for first, resume, lhs, op, rhs in iter_unpack('<5q', raw[at:end]):
            assert 0 <= first <= resume and first not in sites
            sites.add(first)
            if op > 0:
                continue
            assert op == -2 and ident == 3
            assert row[10:13] == (0, 0, 0), 'scheduled fragment moved'
            loops.append((first, resume, lhs, rhs))
        at = end
    assert at == table+q[15] and len(loops) == 2
    # This input uses a single-token spelling for all operators and has
    # no comments. The loop key starts at the first condition token.
    tokens = re.findall(rb'\w+|\S', source[row[0]:row[1]])
    starts = [k+1 for k, token in enumerate(tokens) if token == b'while']
    assert len(starts) == 2
    limits = [(1, 0), (3, 0 if upper == 'n' else 1)]
    expected = [(k, tokens.index(b'}', k)+1, *bounds) for k, bounds in zip(starts, limits)]
    assert sorted(loops) == expected, (loops, expected)
    return expected


def verify(a):
    def trial(label, bias, step, upper, value, mode):
        n = max(value, 0)
        answer = 8*value+bias+n*step+n*(n+1)//2
        source = program(bias, step, upper)
        image = a.pair(label, source, answer, args=[value], mode=mode)
        rows = (json.loads(line) for line in (a.work/'events.jsonl').read_text('utf8').splitlines())
        record, = [r for r in rows if r['index'] == a.count and r.get('cached')]
        info = json.loads(record['stdout'])['incremental']
        assert info['cache'] == ('hit' if mode == 'noop' else 'written'), info
        if mode == 'refresh' and a.count > 1:
            assert info['invalidated'] == 2 and info['reusedBodies'] > 0, info
        data = machine(a, 'sum_loops', HOST)['ir']
        assert data['scheduledLoops'] == 2, data
        keys = plans(a.cache, image, source.encode(), upper)
        a.log(loops=keys, stats=info)
        return image, keys

    base, initial = trial('cold', 37, 3, 'n', 9, 'refresh')
    assert trial('negative', 37, 3, 'n', -1, 'noop') == (base, initial)
    edit, again = trial('unrelated leaf', 38, 3, 'n', 17, 'refresh')
    assert edit != base and initial == again
    changed, same = trial('same slots new body', 38, 5, 'n', 8, 'refresh')
    assert changed != edit and same == initial
    swapped, revised = trial('new upper slot', 38, 5, 'i', 8, 'refresh')
    assert revised[0] == initial[0] and revised[1] != initial[1]
    saved = snapshot(a.cache)
    bad = program(38, 5, 'i').replace('return acc;', 'return false;')
    a.pair('invalid result', bad, error='S305')
    assert snapshot(a.cache) == saved
    assert trial('after error', 38, 5, 'i', 0, 'noop') == (swapped, revised)
    assert trial('restore', 38, 3, 'n', 41, 'refresh') == (edit, initial)


def main():
    if not __debug__:
        raise RuntimeError('Assertions are required.')
    options = ArgumentParser(description=__doc__)
    options.add_argument('--compiler', type=Path, required=True)
    options.add_argument('--out', type=Path, required=True)
    args = options.parse_args()
    audit = Audit(args.compiler.resolve(strict=True), args.out.resolve())
    report = dict(ok=False)
    try:
        verify(audit)
        report['ok'] = True
    except BaseException as exc:
        report['failure'] = repr(exc)[:1024]
        raise
    finally:
        report['pairsStarted'] = audit.count
        audit.log(**report)
        print(json.dumps(report))


if __name__ == '__main__':
    main()
