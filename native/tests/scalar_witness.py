"""Check live data witnesses against a finite, independently partitioned model."""
import argparse
from collections import defaultdict
from itertools import product
import json
import os
from pathlib import Path
from random import Random
import secrets
import subprocess
from tempfile import TemporaryDirectory

WIN = os.name == 'nt'
HOST = 'windows-x64' if WIN else 'linux-x64'
EXE = 'value.exe' if WIN else 'value'


def examples(rng, start, size, bias):
    inputs = list(range(start, start+size))
    sequence = inputs.copy()
    rng.shuffle(sequence)
    ref = f'add(mul(x0,x0),{bias})'
    direct = f'x*x+{bias}'
    square = {x: x**2+bias for x in inputs}
    one = {(x,): square[x] for x in inputs}

    def table(order, render):
        return ''.join(f'if x=={k} {{ return {render(k)}; }} ' for k in order[:-1]) + 'return '+render(order[-1])+';'

    def case(name, body, route, reference=ref, expected=one, extra='', mode='exhaustive', policy=True, mutate=False):
        arity = len(next(iter(expected)))
        axes = [sorted({p[i] for p in expected}) for i in range(arity)]
        assert sorted(expected) == list(product(*axes))
        assert all(a == list(range(a[0], a[-1]+1)) for a in axes)
        witnesses = defaultdict(set)
        for key, value in expected.items():
            witnesses[route(*key)].add(value)
        evidence = any(len(values)>1 for values in witnesses.values())
        ranges = ' '.join(f'range{i}:{a[0]} {a[-1]}' for i, a in enumerate(axes))
        params = ','.join(name+':i64' for name in 'xy'[:arity])
        strict = 'nmh:data ' if policy else ''
        code = (f'@spec {{ {ranges} proof:{mode} {strict}result:{reference} }}\n'
                f'fn calculate({params})->i64 {{ {body} }}\n'+extra)
        if mode != 'portable':
            code += f'fn main({params})->i64 {{ return calculate({",".join("xy"[:arity])}); }}\n'
        reject = 'S324' if mutate else 'S350' if policy and not evidence else ''
        return name, code, expected, reject, mode

    def fixed(*args):
        return ()

    def selection(x):
        return x

    literals = table(sequence, lambda k: str(square[k]))
    yield case('word', f'return {direct};', fixed)
    yield case('portable-word', f'return {direct};', fixed, mode='portable')
    yield case('optional', literals, selection, policy=False)
    yield case('constants', literals, selection)
    yield case('zero', table(sequence, lambda k: f'{square[k]}+(x-x)'), selection)
    yield case('offset', table(sequence, lambda k: f'{square[k]}+(x-({k}))'), selection)
    yield case('xor', table(sequence[::-1], lambda k: f'{square[k]}^(x^({k}))'), selection)
    yield case('last', table(sequence, lambda k: direct if k==sequence[-1] else str(square[k])), selection)
    yield case('masked-let', 'let tmp=x+x; let factor=2; return tmp-x*factor+'+str(bias)+';',
               fixed, str(bias), {(x,):bias for x in inputs})
    yield case('portable-masked', 'return (x+x)-2*x+'+str(bias)+';', fixed, str(bias),
               {(x,):bias for x in inputs}, mode='portable')
    yield case('split', f'if x<{start+1} {{return {direct};}} return {bias}+x*x;', lambda x:x==start)
    yield case('interleaved', f'if (x&1)==1 {{return {bias}+x*x;}} return {direct};', lambda x:x&1)
    yield case('partial', f'if x=={start} {{return {square[start]};}} return {direct};', lambda x:x==start)
    yield case('wrong', f'return {direct}+1;', fixed, mutate=True)
    joint = {(x,y):square[x]+y for x in inputs for y in range(-1, 3)}
    yield case('selector-with-live-axis', table(sequence, lambda k: f'{square[k]}+y'),
               lambda x,y:x, f'add({ref},x1)', joint)
    yield case('composition', 'return part(x);', fixed, extra=f'fn part(y:i64)->i64 {{return {bias}+y*y;}}\n')
    yield case('masked-helper', 'return part(x);', selection,
               extra='fn part(x:i64)->i64 { '+table(sequence, lambda k:f'{square[k]}+(x-({k}))')+' }\n')


def test(compiler, seed, repeats, out):
    rng = Random(seed)
    out.mkdir()
    totals = dict(seed=seed, host=HOST, accepted=0, refused=0, checkedValues=0, portable=0)
    records = []
    totals['additionalCLI']=0
    for i in range(repeats):
        size, bias = rng.randrange(4,10), rng.randrange(1,300)
        start = rng.randint(-2*size,2*size)
        for name, code, expected, reject, mode in examples(rng,start,size,bias):
            case = out/f'{i:02d}-{name}'
            case.mkdir()
            source = case/'sample.gy'
            source.write_bytes(code.encode())
            for target in ('windows-x64', 'linux-x64'):
                path = case/(target+'.json')
                cmd = [compiler, 'dev', 'proof', 'sample.gy', '--target', target, '-o', path.name]
                p = subprocess.run(cmd,cwd=case,capture_output=True,timeout=90)
                data = json.loads(p.stdout)
                records.append(dict(case=case.name, target=target, exit=p.returncode,
                                    expected=reject or 'proof', result=data))
                detail = (records[-1],code)
                (case/(target+'.log')).write_bytes(p.stdout+p.stderr)
                assert not p.stderr, detail
                if i==0 and name in ('word', 'offset', 'wrong'):
                    for verb in ('check','object','header','build'):
                        dest=case/(target+'-'+verb+('.exe' if verb=='build' else '.bin'))
                        opts=['--export','sample.gy','--json'] if verb=='check' else ['sample.gy','-o',dest.name]
                        q=subprocess.run([compiler,'dev',verb,*opts,'--target',target],
                                         cwd=case,capture_output=True,timeout=90)
                        assert q.returncode==p.returncode and not q.stderr,(detail,verb,q.stdout,q.stderr)
                        reply=json.loads(q.stdout)
                        if reject:
                            assert reply['code']==reject and reply['ok'] is False and not dest.exists(),(detail,verb,reply)
                        else:
                            assert reply==data and (verb=='check' or dest.is_file()),(detail,verb,reply)
                        totals['additionalCLI']+=1
                if reject:
                    assert p.returncode == 1 and data['ok'] is False and data['code']==reject,detail
                    if reject == 'S350':
                        assert 'nmh' in data['message'].lower(),detail
                    assert not path.exists(),detail
                    totals['refused']+=1
                else:
                    assert p.returncode==0 and path.is_file(),detail
                    assert data==dict(ok=True,certified=False,mode='development'),detail
                    totals['accepted']+=1
                    if mode=='portable':
                        totals['portable']+=1
                    elif target==HOST:
                        image=case/EXE
                        p=subprocess.run([compiler,'dev','build','sample.gy','-o',EXE],cwd=case,capture_output=True,timeout=90)
                        assert not p.stderr and p.returncode==0 and json.loads(p.stdout)==data,(detail,p.stdout)
                        for point, value in expected.items():
                            actual=subprocess.check_output([image,*map(str,point)],cwd=case,timeout=20)
                            assert actual.strip()==str(value).encode(),(detail,point,value,actual)
                            totals['checkedValues']+=1
    totals['passed']=totals['accepted']+totals['refused']+totals['additionalCLI']
    (out/'results.json').write_bytes((json.dumps(dict(totals=totals,records=records),indent=2)+'\n').encode())
    return totals


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--compiler',type=Path,required=True)
    cli.add_argument('--seed',type=int)
    cli.add_argument('--repeats',type=int,default=4)
    cli.add_argument('--out',type=Path)
    args=cli.parse_args()
    if not __debug__ or args.repeats<1:
        cli.error('enable assertions and use a positive number of rounds')
    seed=args.seed if args.seed is not None else secrets.randbits(64)
    print(json.dumps(dict(seed=seed)),flush=True)
    with TemporaryDirectory() as folder:
        root=args.out.absolute() if args.out else Path(folder)/'witness'
        print(json.dumps(test(args.compiler.resolve(strict=True),seed,args.repeats,root)))
