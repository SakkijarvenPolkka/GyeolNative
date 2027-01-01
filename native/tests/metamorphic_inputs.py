"""Small generated Gyeol programs and independent bit/first-fault oracles."""
from functools import lru_cache
from random import Random
import re

import f32_scalar as single
import f64_rounding_oracle as double
from vec_numeric_loops import MIN, MAX, word

KINDS = ('i64', 'f64', 'f32')
REAL = {'f32': single, 'f64': double}
INSIDE = ('row_before', 'row_after', 'unused_before', 'unused_after')
VECTORS = ('read', 'write', 'copy', 'scale', 'update', 'axpy', 'feedback')
LENGTH = 19


def zero(kind):
    return {'f32': 'to_f32(0)', 'f64': '0.0', 'i64': '0'}[kind]


def bits(kind, value):
    return value if kind == 'i64' else f'{kind}_bits({value})'


def signed(kind, x):
    return x if kind == 'f32' else word(x)


def values(kind, seed):
    if kind == 'i64':
        finite = [0, MIN, 1, MAX, -1, 7, -9, (1 << 33)+1, *range(11, 19)]
        edges = [word((i+1)*(MAX-17)) for i in range(16)]
        cancel = [MAX, 1, -MAX, 1, 1]
    else:
        t = REAL[kind]
        s, one, p = t.SIGN, t.ONE, 23 if kind == 'f32' else 52
        large = one + ((p+1) << p)
        finite = [0, s, one, s+one, one+1, one-1, 1, s+1, (1 << p)-1, 1 << p,
                  one-(1 << p), one+(1 << p), large, s+large, s+one-1, one+3]
        edges = [t.INF, s+t.INF, t.INF+11, t.NAN+45, t.INF-1, s+t.INF-1,
                 t.NAN+s+5, s+t.INF+3, *finite[:8]]
        cancel = [large, one, large+s, one, one]
    rng = Random(seed)
    rng.shuffle(finite)
    rng.shuffle(edges)
    return finite + edges + cancel


def sample(data, i, side, mode):
    if mode == 4:
        return data[36 if side else 32+(i & 3)]
    return data[((13*i+7*side) & 15) + (16 if mode == 1 else 0)]


def helpers(kind, data):
    table = ','.join(str(signed(kind, x)) for x in data)
    cast = 'x' if kind == 'i64' else f'{kind}_from_bits(x)'
    return f"""const RAW=[{table}];
fn sample(i:i64,side:i64,mode:i64)->{kind} {{
    var x=RAW[(13*i+7*side)&15];
    if mode==1 {{ x=RAW[16+((13*i+7*side)&15)]; }}
    if mode==4 {{
        x=RAW[32+(i&3)];
        if side!=0 {{ x=RAW[36]; }}
    }}
    return {cast};
}}
"""


@lru_cache(maxsize=32768)
def product(kind, x, y):
    if kind == 'i64':
        return word(x*y)
    return (single.product if kind == 'f32' else double.mul)(x, y)


@lru_cache(maxsize=32768)
def add(kind, x, y):
    return word(x+y) if kind == 'i64' else REAL[kind].add(x, y)


def fault(text, name, last=False):
    # ASCII source. R007 points at '['. RHS checks can precede a bad store.
    kernel = text.split('fn main(')[0]
    sites = list(re.finditer(r'\b'+name+r'\[', kernel))
    at = sites[-1 if last else 0].end()-1
    return 'R007 %d:%d array index out of range\n' % (
        kernel.count('\n', 0, at)+1, at-kernel.rfind('\n', 0, at))


def matrix_cases(seed):
    # The runtime arguments vary independently of the compiled schedules.
    shapes = [(0, 3, 9), (2, 0, 9), (2, 3, 0), (1, 1, 1), (2, 3, 7),
              (3, 9, 8), (2, 17, 9), (1, 7, 15), (2, 5, 16), (1, 6, 17),
              (1, 31, 31), (1, 32, 32), (1, 33, 33)]
    shapes += [(1, d, n) for d, n in zip((3, 5, 4, 3, 33, 5), (255, 256, 257, 511, 512, 513))]
    rng = Random(seed)
    shapes += [(rng.randrange(1, 4), rng.randrange(1, 18), rng.randrange(8, 40)) for _ in range(3)]
    return [(*shape, 0) for shape in shapes] + [
        (2, 5, 9, 1), (1, 3, 16, 1), (1, 4, 17, 4),
        (1, 4, 8, 2), (1, 3, 9, 2), (1, 4, 8, 3), (1, 3, 9, 3)]


def layouts(kind):
    yield from ('direct', 'hoisted', 'renamed', 'commute_index', 'decl_ab', 'decl_ba',
                'padding', 'unused_outer', 'live_outer', *INSIDE, 'ikj', 'alias', 'pressure')
    if kind == 'i64':
        yield from ('commute_product', 'commute_sum')


def matrix(kind, layout, data, seed):
    # Keep the exact FP multiplication operands, +0 seed, k order and rounding
    # steps. Only wrapping integer products and sums may exchange operands.
    pad = 1 + seed % 5 if layout == 'padding' else 0
    x, y, z = 'a[i*d+k]', 'b[k*n+j]', 'c[i*n+j]'
    outer = before = after = observe = ''
    if layout == 'hoisted':
        outer, x = 'let row=i*d;', 'a[row+k]'
    if layout == 'commute_index':
        x, y, z = 'a[k+d*i]', 'b[j+n*k]', 'c[j+n*i]'
    if layout in ('decl_ab', 'decl_ba', 'padding'):
        decl = [f'let row=i*d+{pad};', f'let dest=i*n+{pad};']
        outer = ' '.join(decl[::-1] if layout == 'decl_ba' else decl)
        x, z = 'a[row+k]', 'c[dest+j]'
    if layout in ('unused_outer', 'live_outer', 'pressure'):
        count = 34 if layout == 'pressure' else 1 + seed % 7
        outer = ' '.join(f'let unused{p}=i+{p};' for p in range(count))
        if layout != 'unused_outer':
            observe = ' '.join(f'assert(unused{p}==i+{p});' for p in range(count))
    if layout in INSIDE:
        binding = 'let unused=i*d;'
        if layout.startswith('row'):
            binding, x = 'let row=i*d;', 'a[row+k]'
        if layout.endswith('before'):
            before = binding
        else:
            after = binding
    if layout == 'alias':
        x = 'c[i*n+k]'
    p = f'{y}*{x}' if layout == 'commute_product' else f'{x}*{y}'
    expr = p+'+total' if layout == 'commute_sum' else 'total+'+p
    loop = f"""for j in 0..n {{
            {before}
            var total={zero(kind)};
            {after}
            for k in 0..d {{ total={expr}; }}
            {z}=total;
        }}"""
    if layout == 'ikj':
        loop = f"""for k in 0..d {{
            let left={x};
            for j in 0..n {{ {z}={z}+left*{y}; }}
        }}"""
    initial = 'sample(i,0,mode)' if layout == 'alias' else zero(kind)
    code = f"""fn reduce(a:vec[{kind}],b:vec[{kind}],c:mut vec[{kind}],m:i64,d:i64,n:i64)->unit {{
    for i in 0..m {{
        {outer}
        {loop}
        {observe}
    }}
}}
"""
    if layout == 'renamed':
        names = dict(reduce='combine', a='image', b='weights', c='result', j='col',
                     k='depth', i='row', total='running')
        code = re.sub(r'\b\w+\b', lambda m: names.get(m[0], m[0]), code)
    fn = 'combine' if layout == 'renamed' else 'reduce'
    return fn, pad, code + helpers(kind, data) + f"""fn main(m:i64,d:i64,n:i64,mode:i64)->unit {{
    vec a:{kind}; vec b:{kind}; vec c:{kind};
    var ny=d*n; var nz=m*n;
    if mode==2 {{ ny=ny-1; }}
    if mode==3 {{ nz=nz-1; }}
    for i in 0..{pad} {{ vec_push(a,sample(i,2,mode)); vec_push(c,sample(i,2,mode)); }}
    for i in 0..m*d {{ vec_push(a,sample(i,0,mode)); }}
    for i in 0..ny {{ vec_push(b,sample(i,1,mode)); }}
    for i in 0..nz {{ vec_push(c,{initial}); }}
    if mode!=3 {{ vec_push(c,sample(nz,2,mode)); }}
    {fn}(a,b,c,m,d,n);
    for i in 0..vec_len(c) {{ print({bits(kind,'c[i]')}); }}
}}
"""


def matrix_oracle(kind, data, args, text, pad, layout):
    m, d, n, mode = args
    if mode in (2, 3):
        name = ('weights' if mode == 2 else 'result') if layout == 'renamed' else ('b' if mode == 2 else 'c')
        return fault(text, name, layout == 'ikj' and mode == 3)
    alias = layout == 'alias'
    out = [sample(data, i, 0, mode) if alias else 0 for i in range(m*n)]
    for i in range(m):
        for j in range(n):
            v = 0
            for k in range(d):
                x = out[i*n+k] if alias else sample(data, i*d+k, 0, mode)
                y = sample(data, k*n+j, 1, mode)
                v = add(kind, v, product(kind, x, y))
            out[i*n+j] = v
    return [sample(data, i, 2, mode) for i in range(pad)] + out + [sample(data, m*n, 2, mode)]


def vector_cases():
    return [(n, start, mode) for n, start in [
        (0, MIN), (-1, MAX), (1, 0), (2, 1), (7, 3), (8, 1), (9, 2),
        (15, 1), (16, 3), (17, 0), (19, 0), (20, 0), (1, -1), (2, MAX)]
        for mode in (0, 1)]


def vector(kind, op, reverse, data):
    index = 'i+start' if reverse else 'start+i'
    decl = ['let start=s;', 'let limit=n;']
    setup = ' '.join(decl[::-1] if reverse else decl)
    dst = f'z[{index}]'
    actions = {
        'read': f'acc=acc+x[{index}]*y[i];',
        'write': f'{dst}=value;',
        'copy': f'{dst}=x[i];',
        'scale': f'{dst}=x[i]*y[i];',
        'axpy': f'{dst}={dst}+factor*x[i];',
        'update': f'{dst}={dst}+x[i]*y[i];',
        'feedback': f'z[{index}+1]={dst}+x[i]*y[i];',
    }
    if op == 'write':
        setup += ' let value=x[0];'
    elif op == 'axpy':
        setup += ' let factor=y[0];'
    elif op == 'read':
        setup += f' var acc={zero(kind)};'
    result = 'acc' if op == 'read' else zero(kind)
    return f"""fn transform(x:vec[{kind}],y:vec[{kind}],z:mut vec[{kind}],n:i64,s:i64)->{kind} {{
    {setup}
    for i in 0..limit {{ {actions[op]} }}
    return {result};
}}
""" + helpers(kind, data) + f"""fn main(n:i64,s:i64,mode:i64)->unit {{
    vec x:{kind}; vec y:{kind}; vec z:{kind};
    for i in 0..{LENGTH} {{
        vec_push(x,sample(i,0,mode));
        vec_push(y,sample(i,1,mode));
        vec_push(z,sample(i,2,mode));
    }}
    let v=transform(x,y,z,n,s);
    print({bits(kind,'v')});
    for i in 0..{LENGTH} {{ print({bits(kind,'z[i]')}); }}
}}
"""


def vector_oracle(kind, data, args, text, op):
    n, start, mode = args
    x, y, z = [[sample(data, i, side, mode) for i in range(LENGTH)] for side in range(3)]
    acc = 0
    for i in range(n):
        j = word(start+i)
        if op == 'read':
            if not 0 <= j < LENGTH:
                return fault(text, 'x')
            if i >= LENGTH:
                return fault(text, 'y')
            acc = add(kind, acc, product(kind, x[j], y[i]))
            continue
        # The index expression is evaluated once. A checked RHS access
        # precedes the destination bounds check on an ordinary store.
        if op in ('update', 'axpy', 'feedback') and not 0 <= j < LENGTH:
            return fault(text, 'z', last=True)
        if op != 'write' and i >= LENGTH:
            return fault(text, 'x')
        dest = word(j + (op == 'feedback'))
        if not 0 <= dest < LENGTH:
            return fault(text, 'z')
        if op == 'write':
            z[dest] = x[0]
        elif op == 'copy':
            z[dest] = x[i]
        else:
            v = product(kind, y[0], x[i]) if op == 'axpy' else product(kind, x[i], y[i])
            z[dest] = v if op == 'scale' else add(kind, z[j], v)
    return [acc] + z
