"""Exercise nmh:data on independently varied interval coordinates and inactive data."""
import argparse
import hashlib
import json
from pathlib import Path
import random
import secrets
import subprocess as sp
import sys
from tempfile import TemporaryDirectory


HOST = 'windows-x64' if sys.platform == 'win32' else 'linux-x64'
TARGETS = ('windows-x64', 'linux-x64')
SUFFIX = '.exe' if sys.platform == 'win32' else ''


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def invoke(root, *args, status=0):
    p = sp.run(args, cwd=root, stdin=sp.DEVNULL, capture_output=True, timeout=120)
    assert p.returncode == status and not p.stderr, (args, p.returncode, p.stdout[:600], p.stderr[:300])
    return p.stdout


def interval(rng, index):
    # Place the opening and closing coordinates on different axes. Reordering
    # both intervals must preserve their intersection, including empty ranges.
    low = rng.randint(-45, 45)
    high = low + rng.randint(420, 2300)
    axes = list(range(4))
    rng.shuffle(axes)
    if index == 0:
        axes.sort()
    a, b, c, d = axes
    names = [f'p{i}' for i in range(len(axes))]
    body = f'max(0,min({names[b]},{names[d]})-max({names[a]},{names[c]}))'
    formula = f'max(0,sub(min(x{d},x{b}),max(x{c},x{a})))'
    limits = [(low, high)] * len(axes)
    points = []
    for pair in [(low,high,low,high),(low,high,low+1,high),(low,low+1,low+1,high),
                 (high,low,low,high),(low,high-1,low+1,high)]:
        p = [None] * len(axes)
        for i, value in zip(axes, pair):
            p[i] = value
        points.append(p)
    for _ in range(14):
        points.append([rng.randint(low,high) for _ in axes])
    # Count individual units common to both ranges, independently of min/max lowering.
    def answer(point):
        return len(set(range(point[a],point[b])).intersection(range(point[c],point[d])))
    return names, limits, body, formula, [(p,answer(p)) for p in points]


def source(name, names, limits, body, formula):
    args = ','.join(f'{k}:i64' for k in names)
    bounds = ' '.join(f'range{i}:{a} {b}' for i,(a,b) in enumerate(limits))
    return (f'@spec {{ {bounds} proof:symbolic nmh:data result:{formula} }}\n'
            f'fn {name}({args})->i64 {{ return {body}; }}\n'
            f'fn main({args})->i64 {{ return {name}({",".join(names)}); }}\n')


def exercise(root, cc, verifier, seed):
    rng = random.Random(seed)
    rows = []
    refused = []
    good = dict(ok=True, certified=False, mode='development')
    for index in range(5):
        names, limits, body, formula, points = interval(rng,index)
        symbol = 'rangevalue' + str(rng.randrange(1000000))
        text = source(symbol, names, limits, body, formula)
        tmp = root / str(index)
        tmp.mkdir()
        unit = tmp / 'input.gy'
        unit.write_bytes(text.encode())
        item = dict(unit=digest(unit), bounds=limits, objects={})
        assert json.loads(invoke(tmp,cc,'dev','check',unit.name,'--json')) == good
        for target in TARGETS:
            obj = tmp/(target+'.o')
            proof = tmp/(target+'.json')
            for verb, file in [('proof',proof),('object',obj)]:
                output = invoke(tmp,cc,'dev',verb,unit.name,'--target',target,'-o',file.name)
                assert json.loads(output) == good and file.is_file(), output
            checked = json.loads(invoke(tmp,verifier,proof.name,'--object',obj.name))
            assert checked['objectSha256']==digest(obj) and checked['proofSha256']==digest(proof)
            assert checked['ok'] and checked['scope']=='scalar-arithmetic'
            leaf, = checked['exports']
            assert leaf['symbol']==symbol and leaf['arithmetic']=='bitvector'
            item['objects'][target] = digest(obj)
        image = tmp/('sample'+SUFFIX)
        assert json.loads(invoke(tmp,cc,'dev','build',unit.name,'-o',image.name)) == good
        assert not Path(str(image)+'.gyeol.json').exists()
        for point, answer in points:
            raw = invoke(tmp,image,*map(str,point))
            assert raw == (str(answer)+('\r\n' if SUFFIX else '\n')).encode(), (point, raw, answer)
        item.update(executions=len(points), image=digest(image))
        rows.append(item)
        # A positive data witness must not bypass the full arithmetic proof.
        wrong = source(symbol, names, limits, f'({body})+1', formula)
        unit.write_bytes(wrong.encode())
        for target in TARGETS:
            out = tmp/('wrong-'+target+'.json')
            result = json.loads(invoke(tmp,cc,'dev','proof',unit.name,'--target',target,'-o',out.name,status=1))
            assert not result['ok'] and result['code']=='S324' and not out.exists(), result
            refused.append(result['code'])
    # Constant within each active route. A branch or a masked input is
    # insufficient to grant a witness, even when the whole range is large.
    for index, body in enumerate(('x-x','(x^x)&y','max(x,y)-max(y,x)')):
        unit = root/f'inert{index}.gy'
        unit.write_bytes(source('fixed',['x','y'],[(-5000,5000)]*2,body,'0').encode())
        for target in TARGETS:
            out = root/(unit.stem+'-'+target+'.o')
            result = json.loads(invoke(root,cc,'dev','object',unit.name,'--target',target,'-o',out.name,status=1))
            assert not result['ok'] and result['code']=='S350' and not out.exists(), result
            assert 'nmh' in result['message'].lower(), result
            refused.append(result['code'])
    return dict(ok=True, host=HOST, seed=seed, compiler=digest(cc), verifier=digest(verifier), cases=rows,
                checked=sum(len(r['objects']) for r in rows), executions=sum(r['executions'] for r in rows),
                wrong=refused.count('S324'), inert=refused.count('S350'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--verifier', type=Path, required=True)
    parser.add_argument('--seed', type=int)
    args = parser.parse_args()
    if not __debug__:
        parser.error('assertions are required')
    seed = secrets.randbits(64) if args.seed is None else args.seed
    with TemporaryDirectory() as folder:
        print(json.dumps(exercise(Path(folder),args.compiler.resolve(strict=True),
                                  args.verifier.resolve(strict=True),seed)))
