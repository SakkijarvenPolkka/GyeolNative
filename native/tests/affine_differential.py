"""RC3/RC4 development CLI differential for ordinary numeric vector indices.

No binary inspection. The public inspect flags describe the compiler plan.
Outputs and the first out-of-range source coordinate are checked separately.
Use the shipped nmh_loop_shapes.py for shape obligations.
"""
import argparse
import ast
from collections import Counter
from hashlib import sha256
import json
import operator
import os
from pathlib import Path
import random
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory


HOST = 'windows-x64' if os.name == 'nt' else 'linux-x64'


def sha(blob):
    return sha256(blob).hexdigest()


def signed(x):
    return (x + (1 << 63)) % (1 << 64) - (1 << 63)


def bits(kind, x):
    if kind == 'i64':
        return signed(x)
    return int.from_bytes(struct.pack('<f' if kind == 'f32' else '<d', x),
                          'little', signed=kind == 'f64')


def run(args, cwd):
    env = {'PATH': '', 'LC_ALL': 'C'}
    if os.name == 'nt':
        env.update({k: os.environ[k] for k in ('SystemRoot', 'windir') if k in os.environ})
    return subprocess.run([str(a) for a in args], cwd=cwd, env=env,
                          capture_output=True, timeout=12)


def cli(cc, cwd, *args):
    p = run([cc, 'dev', *args], cwd)
    if p.returncode or p.stderr:
        raise AssertionError((args, p.returncode, p.stdout[:360], p.stderr[:160]))
    data = json.loads(p.stdout)
    if not data.get('ok') or data.get('certified') is True:
        raise AssertionError((args, data))
    if args[0] in ('check','build'):
        assert data['mode']=='development' and data['certified'] is False
    return data


def forms(k):
    # A change of parenthesization, scaling or symbol names may not change
    # the selected addresses. Different symbols may coincide for some inputs.
    return [
        ('i', 'i'),
        ('i+s', 's+i'),
        ('((i+s)+t)-t', 's+i'),
        (f'{k}*i-i*{k-1}', 'i'),
        (f'(i*{k}+s)-{k-1}*i', 's+i'),
        ('i+(s+t)', '(t+s)+i'),
        ('i+((s+t)-s)', 'i+t'),
        (f'i+({k}*s-s*{k-1})', 'i+s'),
        ('i+s', 'i+t'),
        ('i+s', 'i+(s+1)'),
        ('(i-t)+(s+t)', 'i+s'),
        ('(s-i)+(i+i)', 's+i'),
        ('i+(s+(t-t))', 'i+s'),
        ('i+(s+t)', 'i+(s-t)'),
        ('(i+s)+t', 'i+(s+t)'),
        ('(i+s)+t', 't+(s+i)'),
        ('(i-s)+t', 'i+(t-s)'),
        ('(i+1)+2', 'i+3'),
        (f'(i+s*{k})+t', f'i+(t+{k}*s)'),
        (f'(i+t)-s*{k}', f'(t-{k}*s)+i'),
        ('(i+s)+t', '(i+s)-t'),
    ]


def extra_forms(k, rng, count):
    """Build new expressions by exact ring identities and dependency changes."""
    pairs = []
    for _ in range(count):
        a,b = rng.sample(('s','t'),2)
        index = f'(i{rng.choice(("+", "-"))}{a})'
        x = index
        for _ in range(2):
            u = rng.choice(('i', a, b, str(k)))
            x = rng.choice((f'(({x}+{u})-{u})', f'({u}+({x}-{u}))',
                            f'(({x}-{u})+{u})', f'({x}+({u}-{u}))'))
        # Give one load an extra dependency in some cases. The independent
        # source model, not the transform selection, determines the plan.
        if rng.getrandbits(1):
            index = f'({index}+{b})'
        pairs.append((x,index))
    for a,b in [('s','t'),('t','s')]:
        pairs.extend([(f'(i+{a}*{k})+{b}', f'i+({b}+{k}*{a})'),
                      (f'({a}+i)*{k}-({a}+i)*{k-1}', f'{a}+i'),
                      (f'({b}+i)-{k}*{a}', f'({b}-{k}*{a})+i')])
    return list(dict.fromkeys(pairs))


def generate(model, kind, k, size, salt, extra=0):
    rng = random.Random(salt)
    axes = dict(counter='i', symbols=('s', 't'))
    width = 32 if kind == 'f32' else 64
    pairs = extra_forms(k,rng,extra) if extra else forms(k)
    kernels, dispatch = [], []
    # The reference and a true mutant differ in one symbolic dependency.
    # Equal input values can conceal the mutation. Require a separating input.
    ref = dict(body='z[i]=x[(i+s)-s]+w[i]+x[i];', pair='control')
    bad = dict(body='z[i]=x[(i+s)-t]+w[i]+x[i];', pair='mutant')
    records = [dict(body=f'z[i]=x[{a}]+w[i]+x[{b}];') for a,b in pairs]
    records += [
        ref, bad,
        dict(body='z[i+s]=z[i]+w[i]+z[(i+t)-t];'),
        dict(body='z[i]=x[i*i]+w[i];', outside='nonlinear'),
        dict(body='z[i]=x[i*s+t];', outside='dynamic multiplier'),
        dict(body='z[i]=x[(i*s+t)+i-i];', outside='dynamic multiplier'),
        dict(body='z[i]=x[i+u]+w[i]; u=u+1;', bindings={'u':'s'}, outside='mutable symbol'),
        dict(body='z[i]=x[(i+s)+t]+w[i];'),
    ]
    rng.shuffle(records)
    for r in records:
        try:
            req = model.classify(r['body'], widths=dict(z=width,x=width,w=width),**axes)
        except ValueError as e:
            if 'outside' not in r or e.args[0][0]!='unclassified index':
                raise
            r.update(model='outside',reason=r['outside'])
        else:
            assert 'outside' not in r
            r.update(model='fallback' if req.fallback else 'unit',reason=req.fallback)
    for selector, r in enumerate(records):
        symbol = 'kernel_' + format(rng.getrandbits(60), 'x')
        r.update(symbol=symbol, selector=selector)
        header = (f'fn {symbol}(x:vec[{kind}],w:vec[{kind}],z:mut vec[{kind}],'
                  'n:i64,s:i64,t:i64)->unit {')
        local = ''.join(f'var {u}={v};' for u,v in r.get('bindings',{}).items())
        line = '    for i in 0..n { '+r['body']+' }'
        r['line'] = len(kernels)+3
        r['bodyColumn'] = line.index(r['body'])+1
        kernels.extend((header, local, line, '}'))
        dispatch.append(f'    if c=={selector} {{ {symbol}(x,w,z,n,s,t); }}')
    def cast(v):
        return v if kind == 'i64' else f'to_{kind}({v})'
    view = 'z[j]' if kind == 'i64' else f'{kind}_bits(z[j])'
    main = ['fn main(c:i64,n:i64,s:i64,t:i64)->unit {',
            f'    vec x:{kind}; vec w:{kind}; vec z:{kind};',
            f'    for j in 0..{size} {{ vec_push(x,{cast("3*j+1")}); '
            f'vec_push(w,{cast("5*j+2")}); vec_push(z,{cast("j-7")}); }}',
            *dispatch, f'    for j in 0..{size} {{ print({view}); }}', '}']
    return ('\n'.join(kernels+main)+'\n').encode(), records


class Bounds(Exception):
    pass


def oracle(r, kind, size, n, s, t):
    """Interpret the generated source's index expressions directly.

    There is no linearization, expression matching, register model or use
    of compiler data here. Evaluate RHS before store, including aliasing.
    """
    statements = ast.parse(r['body']).body
    scalars = {'s':s, 't':t, **{k: {'s':s, 't':t}[v] for k,v in r.get('bindings',{}).items()}}
    vectors = {'x':[3*j+1 for j in range(size)], 'w':[5*j+2 for j in range(size)],
               'z':[j-7 for j in range(size)]}

    def loc(node):
        assert isinstance(node.value,ast.Name)
        vec = vectors[node.value.id]
        at = value(node.slice)
        if not 0 <= at < len(vec):
            raise Bounds(r['bodyColumn']+node.value.end_col_offset)
        return vec, at

    def value(node):
        if isinstance(node,ast.Name):
            return scalars[node.id]
        if isinstance(node,ast.Constant) and type(node.value) is int:
            return node.value
        if isinstance(node,ast.Subscript):
            vec, at = loc(node)
            return vec[at]
        if not isinstance(node,ast.BinOp):
            raise ValueError(ast.dump(node))
        a,b = value(node.left),value(node.right)
        op = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul}[type(node.op)]
        z = op(a,b)
        # Generated floating expressions use exact, small integer operands.
        # No float comparison is inferred from a compiler rounding decision.
        if kind!='i64' and any(isinstance(u,ast.Subscript) for u in ast.walk(node)):
            assert abs(z) <= (1<<24)
            return z
        return signed(z)

    try:
        for i in range(n):
            scalars['i'] = i
            for st in statements:
                assert isinstance(st,ast.Assign)
                target, = st.targets
                got = value(st.value)
                if isinstance(target,ast.Name):
                    scalars[target.id]=got
                else:
                    vec, at = loc(target)
                    vec[at]=got
    except Bounds as fault:
        return (2,b'',f'R007 {r["line"]}:{fault.args[0]} '.encode())
    values = ''.join(f'{bits(kind,v)}{os.linesep}' for v in vectors['z'])
    return (0,values.encode(),b'')


def points(size,k):
    low, high = -(1 << 63), (1 << 63)-1
    return [(-1, low, high), (0, high, low), (1, 0, 0), (size//2, 1, 2),
            (size-3, 2, 1), (size-1, 1, 0), (size, 0, 0), (size+1, 0, 0),
            (size//2, -1, 2), (size//2, high, low), (size//2, low, low),
            (size//2, high, high), (size//2, 1, 2-k), (size//2, 1, k+1),
            (size, -1, size-1), (size//2, -1, k+1)]


def measure(cc, target, kind, source, records, size, inputs, root):
    path = root/'vector.gy'
    path.write_bytes(source)
    target_args = ('--target',target)
    cli(cc, root, 'check',path,'--json',*target_args)
    metrics = cli(cc, root, 'inspect',path,'--symbols',*target_args)
    assert metrics['target']==target
    table = {f['name']: f['machine']['ir'] for f in metrics['functions']}
    exe = root/('sample.exe' if os.name == 'nt' else 'sample')
    cli(cc, root, 'build',path,'-o',exe,*target_args)
    assert exe.is_file()
    rows, tally, errors = [], Counter(), []
    twins = {}
    for r in records:
        info = table[r['symbol']]
        packed = bool(info['flags'] & 4)
        item = dict(symbol=r['symbol'], scheduled=info['scheduledLoops'], packed=packed)
        rows.append(item)
        if target!=HOST:
            continue
        observed = sha256()
        item['checks'] = []
        for n,s,t in inputs:
            args = [r['selector'],n,s,t]
            code, output, first = oracle(r,kind,size,n,s,t)
            p = run([exe,*args],root)
            if p.returncode!=code or p.stdout!=output or (
                    not p.stderr.startswith(first) if first else bool(p.stderr)):
                errors.append(dict(args=args, symbol=r['symbol'], expected=[code,output[:96].decode(),first.decode()],
                                   actual=[p.returncode,p.stdout[:96].decode(),p.stderr[:96].decode()]))
                continue
            tally['outOfBounds' if code else 'values'] += 1
            observed.update(json.dumps(args).encode()+b'\0'+p.stdout+b'\0'+p.stderr)
            item['checks'].append(first.decode().strip() if code else 'values')
            if 'pair' in r and code == 0:
                twins.setdefault((n,s,t),{})[r['pair']] = p.stdout
        item['observationSHA256'] = observed.hexdigest()
    witness=None
    if target==HOST:
        for inputs, pair in twins.items():
            if len(pair)==2 and pair['control']!=pair['mutant']:
                witness=dict(inputs=inputs,outputs={k:v.decode().splitlines() for k,v in pair.items()})
                break
        if not witness:
            errors.append('No input separated the symbolic mutant from its control')
    return dict(image=sha(exe.read_bytes()), observations=rows, passed=dict(tally), failures=errors, witness=witness)


def main():
    if not __debug__:
        raise SystemExit('Run without -O')
    p = argparse.ArgumentParser()
    p.add_argument('reference',type=Path,help='trusted RC3 executable')
    p.add_argument('candidate',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--factor',type=int,required=True)
    p.add_argument('--size',type=int,required=True)
    p.add_argument('--salt',type=int,required=True)
    p.add_argument('--extra',type=int,default=0,help='Use a new algebraic input family')
    p.add_argument('--kinds',nargs='+',choices=('f32','f64','i64'),default=['f32','f64','i64'])
    p.add_argument('--targets',nargs='+',choices=('linux-x64','windows-x64'),default=['linux-x64','windows-x64'])
    a = p.parse_args()
    if not (2 <= a.factor < 1<<62 and 8 <= a.size <= 18):
        p.error('Choose a positive factor >= 2 below 2**62, and a small size from 8 to 18')
    base = Path(__file__).resolve().parents[1]
    tools = {'rc3':a.reference.resolve(strict=True),'candidate':a.candidate.resolve()}
    sys.path.insert(0,str(base/'tests'))
    import nmh_loop_shapes as model
    model.obligations()
    a.output.mkdir(parents=True, exist_ok=False)
    report = dict(factor=a.factor, size=a.size, salt=a.salt, extra=a.extra,
                  modelSHA256=sha((base/'tests/nmh_loop_shapes.py').read_bytes()),
                  tools={k:sha(v.read_bytes()) for k,v in tools.items()}, cases=[], failures=[], inputs=points(a.size,a.factor))
    for kind in a.kinds:
        source, records = generate(model,kind,a.factor,a.size,a.salt,a.extra)
        (a.output/(kind+'.gy')).write_bytes(source)
        result = dict(kind=kind, sourceSHA256=sha(source), records=records, targets={})
        report['cases'].append(result)
        for target in a.targets:
            results = {}
            result['targets'][target]=results
            for label,cc in tools.items():
                with TemporaryDirectory() as tmp:
                    m=measure(cc,target,kind,source,records,a.size,report['inputs'],Path(tmp))
                results[label]=m
                if m['failures']:
                    report['failures'].append([kind,target,label,len(m['failures'])])
            trends=Counter()
            for r,b,c in zip(records, results['rc3']['observations'],results['candidate']['observations']):
                assert r['symbol']==b['symbol']==c['symbol']
                trends[(b['packed'],c['packed'])]+=1
                packed = kind!='i64' and r['model']=='unit'
                if target==HOST and b['observationSHA256']!=c['observationSHA256']:
                    report['failures'].append([kind,target,r['body'],'runtime differential'])
                if c['packed'] != packed or (b['packed'] and not c['packed']) or (c['packed'] and not c['scheduled']):
                    report['failures'].append([kind,target,r['body'],b,c,packed])
            print(kind,target,dict(trends),results['candidate']['passed'])
    (a.output/'observations.json').write_text(json.dumps(report,indent=2)+'\n')
    print('failures',len(report['failures']),report['failures'][:3])
    return int(bool(report['failures']))


if __name__ == '__main__':
    raise SystemExit(main())
