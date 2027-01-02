"""No More Hardcoding (NMH). Prove what is stable and check what must stay ordered.

Map and fill should have a four-lane bulk loop and a checked scalar tail.
Check observable words and trap sites separately from emitted loop structure.
"""
import argparse
from collections import Counter
from fractions import Fraction
import json
from pathlib import Path
import re
from shutil import which
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
import f32_scalar as fp
from fp_loop_audit import decode, executable_ranges, graph, natural_loops
from nmh_loop_shapes import classify, labels, obligations
from variants import cc, host, invoke, root, suffix
from vec_numeric_loops import backedges, word, MIN, MAX

INPUT = [fp.ONE+1, fp.SIGN, 0, 1, fp.SIGN+1, fp.ONE-1, fp.INF-1, fp.INF,
         fp.SIGN+fp.INF, fp.INF+9, fp.NAN+37, fp.SIGN+fp.NAN+21, fp.ONE+3]
POISON = 0x7f800149
RAW = [0, MIN, MAX, -7, 0x3ff0000010000000, 0x3ff0000010000001,
       0x3690000000000000, word(0xfff00001ffc00004), 0x7fc00123]
LEN = len(INPUT)
# Arguments are always loop-external unless a body explicitly mutates them.
# In each row use an ordinary public spelling of the conversion or index.
BODIES = {
    'positive': 'x[i]*to_f32(2.5)',
    'negative': 'x[i]*to_f32(-2.5)',
    'negative_int': 'x[i]*to_f32(-7)',
    'bits': 'x[i]*f32_from_bits(0x3f900000)',
    'arg_bits': 'x[i]*f32_from_bits(a)',
    'arg_int': 'x[i]*to_f32(a)',
    'arg_double': 'x[i]*to_f32(a)',
    'opposite': 'x[i]*to_f32(-a)',
    'cached': 'x[i]*factor',
    'plus_zero': 'x[0+i]*to_f32(2.5)',
    'minus_zero': 'x[i-0]*to_f32(2.5)',
    'times_one': 'x[i*1]*to_f32(2.5)',
    'fill': 'a',
    'fill_float': 'to_f32(2.5)',
    'fill_bits': 'f32_from_bits(a)',
    'narrow': 'to_f32(x[i])',      # A separate f64 input lane in every iteration.
    'counter': 'to_f32(i)',
    'changing': 'to_f32(next)',
    'divide': 'to_f32(90/a)',      # Can trap, including after a preceding read.
    'precedence': 'x[i+1]*to_f32(90/a)',
    'stride': 'x[i*2]*to_f32(2.5)',
    'predicate': 'to_f32(a)',
    'conditional': 'to_f32(a)',
}


def program(symbols):
    funcs, calls, specs = [], [], {}
    for k, (name, expr) in enumerate(BODIES.items()):
        wide = name == 'narrow'
        real = name in ('arg_double', 'opposite', 'cached', 'predicate', 'conditional')
        ty, a = ('f64', 'f64_from_bits(raw)') if real else ('i64', 'raw')
        if name == 'fill':
            ty, a = 'f32', 'f32_from_bits(raw)'
        index = {'times_one': '1*i', 'plus_zero': 'i+0'}.get(name, 'i')
        before = {'changing': 'var next=a;', 'cached': 'let factor=to_f32(a);'}.get(name, '')
        after = 'next=next+1;' if name == 'changing' else ''
        store = f'y[{index}]={expr};'
        loop = f'for i in 0..n {{ {store} {after} }}'
        if name == 'predicate':
            loop = f'var i=0; while i+1<=n {{ {store} i=i+1; }}'
        elif name == 'conditional':
            loop = f'for i in 0..n {{ if i>0 {{ {store} }} }}'
        specs[name] = classify(store, widths=dict(x=64 if wide else 32, y=32),
                               straight=loop.startswith('for ') and 'if ' not in loop,
                               mutable=([after.split('=')[0]] if after else []))
        symbol = symbols[name]
        funcs.append(f"""fn calc_{symbol}(x:vec[{'f64' if wide else 'f32'}],y:mut vec[f32],n:i64,a:{ty})->unit {{
    {before}
    {loop}
}}""")
        calls.append(f'    if kind=={k} {{ calc_{symbol}({"d" if wide else "x"},y,n,{a}); }}')
    return specs, '\n'.join(funcs) + f"""
const INPUT={INPUT};
fn main(kind:i64,n:i64,raw:i64)->unit {{
    vec x:f32; vec d:f64; vec y:f32;
    for i in 0..{LEN} {{
        if kind!={list(BODIES).index('precedence')} || raw!=0 {{ vec_push(x,f32_from_bits(INPUT[i])); }}
        vec_push(d,f64_from_bits(raw+i));
        vec_push(y,f32_from_bits({POISON}));
    }}
{chr(10).join(calls)}
    for i in 0..vec_len(y) {{ print(f32_bits(y[i])); }}
}}"""


def narrow(raw):
    bits = raw & ((1 << 64)-1)
    if bits & fp.double.MAG > fp.double.INF:
        return fp.NAN | ((bits >> 29) & ((1 << 23)-1)) | ((bits >> 32) & fp.SIGN)
    return fp.convert(bits, fp.double, fp)


def multiply(x, y):
    # The low-lane and four-lane operations keep the same SSE operand order.
    for v in (x, y):
        if (v & fp.MAG) > fp.INF:
            return v | fp.NAN
    v = fp.product(x, y)
    return fp.SIGN | v if v == fp.NAN else v


def oracle(name, n, raw):
    result = [POISON]*LEN
    value = fp.encode(Fraction(5, 2))
    if name == 'negative':
        value ^= fp.SIGN
    elif name == 'negative_int':
        value = fp.encode(-7)
    elif name == 'bits':
        value = 0x3f900000
    elif name in ('arg_bits', 'fill', 'fill_bits'):
        value = raw & fp.MASK
    elif name in ('arg_double', 'cached', 'opposite', 'predicate', 'conditional'):
        value = narrow(raw ^ ((1 << 63) if name == 'opposite' else 0))
    elif name == 'arg_int':
        value = fp.encode(raw)
    for i in range(n):
        pos = 2*i if name == 'stride' else i+int(name == 'precedence')
        read = 'x[' in BODIES[name]
        if read and (pos >= LEN or (name == 'precedence' and not raw)):
            return 'R007', 'x['
        if name in ('divide', 'precedence'):
            if not raw:
                return 'R001', '/'
            value = fp.encode((90//abs(raw)) * (-1 if raw < 0 else 1))
        if not i and name == 'conditional':
            continue
        if i >= LEN:
            return 'R007', 'y['
        if name == 'narrow':
            result[i] = narrow(raw+i)
        elif name in ('changing', 'counter'):
            result[i] = fp.encode(word(i+raw) if name == 'changing' else i)
        else:
            result[i] = multiply(INPUT[pos], value) if read else value
    return result, None


def coverage(image, path, info, tool):
    lo, hi = (info['body'][key] for key in ('start', 'end'))
    assert any(a <= lo < hi <= b <= len(image) for a, b in executable_ranges(image, host))
    if tool:
        rows, _ = decode(tool, path, image, lo, hi)
        edges, pred, seen, _ = graph(rows)
        # Only examine reachable, inner loops of these straight-line fixtures.
        loops = [b''.join(rows[p].encoded for p in sorted(region))
                 for region in natural_loops(edges, pred, seen).values()]
    else:
        body = image[lo:hi]
        loops = list(backedges(body))
        # Non-canonical while loops end in an unconditional backedge.
        for at in range(len(body)-4):
            if body[at] == 0xe9:
                start = at+5+int.from_bytes(body[at+1:at+5], 'little', signed=True)
                if 0 <= start < at:
                    loops.append(body[start:at+5])
    # Require an indexed four-byte store in each recognized loop.
    def indexed(code, opcode):
        for m in re.finditer(rb'\xf3[\x40-\x4f]?\x0f'+opcode+rb'(..)', code, re.S):
            if m[1][0] < 192 and m[1][0] & 7 == 4 and m[1][1] >> 6 == 2:
                return True
        return False
    bulk = [x for x in loops if indexed(x, b'\x7f') and b'\x0f\x82' not in x]
    tail = [x for x in loops if indexed(x, b'\x11') and b'\x0f\x82' in x]
    conversions = [x for x in loops if re.search(rb'(?:\xf2[\x40-\x4f]?\x0f\x5a|\xf3[\x48-\x4f]\x0f\x2a)', x)]
    return dict(packed=bool(bulk), mul=any(b'\x0f\x59' in x for x in bulk),
                tail=bool(tail), cvt=bool(conversions), flag=bool(info['ir']['flags'] & 4))


def run(compiler, work, tool, seed):
    obligations()
    symbols_for = labels(BODIES, seed)
    specs, text = program(symbols_for)
    src, app = work/'constant.gy', work/('constant'+suffix)
    src.write_bytes(text.encode('ascii'))
    assert json.loads(invoke([compiler, 'dev', 'check', src, '--json'], work).stdout)['ok']
    invoke([compiler, 'dev', 'build', src, '-o', app], work)
    image = app.read_bytes()
    info = json.loads(invoke([compiler, 'inspect', src, '--symbols'], work).stdout)
    assert info['target'] == host
    symbols = {f['name']: f['machine'] for f in info['functions']}
    counts, status, errors, missing, pairs = Counter(), {}, [], [], {}
    for k, name in enumerate(BODIES):
        spec = specs[name]
        symbol = 'calc_'+symbols_for[name]
        plan = status[name] = coverage(image, app, symbols[symbol], tool)
        plan['fallback'] = spec.fallback
        if plan['packed'] != plan['flag']:
            errors.append(name+' inconsistent IR and bulk store')
        if not spec.fallback:
            if not (plan['packed'] and plan['tail'] and (plan['mul'] or 'Mult' not in spec.operations)):
                missing.append(name+' bulk/tail')
            if plan['cvt']:
                missing.append(name+' repeated conversion')
        elif plan['packed'] or (spec.keep_narrow and not plan['cvt']):
            errors.append(name+' lost checked conversion order')
        cases = [(n, -7) for n in (-1, 0, 1, 3, 4, 5, 8, LEN, LEN+1)]
        if name in ('arg_bits', 'arg_int', 'arg_double', 'opposite', 'cached',
                    'fill', 'fill_bits', 'changing', 'narrow', 'predicate', 'conditional'):
            cases.extend((LEN, raw) for raw in RAW if raw != -7)
        if name in ('divide', 'precedence'):
            cases.extend((n, 0) for n in (-1, 0, 1, 8))
        for n, raw in cases:
            expected, site = oracle(name, n, raw)
            out = invoke([app, str(k), str(n), str(raw)], work, 2 if site else 0)
            if site:
                start = text.index('fn '+symbol+'(')
                pos = text.index(site, start)+len(site)-1
                line, col = text.count('\n', 0, pos)+1, pos-text.rfind('\n', 0, pos)
                if out.stdout or not out.stderr.startswith(f'{expected} {line}:{col} '.encode()):
                    errors.append([name, n, raw, expected, line, col, str(out.stderr)])
                else:
                    counts['first_fault'] += 1
                continue
            got = list(map(int, out.stdout.splitlines()))
            if got != expected:
                errors.append([name, n, raw, got, expected])
                continue
            counts['complete'] += 1
            for group in (('positive', 'plus_zero', 'minus_zero', 'times_one'),
                          ('arg_double', 'cached'), ('fill', 'fill_bits')):
                if name in group:
                    key = (group, n, raw)
                    if key in pairs:
                        if pairs[key] != got:
                            errors.append([name, n, raw, 'source forms disagree'])
                        else:
                            counts['pairs'] += 1
                    pairs[key] = got
    eligible = sum(not v.fallback for v in specs.values())
    assert 0 < eligible < len(specs)
    return dict(host=host, counts=counts, passed=sum(counts.values()), objdump=bool(tool),
                seed=seed, eligible=eligible, controls=len(specs)-eligible,
                plans=status, failures=errors, missing=missing, ok=not (errors or missing))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with assertions enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--report', type=Path)
    parser.add_argument('--seed', type=int, help='permute function symbols reproducibly')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='nmh-f32-', dir=root/'build') as tmp:
        result = run(args.compiler.resolve(), Path(tmp), which('objdump'), args.seed)
    if args.report:
        args.report.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k != 'plans'}))
    raise SystemExit(int(not result['ok']))
