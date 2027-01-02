"""No More Hardcoding (NMH). Exercise binary32 access reuse on the host. Packed reuse is required on eligible inputs.

Packed coverage describes reachable code. Runtime comparisons check the results.
All forms must preserve bits, tails, observable writes and the first failing access.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
import f32_scalar as fp
from fp_loop_audit import executable_ranges, graph, natural_loops
from meta_numeric import fixture_rows, verify
from nmh_loop_shapes import classify, labels, obligations
from variants import cc, host, invoke, root, suffix

# x[0]*w[0]+x[0] distinguishes two roundings from a fused operation.
X = [fp.ONE+1, fp.SIGN, 0, 1, fp.NAN+37, fp.INF+13, fp.INF, fp.INF-1,
     fp.ONE, fp.SIGN+1, fp.ONE+3, fp.SIGN+fp.INF, fp.SIGN+fp.ONE]
W = [fp.SIGN+fp.ONE-1, fp.ONE, fp.SIGN, fp.ONE-(1 << 23), fp.ONE, fp.ONE,
     0, fp.ONE+(1 << 23), fp.INF+9, fp.ONE, fp.ONE-3, fp.ONE, fp.NAN+5]
FORMS = {
    'scale': 'y[i]=x[i]*w[i];',  # Existing three cursors.
    'product': 'y[i]=x[i]*w[i]+x[i];',
    'cached': 'let xi=x[i]; y[i]=xi*w[i]+xi;',
    'offset': 'y[i]=x[i]*w[i+1]+w[1+i];',
    'repeat': 'y[i]=x[i]*w[i]+x[i]+w[i];',
    'inplace': 'y[i]=y[i]*w[i]+y[i];',
    'update': 'y[i]=x[i]*w[i]+y[i];',
    'four': 'y[i]=x[i]*w[i]+w[i+1];',
    'observe': 'y[i]=x[i]*w[i]+x[i]; print(f32_bits(y[i])); y[i]=y[i]*w[i]+y[i];',
    'slide': 'y[i+s]=y[i]*w[i]+y[i];',
}
WIDTHS = dict(x=32, w=32, y=32)


def source(symbols, specs):
    kernels, calls = [], []
    for k, (name, body) in enumerate(FORMS.items()):
        shift = specs[name].shifted
        symbol = symbols[name]
        kernels.append(f"""fn {symbol}(x:vec[f32],w:vec[f32],y:mut vec[f32]{',s:i64' if shift else ''})->unit {{
    for i in 0..vec_len(x) {{{body}}}
}}""")
        args = f',which/{len(FORMS)}' if shift else ''
        calls.append(f'    if which%{len(FORMS)}=={k} {{ {symbol}(x,w,y{args}); }}')
    return '\n'.join(kernels) + f"""
const INPUT={X};
const WEIGHT={W};
fn main(n:i64,nw:i64,ny:i64,which:i64)->unit {{
    vec x:f32; vec w:f32; vec y:f32;
    for i in 0..n {{ vec_push(x,f32_from_bits(INPUT[i%{len(X)}])); }}
    for i in 0..nw {{ vec_push(w,f32_from_bits(WEIGHT[i%{len(W)}])); }}
    for i in 0..ny {{ vec_push(y,f32_from_bits(INPUT[(i+10)%{len(X)}])); }}
{chr(10).join(calls)}
    for i in 0..ny {{ print(f32_bits(y[i])); }}
}}"""


def oracle(name, n, nw, ny, shift):
    y = [X[(i+10) % len(X)] for i in range(ny)]
    emitted = []
    for i in range(n):
        alias = name in ('inplace', 'slide')
        if alias and i >= ny:
            return emitted, '=y[i]'
        a = y[i] if alias else X[i % len(X)]
        j = i + (name == 'offset')
        if j >= nw:
            return emitted, 'w[i+1]' if name == 'offset' else 'w[i]'
        w = W[j % len(W)]
        v = fp.product(a, w)
        if name == 'four' and i+1 >= nw:
            return emitted, 'w[i+1]'
        if name == 'update' and i >= ny:
            return emitted, '+y[i]'
        if name != 'scale':
            rhs = W[(i+1) % len(W)] if name in ('four', 'offset') else a
            v = fp.add(v, y[i] if name == 'update' else rhs)
        if name == 'repeat':
            v = fp.add(v, w)
        if i+shift >= ny:
            return emitted, 'y[i+s]' if name == 'slide' else 'y[i]'
        y[i+shift] = v
        if name == 'observe':
            emitted.append(v)
            y[i] = fp.add(fp.product(v, w), v)
    return emitted+y, None


def packed(body, addition):
    rows = fixture_rows(body)
    edges, pred, seen, _ = graph(rows)
    fast = tail = False
    for region in natural_loops(edges, pred, seen).values():
        ops = {rows[p].op for p in region}
        if {'mulss', 'movss', 'jb', 'call'} <= ops and (not addition or 'addss' in ops):
            tail = True
        if 'mulps' not in ops or (addition and 'addps' not in ops) or {'jb', 'call'} & ops:
            continue
        # MOVDQU load/store with an indexed four-byte scale and ADD r64,4.
        code = [rows[p].encoded for p in region]
        moves = {m[1] for b in code if (m := re.match(
            rb'\xf3[\x40-\x4f]?\x0f([\x6f\x7f])(.)(.)', b, re.S))
            and m[2][0] < 192 and m[2][0] & 7 == 4 and m[3][0] >> 6 == 2}
        if len(moves) == 2 and any(re.fullmatch(
                rb'[\x48-\x4f](?:\x83[\xc0-\xc7]\x04|\x81[\xc0-\xc7]\x04\0\0\0)', b) for b in code):
            fast = True
    return fast, tail


def run(compiler, work, seed):
    obligations()
    symbols = labels(FORMS, seed)
    specs = {k: classify(v, widths=WIDTHS) for k, v in FORMS.items()}
    fallback = {k: spec.fallback for k, spec in specs.items() if spec.fallback}
    text = source(symbols, specs)
    src, app = work/'reuse.gy', work/('reuse'+suffix)
    src.write_bytes(text.encode('ascii'))
    assert json.loads(invoke([compiler, 'dev', 'check', src, '--json'], work).stdout)['ok']
    invoke([compiler, 'dev', 'build', src, '-o', app], work)
    info = json.loads(invoke([compiler, 'inspect', src, '--symbols'], work).stdout)
    assert info['target'] == host
    machine = {f['name']: f['machine'] for f in info['functions']}
    image = app.read_bytes()
    counts, pairs, plans, losses, failures = Counter(), {}, {}, [], []
    for k, name in enumerate(FORMS):
        spec = specs[name]
        m = machine[symbols[name]]
        lo, hi = (m['body'][key] for key in ('start', 'end'))
        assert any(a <= lo < hi <= b <= len(image) for a, b in executable_ranges(image, host))
        assert 'Mult' in spec.operations, spec
        fast, tail = packed(image[lo:hi], 'Add' in spec.operations)
        flag = bool(m['ir']['flags'] & 4)
        plans[name] = dict(packed=fast, scalarTail=tail, flag=flag)
        if flag != fast or (fast and (not tail or not m['ir']['scheduledLoops'])):
            failures.append(name+' inconsistent plan')
        if spec.fallback:
            if fast:
                failures.append(name+' unexpected grouping')
        elif not fast:
            losses.append(name)
            failures.append(name+' missing four lanes')
        cases = [(n, n+1, n+4, 0) for n in (0, 1, 3, 4, 5, 7, 8, 9, 12, 13, 17)]
        cases += [(9, 9, 9, 0), (9, 4, 9, 0), (9, 10, 4, 0), (9, 8, 8, 0), (5, 0, 0, 0)]
        if spec.shifted:
            # Distances 1..3 feed later lanes, 4 feeds the following group.
            cases += [(9, 9, ny, s) for s in (1, 2, 3, 4) for ny in (9+s, 8+s)]
        for n, nw, ny, s in cases:
            expected, site = oracle(name, n, nw, ny, s)
            p = invoke([app, *map(str, (n, nw, ny, k+s*len(FORMS)))], work, 2 if site else 0, timeout=4)
            got = list(map(int, p.stdout.splitlines()))
            try:
                verify('f32', got, expected)
            except AssertionError as error:
                raise AssertionError((name, n, nw, ny, s, str(error))) from error
            if site:
                pos = text.index(site, text.index('fn '+symbols[name]+'(')) + site.index('[')
                line, col = text.count('\n', 0, pos)+1, pos-text.rfind('\n', 0, pos)
                assert p.stderr.startswith(f'R007 {line}:{col} '.encode()), (name, site, p.stderr)
            elif name in ('product', 'cached', 'inplace', 'slide') and s == 0:
                key = (name in ('product', 'cached'), n, nw, ny)
                if key in pairs:
                    assert pairs[key] == got, (name, key)
                    counts['identical_pairs'] += 1
                pairs[key] = got
            counts['first_fault' if site else 'complete'] += 1
            counts['words'] += len(got)
    coverage = dict(eligible=len(FORMS)-len(fallback), fourLane=sum(
        plans[name]['packed'] for name in FORMS if not specs[name].fallback))
    assert coverage['eligible'] > 0 and fallback
    return dict(host=host, passed=counts["complete"]+counts["first_fault"]+counts["identical_pairs"],
                semantics=counts, coverage=coverage, plans=plans, fallback=fallback, missing=losses,
                requireReuse=True, seed=seed, failures=failures)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with assertions enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--seed', type=int, help='permute function symbols reproducibly')
    parser.add_argument('--require-reuse', action='store_true', help='compatibility option, always enforced')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='nmh-f32-', dir=root/'build') as tmp:
        result = run(args.compiler.resolve(), Path(tmp), args.seed)
    print(json.dumps(result))
    raise SystemExit(int(bool(result['failures'])))
