"""Run equivalent numeric programs and check their loop plans independently.

Default: check/build/inspect both x64 formats and run the host executables.
--owner-mutation: rebuild an exact control and a one-line vec[f32] mutation
in a temporary copy. The restricted --owner-probe must detect that mutation
by itself, even when the programs still produce identical output.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from shutil import which
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

sys.path.insert(0, str(Path(__file__).resolve().parent))
import f32_scalar as single
import f64_rounding_oracle as double
from fp_loop_audit import Ins, decode, executable_ranges, graph, natural_loops
from variants import cc, compiler_inputs, copy_compiler, host, invoke, root, suffix
from vec_numeric_loops import word, MAX, MIN, TARGETS

FP = {'f32': single, 'f64': double}
ZERO = {'f32': 'to_f32(0)', 'f64': '0.0', 'i64': '0'}


def data(kind):
    """The first four shifted X values expose reassociation with unit Y."""
    if kind == 'i64':
        return [MIN, MAX, 1, -MAX, 7, -3, (1 << 32)+1, 1 << 32, 9, MIN+3, 2, -1]
    f = FP[kind]
    big = f.encode(1 << (25 if kind == 'f32' else 54))
    return [f.SIGN, big, f.ONE, big | f.SIGN, f.ONE, 1, f.ONE+1, f.ONE-2,
            f.NAN+7, f.INF+23, f.INF, f.ONE | f.SIGN]


def exported(kind, value):
    return value if kind == 'f32' else word(value)


def output(kind, expr):
    return expr if kind == 'i64' else f'{kind}_bits({expr})'


def lookup(kind):
    table = ','.join(str(exported(kind, v)) for v in data(kind))
    access = f'T[i%{len(data(kind))}]'
    value = access if kind == 'i64' else f'{kind}_from_bits({access})'
    return f'const T=[{table}];\nfn sample(i:i64)->{kind} {{ return {value}; }}\n'


def add_product(kind, a, x, y):
    # Round the product first. Use exact rational references instead of FMA.
    if kind == 'i64':
        return word(a + word(x*y))
    fp = FP[kind]
    mul = single.product if kind == 'f32' else double.mul
    return fp.add(a, mul(x, y))


def matrix(kind):
    # Each row term is private, pure and independent. No new expression
    # loads vector data or changes the reduction's evaluation order.
    src, dst = 'let src=1+r*d;', 'let dst=2+r*n;'
    base = f"""fn NAME(x:vec[{kind}],y:vec[{kind}],z:mut vec[{kind}],m:i64,d:i64,n:i64)->unit {{
    for r in 0..m {{
        {src} {dst}
        for j in 0..n {{
            var acc={ZERO[kind]};
            for k in 0..d {{ acc=acc+x[src+k]*y[k*n+j]; }}
            z[dst+j]=acc;
        }}
    }}
}}"""
    forms = {
        'basic': base,
        'decl': base.replace(src+' '+dst, dst+' '+src),
        'outside': base.replace(src, 'let spare=n+d; '+src),
        'before': base.replace('var acc', 'let spare=n+d; var acc'),
        'between': base.replace('for k', 'let spare=j+d; for k'),
        'inside': base.replace('acc=acc+', 'let spare=n+d; acc=acc+'),
        'indices': base.replace('src+k', 'k+src').replace('k*n+j', 'j+n*k').replace('dst+j', 'j+dst'),
        'offset': base.replace('src+k', '(src+0)+k').replace('dst+j', '(dst-0)+j'),
        # These two are controls with their own oracles, not equivalences.
        'alias': base.replace('x[src+k]', 'z[src+k]'),
        'effect': base.replace('z[dst+j]=acc;', 'z[dst+j]=acc; print(j);'),
    }
    # Commuting integer addition is valid modulo 2^64. Swapping input
    # reads is exercised only on in-bounds shapes. Never commute NaNs.
    if kind == 'i64':
        product = 'x[src+k]*y[k*n+j]'
        forms['right'] = base.replace('acc+'+product, product+'+acc')
        forms['reverse'] = base.replace(product, 'y[k*n+j]*x[src+k]')
    text = lookup(kind)
    text += '\n'.join(body.replace('NAME', name) for name, body in forms.items())
    dispatch = '\n'.join(f'    if which=={i} {{ {name}(x,y,z,m,d,n); }}' for i, name in enumerate(forms))
    text += f"""
fn main(m:i64,d:i64,n:i64,which:i64)->unit {{
    vec x:{kind}; vec y:{kind}; vec z:{kind};
    for i in 0..1+m*d {{ vec_push(x,sample(i)); }}
    for i in 0..d*n {{ vec_push(y,sample(2+(i%n)*(1+i/n))); }}
    for i in 0..4+m*n+m*d {{ vec_push(z,sample(i+3)); }}
{dispatch}
    for i in 0..vec_len(z) {{ print({output(kind,'z[i]')}); }}
}}"""
    return text, list(forms)


def matrix_result(kind, form, m, d, n):
    table = data(kind)
    z = [table[(i+3) % len(table)] for i in range(4+m*n+m*d)]
    prefix = []
    for r in range(m):
        for j in range(n):
            total = 0
            for k in range(d):
                index = 1+r*d+k
                x = z[index] if form == 'alias' else table[index % len(table)]
                total = add_product(kind, total, x, table[(2+j*(k+1)) % len(table)])
            z[2+r*n+j] = total
            if form == 'effect':
                prefix.append(j)
    return prefix+z


def vectors(kind, family):
    dot = family == 'dot'
    if dot:
        operation = 's=s+v[i]*x[i];'
        before, after, ret = 'var s='+ZERO[kind]+';', 'return s;', kind
    else:
        operation = 'v[i+shift]=v[i]+gain*x[i];'
        before, after, ret = '', '', 'unit'
    base = f"""fn NAME(x:vec[{kind}],v:mut vec[{kind}],lo:i64,hi:i64,shift:i64,gain:{kind})->{ret} {{
    {before}
    for i in lo..hi {{ {operation} }}
    {after}
}}"""
    forms = {
        'basic': base,
        'outside': base.replace('for i', 'let spare=hi-lo; for i'),
        'inside': base.replace(operation, 'let spare=hi-lo; '+operation),
        'indices': (base.replace('x[i]', 'x[0+i]').replace('v[i]', 'v[i+0]') if dot
                    else base.replace('i+shift', 'shift+i')),
        'effect': base.replace(operation, 'print(i); '+operation),
    }
    call = 'NAME(x,v,lo,hi,shift,sample(6))'
    if dot:
        call = 'print('+output(kind,call)+')'
    # Four finite terms expose reassociation before any NaN is encountered.
    # The first map element distinguishes separate rounding from fusion.
    x0, v0 = (2, 1) if dot else (7, 11)
    text = lookup(kind)
    text += '\n'.join(body.replace('NAME', name) for name, body in forms.items())
    dispatch = '\n'.join(f'    if which=={i} {{ {call.replace("NAME",name)}; }}'
                         for i, name in enumerate(forms))
    text += f"""
fn main(group:i64,lo:i64,hi:i64,shift:i64)->unit {{
    let length=group/{len(forms)}; let which=group%{len(forms)};
    vec x:{kind}; vec v:{kind};
    for i in 0..length {{
        if i==0 {{ vec_push(x,sample({x0})); vec_push(v,sample({v0})); }}
        else {{
            if i<5 {{ vec_push(x,sample(2)); }} else {{ vec_push(x,sample(i)); }}
            vec_push(v,sample(i+1));
        }}
    }}
{dispatch}
    for i in 0..vec_len(v) {{ print({output(kind,'v[i]')}); }}
}}"""
    return text, list(forms)


def vector_result(kind, family, form, length, lo, hi, shift):
    table = data(kind)
    v = [table[(i+1) % len(table)] for i in range(length)]
    if family == 'map' and v:
        v[0] = table[11]
    prefix, total = [], 0
    for i in range(lo, hi):
        if form == 'effect':
            prefix.append(i)
        if not 0 <= i < length:
            return 'v[i]', prefix
        x = table[2] if i < 5 else table[i % len(table)]
        if family == 'map' and i == 0:
            x = table[7]
        if family == 'dot':
            total = add_product(kind, total, v[i], x)
        else:
            dest = word(i+shift)
            if not 0 <= dest < length:
                return 'v[i+shift]', prefix
            v[dest] = add_product(kind, v[i], table[6], x)
    if family == 'dot':
        prefix.append(total)
    return prefix+v


def owner():
    # A mixed-width replacement is scheduled but cannot use the homogeneous
    # packed map. An intervening print MUST preserve every observable value.
    body = """fn NAME(x:vec[f64],y:mut vec[f32],n:i64)->unit {
    for i in 0..n { BODY }
}"""
    forms = {'basic': 'y[i]=to_f32(x[i]);', 'indices': 'y[0+i]=to_f32(x[i+0]);',
             'effect': 'print(i); y[i]=to_f32(x[i]);'}
    text = lookup('f64') + '\n'.join(body.replace('NAME', k).replace('BODY', v)
                                     for k, v in forms.items())
    dispatch = '\n'.join(f'    if which=={i} {{ {k}(x,y,n); }}' for i, k in enumerate(forms))
    text += f"""
fn main(n:i64,which:i64)->unit {{
    vec x:f64; vec y:f32;
    for i in 0..12 {{ vec_push(x,sample(i)); vec_push(y,to_f32(-1)); }}
{dispatch}
    for i in 0..12 {{ print(f32_bits(y[i])); }}
}}"""
    return text, list(forms)


def owner_result(form, n):
    return (list(range(n)) if form == 'effect' else []) + [
        single.convert(x, double, single) if i < n else single.ONE | single.SIGN
        for i, x in enumerate(data('f64'))]


def fixture_rows(raw):
    """Bounded instruction boundaries for these ordinary Windows/ELF loops.

    Prefer fp_loop_audit.decode with GNU objdump. This fallback advances
    over the exact ModRM/SIB, displacement and immediate lengths of the
    numeric fixtures. Unrecognized instructions fail the test. This is not
    an ISA verifier. Its output only classifies loop structure.
    """
    rows = {}
    i = 0
    while i < len(raw):
        pc, prefix, rex = i, 0, 0
        if raw[i] in (0xf2, 0xf3, 0x66):
            prefix = raw[i]
            i += 1
        if 0x40 <= raw[i] <= 0x4f:
            rex = raw[i]
            i += 1
        op = raw[i]
        i += 1
        if op == 0x0f:
            op = 0x0f00 | raw[i]
            i += 1
        name, args = 'other', ()
        if op == 0xe9 or 0xf80 <= op <= 0xf8f:
            name = {0xe9: 'jmp', 0xf82: 'jb', 0xf8c: 'jl'}.get(op, 'jcc')
            delta = int.from_bytes(raw[i:i+4], 'little', signed=True)
            i += 4
            args = (hex(i+delta),)
        elif op == 0xe8:
            name = 'call'
            i += 4
        elif 0xb8 <= op <= 0xbf and not prefix:
            i += 8 if rex & 8 else 4
        else:
            assert op in (0x01, 0x03, 0x29, 0x2b, 0x31, 0x39, 0x3b, 0x63, 0x69, 0x6b,
                          0x81, 0x83, 0x85, 0x89, 0x8b, 0x8d, 0xc1, 0xc7,
                          0xf10, 0xf11, 0xf14, 0xf28, 0xf2a, 0xf58, 0xf59, 0xf5a,
                          0xf6e, 0xf6f, 0xf70, 0xf7e, 0xf7f, 0xf9c, 0xfaf, 0xfb6, 0xfd6, 0xfef), (
                'unsupported numeric fixture instruction', pc, raw[pc:pc+12].hex())
            mode, rm = raw[i] >> 6, raw[i] & 7
            i += 1
            if mode != 3 and rm == 4:
                rm = raw[i] & 7
                i += 1
            if mode == 1:
                i += 1
            if mode == 2 or (mode == 0 and rm == 5):
                i += 4
            if op in (0x6b, 0x83, 0xc1, 0xf70):
                i += 1
            elif op in (0x69, 0x81, 0xc7):
                assert prefix != 0x66
                i += 4
            if op in (0xf58, 0xf59):
                name = ('add' if op == 0xf58 else 'mul') + {
                    0: 'ps', 0x66: 'pd', 0xf2: 'sd', 0xf3: 'ss'}[prefix]
            elif op == 0xfaf:
                name = 'imul'
            elif op == 0xf5a and prefix == 0xf2:
                name = 'cvtsd2ss'
            elif op == 0xf11 and prefix == 0xf3 and mode != 3:
                name = 'movss'
                args = ('[memory]',)
        assert pc < i <= len(raw), ('truncated numeric fixture instruction', pc)
        rows[pc] = Ins(pc, raw[pc:i], name, args)
    return rows


def loop_evidence(tool, path, image, lo, hi):
    # Count only instructions reachable from the checked function entry,
    # never bytes found in constants, RIP displacements or dead code.
    if tool:
        rows, _ = decode(tool, path, image, lo, hi)
    else:
        rows = fixture_rows(image[lo:hi])
    edges, pred, seen, _ = graph(rows)
    regions = natural_loops(edges, pred, seen)
    leaves, strips = [], []
    for head, nodes in regions.items():
        if any(other < nodes for other in regions.values()):
            continue
        ops = Counter(rows[p].op for p in nodes)
        ops['store32'] = sum(rows[p].op == 'movss' and '[' in rows[p].args[0] for p in nodes)
        outer = any(nodes < region and any(rows[p].op == 'jb' and parent in edges[p] for p in region)
                    for parent, region in regions.items())
        if outer and any(rows[p].op == 'jb' and head in edges[p] for p in nodes):
            strips.append(ops)
        else:
            leaves.append(ops)
    return leaves, strips


def plans(family, kind, form, ir, loops, groups):
    """Check a reachable fast/checked pair without fixing the loop count."""
    scheduled, packed = ir['scheduledLoops'], bool(ir['flags'] & 4)
    checked = [row for row in loops if row['jb'] and row['call']]
    fast = [row for row in loops if not row['jb'] and not row['call']]
    facts = dict(schedules=scheduled, packed=packed, checked=len(checked),
                 fast=len(fast), columns=len(groups))
    if form == 'effect':
        facts['fallback'] = 'observable print'
    elif family == 'matrix' and form == 'alias':
        facts['fallback'] = 'shared input and output payload'
    elif family == 'matrix' and kind == 'f32':
        facts['fallback'] = 'no eight-column binary32 prefix'
    elif family == 'owner':
        facts['fallback'] = 'mixed element widths'
    elif family == 'dot':
        facts['fallback'] = 'ordered scalar reduction'
    problems = []
    if family != 'matrix' and form == 'effect':
        if packed or scheduled:
            problems.append('effect-barrier')
    elif family == 'owner':
        if not scheduled:
            problems.append('owner-schedule')
        elif packed or not any(row['store32'] and row['cvtsd2ss'] for row in checked):
            problems.append('owner-conversion')
    else:
        if not scheduled or not fast or not checked:
            problems.append('checked-and-fast')
        elif kind == 'i64':
            if not all(any(row['imul'] for row in phase) for phase in (fast, checked)):
                problems.append('integer-product')
        else:
            scalar = 'ss' if kind == 'f32' else 'sd'
            lanes = 'ps' if kind == 'f32' else 'pd'

            def arithmetic(row, suffix):
                return row['mul'+suffix] and row['add'+suffix]

            if not any(arithmetic(row, scalar) for row in checked):
                problems.append('scalar-tail')
            if family == 'map':
                if not packed or not any(arithmetic(row, lanes) for row in fast):
                    problems.append('packed-map')
            elif (not any(arithmetic(row, scalar) for row in fast)
                  or any(row['mul'+lanes] or row['add'+lanes] for row in fast)):
                problems.append('ordered-reduction')
        if family == 'matrix':
            if kind == 'f32' or form == 'effect':
                if groups or packed:
                    problems.append('unavailable-strip')
            elif form != 'alias':
                if kind == 'f64':
                    grouped = packed and any(row['addpd'] == row['mulpd'] == 4 for row in groups)
                else:
                    grouped = any(row['imul'] == 8 for row in groups)
                if not grouped or scheduled < 2:
                    problems.append('eight-columns')
            # An aliased owner may omit the prefix statically or bail out
            # in its runtime guard. Check source-order writes in both cases.
    return facts, problems


def cases(family):
    if family == 'matrix':
        yield from [(0, 3, 8), (1, 0, 9), (2, 3, 0), (1, 1, 1), (1, 9, 7),
                    (1, 4, 8), (2, 5, 9), (2, 8, 16), (2, 11, 17)]
    elif family == 'owner':
        yield from [(n,) for n in (0, 1, 4, 9, 12)]
    else:
        for n in (0, 1, 2, 3, 4, 5, 7, 8, 9, 17):
            yield n, 0, n, 0
        yield from [(0, 0, 1, 0), (5, -1, 2, 0), (5, 1, 6, 0),
                    (9, 1, 8, 0), (4, MAX, MIN, 0)]
        if family == 'map':
            # Positive shifts are loop-carried dependencies. A packed
            # store must not clobber an unread lane. Keep every tail word.
            yield from [(12, 0, 12-s, s) for s in (1, 2, 3, 4)]
            yield from [(9, 1, 9, -1), (5, 0, 5, 1), (5, 0, 5, -1),
                        (5, 0, 2, MAX), (5, 0, 2, MIN), (5, -1, 3, -1)]


def verify(kind, actual, expected):
    assert len(actual) == len(expected), (len(actual), len(expected))
    for pos, (got, want) in enumerate(zip(actual, expected)):
        # Only a computed NaN is canonical in the rational reference.
        # Raw NaN inputs have distinct nonzero payloads in data(). Require
        # exactly the same bits for all source-equivalent executions.
        if kind in FP and want == FP[kind].NAN:
            fp = FP[kind]
            quiet = fp.NAN ^ fp.INF
            assert (got & fp.MAG) > fp.INF and got & quiet, (pos, got, want)
            assert kind != 'f32' or 0 <= got <= single.MASK
        else:
            assert got == exported(kind, want), (pos, got, exported(kind, want))


def runtime(app, work, text, family, kind, form, args, command, digest, counts):
    if family == 'matrix':
        expected = matrix_result(kind, form, *args)
    elif family == 'owner':
        expected = owner_result(form, *args)
    else:
        expected = vector_result(kind, family, form, *args)
    trap = isinstance(expected, tuple)
    result = invoke([app, *map(str, command)], work, 2 if trap else 0, timeout=4)
    got = list(map(int, result.stdout.splitlines()))
    if trap:
        access, prefix = expected
        if form == 'indices':
            access = access.replace('i+shift', 'shift+i')
            if family == 'dot':
                access = 'v[i+0]'
        pos = text.index(access, text.index('fn '+form+'('))+1
        line = text[:pos].count('\n')+1
        col = pos-text.rfind('\n', 0, pos)
        assert result.stderr.startswith(f'R007 {line}:{col} '.encode()), (result.stderr, line, col)
        assert got == prefix, (got, prefix)
        counts['traps'] += 1
    else:
        verify(kind, got, expected)
        counts['executions'] += 1
    digest.update(result.stdout+b'\0'+result.stderr+b'\0')
    return got


def control_module(kind, family):
    # Separate programs from the equality corpus. Here the binding either
    # has an observable consumer or can trap even if its value is unused.
    matrix_case = family == 'matrix'
    if matrix_case:
        update = ('var acc='+ZERO[kind]+'; for k in 0..4 { '
                  'acc=acc+x[k]*y[k*9+j]; } z[j]=acc;')
    else:
        update = 'z[j]=z[j]+factor*x[j];'
    move = update.replace('z[j]=', 'z[dest]=')
    forms = {
        'divzero': 'let spare=97/(s-j); '+update,
        'remzero': 'let spare=97%(s-j); '+update,
        'checkedread': 'let spare=x[9+j-s]; '+update,
        'ordered': 'print(j); let spare=97/(s-j); '+update,
        'live': 'let dest=j+s; '+move,
        'rebind': 'let prior=j+s+1; let dest=prior-1; '+move,
        'carried': 'let dest=cursor; cursor=cursor+1; '+move,
        'guarded': 'let limit=s-j; if limit>0 { let spare=97/limit; '+update+' }',
    }
    if matrix_case:
        forms['between'] = update.replace('for k', 'let spare=x[9+j-s]; for k')
        forms['inner'] = update.replace('acc=acc+', 'let spare=97%(s-k); acc=acc+')

    def cast(value):
        return value if kind == 'i64' else f'to_{kind}({value})'

    source, dispatch = [], []
    for i, (name, body) in enumerate(forms.items()):
        before = '' if matrix_case else 'let factor='+cast('2')+';'
        after = ''
        if name == 'carried':
            before += 'var cursor=s;'
            after = 'print(cursor);'
        source.append(f"""fn {name}(x:vec[{kind}],y:vec[{kind}],z:mut vec[{kind}],n:i64,s:i64)->unit {{
    {before}
    for j in 0..n {{ {body} }}
    {after}
}}""")
        dispatch.append(f'    if which=={i} {{ {name}(x,y,z,n,s); }}')
    source.append(f"""fn main(n:i64,s:i64,which:i64)->unit {{
    vec x:{kind}; vec y:{kind}; vec z:{kind};
    for i in 0..9 {{ vec_push(x,{cast('i+1')}); }}
    for i in 0..36 {{ vec_push(y,{cast('i+3')}); }}
    for i in 0..12 {{ vec_push(z,{cast('1000+i')}); }}
    print(91);
{chr(10).join(dispatch)}
    for i in 0..12 {{ print({output(kind,'z[i]')}); }}
}}""")
    return '\n'.join(source), list(forms)


def control_result(kind, family, name, n, s):
    prefix = [91]
    z = list(range(1000, 1012))
    for j in range(n):
        if name == 'ordered':
            prefix.append(j)
        if name in ('divzero', 'ordered', 'remzero') and j == s:
            return prefix, '%' if name == 'remzero' else '/'
        if name == 'inner' and 0 <= s < 4:
            return prefix, '%'
        if name in ('checkedread', 'between') and not 0 <= word(9+j-s) < 9:
            return prefix, 'x[9+j-s]'
        if name == 'guarded' and word(s-j) <= 0:
            continue
        dest = word(j+s) if name in ('live', 'rebind', 'carried') else j
        if not 0 <= dest < len(z):
            return prefix, 'z[dest]'
        # Exact integers here are small enough for either float format.
        if family == 'matrix':
            z[dest] = sum((k+1)*(9*k+j+3) for k in range(4))
        else:
            z[dest] = z[j]+2*(j+1)
    if name == 'carried':
        prefix.append(word(s+n))
    return prefix+[exported(kind, FP[kind].encode(v)) if kind in FP else v for v in z], ''


def controls(compiler, folder):
    counts, coverage, digest = Counter(), Counter(), sha256()
    for family, kind in [('matrix', 'i64'), ('matrix', 'f64'),
                         ('map', 'i64'), ('map', 'f32'), ('map', 'f64')]:
        text, names = control_module(kind, family)
        src = folder/('controls-'+family+'-'+kind+'.gy')
        src.write_bytes(text.encode('ascii'))
        for target in TARGETS:
            app = folder/(src.stem+'-'+target+suffix)
            opts = ['--target', target]
            checked = invoke([compiler, 'dev', 'check', src, '--json', *opts], folder)
            assert json.loads(checked.stdout)['ok']
            invoke([compiler, 'dev', 'build', src, '-o', app, *opts], folder)
            assert list(executable_ranges(app.read_bytes(), target))
            counts['accepted'] += 1
            if target != host:
                continue
            for which, name in enumerate(names):
                points = (0, 1, 2, 4, MIN, MAX) if name in ('live', 'carried', 'rebind') else (0, 3, 8, 9)
                # The empty invocation must not evaluate the initializer.
                for n, s in [(0, 0), *((9, p) for p in points)]:
                    case = (family, kind, name, n, s)
                    expected, trap = control_result(kind, family, name, n, s)
                    p = invoke([app, str(n), str(s), str(which)], folder, 2 if trap else 0, timeout=4)
                    got = list(map(int, p.stdout.splitlines()))
                    assert got == expected, (case, expected, got)
                    if trap:
                        code = 'R001' if trap in ('/', '%') else 'R007'
                        at = text.index(trap, text.index('fn '+name+'(')) + (1 if code == 'R007' else 0)
                        line = text[:at].count('\n')+1
                        col = at-text.rfind('\n', 0, at)
                        assert p.stderr.startswith(f'{code} {line}:{col} '.encode()), (case, line, col, p.stderr)
                        counts[code] += 1
                    else:
                        counts['executions'] += 1
                    coverage[name] += 1
                    digest.update(p.stdout+b'\0'+p.stderr+b'\0')
    return dict(counts=dict(counts), cases=dict(coverage), output=digest.hexdigest())


def exercise(compiler, folder, owner_only):
    tool = which('objdump')
    counts, failures, evidence = Counter(), [], {}
    digest = sha256()
    modules = [('owner', 'f32')]
    if not owner_only:
        modules.extend((family, kind) for family in ('matrix', 'dot', 'map')
                       for kind in ('i64', 'f32', 'f64'))
    for family, kind in modules:
        name = family+'-'+kind
        if family == 'owner':
            text, forms = owner()
        elif family == 'matrix':
            text, forms = matrix(kind)
        else:
            text, forms = vectors(kind, family)
        if family == 'map':
            # A zero factor would make an omitted term unobservable.
            initial = vector_result(kind, family, 'basic', 4, 0, 0, 0)
            assert data(kind)[6] and vector_result(kind, family, 'basic', 4, 0, 4, 0) != initial
        src = folder/(name+'.gy')
        src.write_bytes(text.encode('ascii'))
        for target in TARGETS:
            opts = ['--target', target]
            app = folder/(name+'-'+target+suffix)
            result = invoke([compiler, 'dev', 'check', src, '--json', *opts], folder)
            assert json.loads(result.stdout)['ok']
            invoke([compiler, 'dev', 'build', src, '-o', app, *opts], folder)
            result = invoke([compiler, 'inspect', src, '--symbols', *opts], folder)
            info = json.loads(result.stdout)
            assert info['target'] == target
            by_name = {f['name']: f['machine'] for f in info['functions']}
            image = app.read_bytes()
            ranges = list(executable_ranges(image, target))
            counts['accepted'] += 1
            for form in forms:
                m = by_name[form]
                lo, hi = (m['body'][k] for k in ('start', 'end'))
                assert any(a <= lo < hi <= b <= len(image) for a, b in ranges)
                key = '/'.join((target, name, form))
                try:
                    loops, groups = loop_evidence(tool, app, image, lo, hi)
                    facts, problems = plans(family, kind, form, m['ir'], loops, groups)
                except (ValueError, AssertionError, IndexError) as error:
                    raise AssertionError((key, str(error))) from error
                evidence[key] = facts
                if problems:
                    failures.append(dict(test=key, lost=problems, **facts))
                else:
                    counts['plans'] += 1
            if target != host:
                continue
            for args in cases(family):
                baseline = None
                for i, form in enumerate(forms):
                    cmd = (*args, i)
                    if family in ('map', 'dot'):
                        cmd = (args[0]*len(forms)+i, *args[1:])
                    try:
                        got = runtime(app, folder, text, family, kind, form, args, cmd, digest, counts)
                        if form == 'basic':
                            baseline = got
                        elif form not in ('effect', 'alias'):
                            assert baseline == got, 'different words for equivalent programs'
                            counts['equivalence'] += 1
                    except AssertionError as exc:
                        raise AssertionError((name, form, args, str(exc))) from exc
        if family == 'map':
            # Neither a shared owner nor a value of a different element
            # type permits a replacement. Check the actual rejection code.
            wrong = '1.0' if kind != 'f64' else 'to_f32(1)'
            for code, edit in [('S304', text.replace('v:mut vec', 'v:vec')),
                               ('S305', text.replace('v[i]+gain*x[i]', wrong))]:
                bad = folder/(name+'-'+code+'.gy')
                bad.write_bytes(edit.encode('ascii'))
                for target in TARGETS:
                    out = folder/(name+'-'+code+'-'+target+suffix)
                    opts = ['--target', target]
                    chk = invoke([compiler, 'dev', 'check', bad, '--json', *opts], folder, 1)
                    bld = invoke([compiler, 'dev', 'build', bad, '-o', out, *opts], folder, 1)
                    a, b = json.loads(chk.stdout), json.loads(bld.stdout)
                    assert not out.exists() and not a['ok'] and not b['ok']
                    assert a['code'] == b['code'] == code, (name, target, code, a, b)
                    counts['rejections'] += 1
    extra = {} if owner_only else controls(compiler, folder)
    return dict(host=host, compiler=sha256(compiler.read_bytes()).hexdigest(),
                passed=sum(counts.values())+sum(extra.get('counts', {}).values()),
                counts=dict(counts), controls=extra, output=digest.hexdigest(),
                decoder='GNU objdump' if tool else 'numeric fixture',
                plans=evidence, failed=len(failures), failures=failures)


def snapshot():
    files = {root/name for name in compiler_inputs()}
    files.update([root/'docs/spec-lock.json', root/'platform/distribution.txt'])
    files.update(p for p in (root/'tests').rglob('*') if p.is_file() and '__pycache__' not in p.parts)
    return {str(p.relative_to(root)): sha256(p.read_bytes()).hexdigest() for p in files}


def mutate(compiler, folder):
    before = snapshot()
    tree = folder/'private'
    copies, stages = {}, []
    try:
        copy_compiler(tree)
        source = tree/'src/collections.gy'
        raw = source.read_bytes()
        start = raw.index(b'fn owner_update(')
        end = raw.index(b'\n}', start)
        marker = b'types.element == IR_I64 || real_type(types.element)'
        fragment = raw[start:end]
        assert fragment.count(marker) == 1
        changed = fragment.replace(marker, b'types.element == IR_I64 || types.element == K_F64')
        for name, expected_exit in [('control', 0), ('mutant', 1), ('restored', 0)]:
            # Rebuild three distinct executable paths, including after the
            # original bytes are restored to the same private source file.
            exe = tree/(name+suffix)
            if name == 'mutant':
                source.write_bytes(raw[:start]+changed+raw[end:])
            if name == 'restored':
                source.write_bytes(raw)
            inputs = {item: sha256((tree/item).read_bytes()).hexdigest() for item in compiler_inputs()}
            edits = {item for item, value in inputs.items() if value != before[str(Path(item))]}
            assert edits == ({'src/collections.gy'} if name == 'mutant' else set()), (name, edits)
            build = invoke([compiler, 'rebuild', '-o', exe], tree, timeout=45)
            assert json.loads(build.stdout)['ok']
            assert (compiler.read_bytes() == exe.read_bytes()) == (name != 'mutant'), name
            p = subprocess.run([sys.executable, '-I', '-B', '-S', Path(__file__).resolve(),
                                '--owner-probe', '--compiler', exe], cwd=folder,
                               capture_output=True, timeout=25)
            assert p.returncode == expected_exit and not p.stderr, (name, p.returncode, p.stderr[-500:])
            row = json.loads(p.stdout)
            assert row['compiler'] == sha256(exe.read_bytes()).hexdigest()
            stages.append(dict(name=name, exit=p.returncode, source=inputs['src/collections.gy'],
                               compiler=row['compiler'], output=row['output'], counts=row['counts'],
                               passed=row['passed'], failed=row['failed'], elapsedMs=row['elapsedMs']))
            copies[name] = row
    finally:
        assert before == snapshot(), 'original inputs changed'
    control, mutant, restored = (copies[key] for key in ('control', 'mutant', 'restored'))
    assert not control['failed'] and control['output'] == mutant['output']
    assert {k: v for k, v in restored.items() if k != 'elapsedMs'} == {
        k: v for k, v in control.items() if k != 'elapsedMs'}
    for key in ('accepted', 'executions', 'equivalence'):
        assert control['counts'][key] == mutant['counts'][key] > 0
    lost = {entry['test']: entry['lost'] for entry in mutant['failures']}
    assert lost == {target+'/owner-f32/'+form: ['owner-schedule']
                    for target in TARGETS for form in ('basic', 'indices')}, lost
    assert mutant['failed'] == len(lost)
    fallback = {target: control['plans'][target+'/owner-f32/effect'] for target in TARGETS}
    for target, row in fallback.items():
        assert row['fallback'] == 'observable print' and row == mutant['plans'][target+'/owner-f32/effect']
    return dict(passed=len(stages), failed=0, host=host, originalFiles=len(before), fallback=fallback,
                controlExit=stages[0]['exit'], mutantExit=stages[1]['exit'], restoredExit=stages[2]['exit'],
                output=control['output'], lost=lost, stages=stages, decoder=control['decoder'],
                compiler={name: row['compiler'] for name, row in copies.items()})


def main():
    if not __debug__:
        raise RuntimeError('run with Python assertions enabled')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--owner-mutation', action='store_true', help='check one isolated f32 omission')
    mode.add_argument('--owner-probe', action='store_true', help='only the mixed-width store and effect controls')
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    start = monotonic()
    base = root/'build' if (root/'build').is_dir() else None
    with TemporaryDirectory(prefix='meta-numeric-', dir=base) as tmp:
        work = Path(tmp)
        result = mutate(compiler, work) if args.owner_mutation else exercise(compiler, work, args.owner_probe)
    result['elapsedMs'] = round((monotonic()-start)*1000)
    print(json.dumps(result, separators=(',', ':')))
    return int(bool(result['failed']))


if __name__ == '__main__':
    raise SystemExit(main())
