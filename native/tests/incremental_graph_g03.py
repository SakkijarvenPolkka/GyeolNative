"""Compare ordinary and incremental Gyeol builds through the public CLI.

Standalone test. Run with --compiler PATH --out NEW_DIRECTORY. No source,
cache or generated program outside the new directory is ever modified.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

WINDOWS = sys.platform == 'win32'
HOST = 'windows-x64' if WINDOWS else 'linux-x64'
SUFFIX = '.exe' if WINDOWS else '.elf'
ENV = dict(PATH='', **{k: os.environ[k] for k in ('windir', 'SystemRoot') if k in os.environ})


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def closure(edges, *changed):
    """Independent reverse reachability over the scenario's declared calls."""
    dirty = set(changed)
    while True:
        parents = {caller for caller, callees in edges.items() if dirty.intersection(callees)}
        if parents <= dirty:
            return dirty
        dirty |= parents


def snapshot(p):
    if not p.exists():
        return None
    stat = p.stat()
    return (stat.st_ino, stat.st_mtime_ns, sha(p.read_bytes()))


class Audit:
    def __init__(self, compiler, work):
        self.cc, self.work = compiler, work
        self.n = self.passed = 0
        self.log(compiler=str(compiler), compilerSha=sha(compiler.read_bytes()), target=HOST)

    def log(self, **row):
        with (self.work/'evidence.jsonl').open('a', encoding='utf8') as f:
            f.write(json.dumps(dict(pair=self.n, **row), sort_keys=True)+'\n')

    def group(self, name):
        self.cwd = self.work/name
        self.cwd.mkdir()
        self.cache = self.cwd/'project.gic'
        self.log(group=name)

    def invoke(self, *args):
        return subprocess.run(args, cwd=self.cwd, env=ENV, input=b'', capture_output=True, timeout=120)

    def machine(self, name):
        p = self.invoke(self.cc, 'inspect', *self.names, '--json', '--target', HOST)
        assert not p.returncode and not p.stderr, p
        data = json.loads(p.stdout)
        assert data['ok'] and data['target'] == HOST
        fn, = [r for r in data['functions'] if r['name'] == name]
        return fn['machine']

    def trial(self, label, source, expected, *, dirty=(), scalar=(), proofs=(), hit=False, error=None):
        self.n += 1
        files = {'app.gy': source} if isinstance(source,str) else source
        self.names = list(files)
        for key, value in files.items():
            assert re.fullmatch(r'[a-z0-9_-]+\.gy',key)
            path = self.cwd/key
            if not path.exists() or path.read_bytes() != value.encode():
                path.write_bytes(value.encode())
        before = snapshot(self.cache)
        want = dict(cache='hit' if hit else 'written', invalidated=len(dirty),
                    reusedBodies=len(scalar), reusedProofs=len(proofs))
        assert len(set(dirty) | set(scalar) | set(proofs)) == len(dirty)+len(scalar)+len(proofs)
        self.log(case=label, inputSha={k:sha(v.encode()) for k,v in files.items()},
                 dirty=sorted(dirty), scalar=sorted(scalar), proofs=sorted(proofs),
                 expected=error or want, before=before)
        images, replies, runs = [], [], []
        for cached in (False,True):
            out = self.cwd/(str(self.n)+('-inc' if cached else '-full')+SUFFIX)
            assert not out.exists()
            cmd = (['build',*self.names,'-o',out.name] if len(files)==1
                   else ['build-many','-o',out.name,*self.names])
            cmd += ['--target',HOST]
            if cached:
                cmd += ['--incremental', self.cache.name]
            p = self.invoke(self.cc,*cmd)
            raw = out.read_bytes() if out.exists() else None
            self.log(command=cmd, rc=p.returncode, stdout=p.stdout.decode('utf8','replace'),
                     stderr=p.stderr.decode('utf8','replace'), sha=sha(raw) if raw is not None else None)
            assert all((self.cwd/k).read_bytes()==v.encode() for k,v in files.items()), label
            if not cached or error or hit:
                assert snapshot(self.cache) == before, (label,'unexpected cache write')
            assert p.returncode == int(error is not None) and not p.stderr, (label,p)
            reply = json.loads(p.stdout)
            replies.append(p.stdout)
            if error:
                assert reply['ok'] is False and reply['code']=='S324' and raw is None, (label,p)
                fact = reply['contractFailure']
                assert all(fact[k]==v for k,v in error.items()), (label,fact,error)
                continue
            assert reply['ok'] is True and raw and raw.startswith(b'MZ' if WINDOWS else b'\x7fELF')
            images.append(raw)
            if cached:
                assert images[0] == images[1], (label,'full image mismatch',*map(sha,images))
                stats = reply['incremental']
                for k,v in want.items():
                    assert type(stats[k]) is type(v) and stats[k]==v, (label,stats,want)
                after = snapshot(self.cache)
                assert after is not None and self.cache.stat().st_size > 0
                if not hit and before:
                    assert after[2] != before[2], (label,'edit did not refresh snapshot')
            else:
                assert 'incremental' not in reply, reply
            run = self.invoke(out)
            runs.append((run.returncode,run.stdout,run.stderr))
            self.log(executed=out.name, result=run.returncode, stdout=run.stdout.decode('utf8','replace'),
                     stderr=run.stderr.decode('utf8','replace'))
            if isinstance(expected,bytes):
                assert run.returncode==2 and not run.stdout and run.stderr.startswith(expected), (label,run)
            else:
                values = expected if isinstance(expected,list) else [expected]
                want_out = ''.join(str(v)+'\n' for v in values).encode()
                assert run.returncode==0 and not run.stderr and run.stdout.replace(b'\r\n',b'\n')==want_out, (label,run)
        if error:
            assert replies[0] == replies[1], (label,replies)
        else:
            assert runs[0] == runs[1], (label,runs)
        self.passed += 1
        self.log(case=label, after=snapshot(self.cache), matched=True)
        return None if error else images[0]


def graph(a):
    a.group('diamond')
    # Distinct names share the name table's original hash bucket. Only one
    # of them reaches both parents. No double-counting through the diamond.
    def bucket(name):
        h = 0
        for c in name.encode(): h = (131*h+c)%349529
        return h
    assert bucket('p00a0') == bucket('p0mno')
    calls = {'main':['left','right','p0mno'],'left':['p00a0'],'right':['p00a0']}
    changed = closure(calls,'p00a0')
    src = ('fn p00a0(x:i64)->i64{return x+1;}'
           'fn p0mno(x:i64)->i64{return x*7;}'
           'fn left(x:i64)->i64{return p00a0(x)+4;}'
           'fn right(x:i64)->i64{return p00a0(x)*2;}'
           'fn main()->i64{return left(3)+right(3)+p0mno(3);}')
    image = a.trial('diamond cold',src,37,dirty=changed|{'p0mno'})
    assert a.trial('diamond exact hit',src,37,hit=True) == image
    assert a.machine('left')['ir']['inlinedCalls'] == 1
    body = src.replace('x+1','x+2')
    edited = a.trial('both parents',body,40,dirty=changed,scalar=['p0mno'])
    assert image != edited
    io = body.replace('return x+2','print(x);return x+2')
    a.trial('new effects',io,[3,3,40],dirty=changed,scalar=['p0mno'])
    assert a.machine('left')['ir']['inlinedCalls'] == 0
    assert a.trial('remove effects',body,40,dirty=changed,scalar=['p0mno'])==edited
    a.trial('only caller',body.replace('right(3)','right(4)'),42,
            dirty=['main'],scalar=['p00a0','p0mno'])

    a.group('modules')
    def units(factor,twice=False):
        extra = 'cart.taxed(4)+' if twice else ''
        return {'app.gy':'import cart;fn main()->i64{return '+extra+'cart.taxed(4)+cart.credit(4);}',
                'cart.gy':'module cart;import tax;fn taxed(n:i64)->i64{return tax.rate(n)+3;}'
                          'fn credit(n:i64)->i64{return n+9;}',
                'tax.gy':f'module tax;fn rate(n:i64)->i64{{return n*{factor};}}'}
    calls = {'main':['cart.taxed','cart.credit'],'cart.taxed':['tax.rate']}
    branch = closure(calls,'tax.rate')
    a.trial('module cold',units(2),24,dirty=branch|{'cart.credit'})
    a.trial('transitive module',units(11),60,dirty=branch,scalar=['cart.credit'])
    a.trial('repeated call',units(11,True),107,dirty=['main'],scalar=['tax.rate','cart.credit'])
    calls['main'].append('cart.taxed')
    a.trial('duplicate edge',units(12,True),115,dirty=closure(calls,'tax.rate'),scalar=['cart.credit'])

    a.group('depth')
    levels = ('fn offset(x:i64)->i64{return x+4;}'
              'fn route(x:i64)->i64{return x+1;}'
              'fn spare(x:i64)->i64{return x*2;}'
              'fn main()->i64{return offset(3)+route(3)+spare(3);}')
    a.trial('depth cold',levels,17,dirty=['offset','route','main','spare'])
    deeper = levels.replace('return x+1;','return offset(x)+1;')
    # The route changed. The unchanged offset now also occurs one level deeper.
    affected = closure({'main':['offset','route','spare'],'route':['offset']},'route','offset')
    a.trial('increase depth',deeper,21,dirty=affected,scalar=['spare'])
    a.trial('restore depth',levels,17,dirty=affected,scalar=['spare'])

    a.group('cycle')
    cycle = ('fn a(n:i64)->i64{if n==0{return 2;}return b(n-1)+1;}'
             'fn b(n:i64)->i64{if n==0{return 3;}return a(n-1)+1;}'
             'fn anchor(n:i64)->i64{return n*7;}'
             'fn main()->i64{return a(4)+anchor(4);}')
    scc = closure({'main':['a','anchor'],'a':['b'],'b':['a']},'a')
    a.trial('cycle cold',cycle,34,dirty=scc|{'anchor'})
    edit = cycle.replace('return 2','return 6')
    cyclic = a.trial('inside cycle',edit,38,dirty=scc,scalar=['anchor'])
    # Replacing the back edge with a call to anchor changes its maximum
    # depth and the global stack guard. All four functions must be fresh.
    all_four = scc|{'anchor'}
    a.trial('cut cycle',edit.replace('a(n-1)+1','anchor(n)+1'),51,dirty=all_four)
    assert a.trial('restore cycle',edit,38,dirty=all_four)==cyclic

def actual_leaf(a, image):
    # Read the physical executable slice at the inspected boundary. Check it
    # against two other artifact consumers rather than searching for a pattern.
    span = a.machine('keep')['leaf']
    raw = image[span['start']:span['end']]
    p = a.invoke(a.cc,'check','--export',*a.names,'--json','--target',HOST)
    assert p.returncode==0 and not p.stderr and json.loads(p.stdout)['ok']
    files = {}
    for verb in ('proof','object','header'):
        out = a.cwd/(str(a.n)+'-'+verb)
        p = a.invoke(a.cc,verb,*a.names,'-o',out.name,'--target',HOST)
        assert p.returncode==0 and not p.stderr and json.loads(p.stdout)['ok'], p
        files[verb] = out.read_bytes()
    entry, = json.loads(files['proof'])['exports']
    pos = entry['offset']
    assert entry['symbol']=='keep' and b' keep(' in files['header']
    assert raw and raw.hex()==entry['hex'].lower() and files['object'][pos:pos+len(raw)]==raw
    a.log(leaf=raw.hex(),span=span,cases=entry['spec']['cases'])
    return raw


def proof(a):
    a.group('proof')
    src = ('@spec {range0:0 15 result:min(x0,15)}\n'
           '@machine_contract {target:x86_64 max_bytes:32}\n'
           'fn keep(x:i64)->i64{return x+0;}\n'
           'fn stable(x:i64)->i64{return x*7;}\n'
           'fn bump(x:i64)->i64{return x+1;}\n'
           'fn main()->i64{return keep(3)+stable(3)+bump(3);}')
    all_names = {'keep','stable','bump','main'}
    cold = a.trial('proof cold',src,28,dirty=all_names)
    original = actual_leaf(a,cold)
    edit = src.replace('return x+1;', 'return x+2;')
    current = a.trial('mixed proof and body',edit,29,dirty=['bump','main'],
                      scalar=['stable'],proofs=['keep'])
    assert current != cold and actual_leaf(a,current)==original
    body = edit.replace('keep(3)','keep(5)')
    current = a.trial('two bodies and a proof',body,31,dirty=['main'],
                      scalar=['stable','bump'],proofs=['keep'])
    assert actual_leaf(a,current)==original
    for label,bad,reason in [
        ('only last point wrong',body.replace('x0,15','x0,14'),
         dict(reason='spec_mismatch',inputs=[15],expected=14,actual=15)),
        ('wrong instructions',body.replace('x+0','x+1'),
         dict(reason='spec_mismatch',inputs=[0],expected=0,actual=1)),
        ('resource contract',body.replace('max_bytes:32','max_bytes:1'),
         dict(reason='max_bytes',limit=1))]:
        a.trial(label,bad,None,error=reason)
        assert a.trial('last good after '+label,body,31,hit=True)==current
    other = body.replace('x+0','x-0')
    alternate = a.trial('equivalent arithmetic',other,31,dirty=['keep','main'],scalar=['stable','bump'])
    changed = actual_leaf(a,alternate)
    assert original != changed, 'this test needs different emitted instructions'
    same_leaf = other.replace('min(x0,15)','x0')
    new_claim = a.trial('new claim same bytes',same_leaf,31,dirty=all_names)
    assert actual_leaf(a,new_claim)==changed


def budget(a):
    a.group('budget')
    # Each proof has its own allowance. Reusing other exports must not
    # bypass a changed body's explicit work limit or pool their budgets.
    caps = json.loads(a.invoke(a.cc,'capabilities','--json').stdout)['machine']['scalarChecks']
    units, width = caps['workUnits'], caps['workUnitSize']//2
    fixed = [f'g{i}' for i in range(units-1)]
    prefix = ''.join('@spec {range0:0 '+str(width-1)+' result:x0}\nfn '+name+'(x:i64)->i64{return x;}\n'
                     for name in fixed)
    src = prefix + ('@spec {range0:0 '+str(width-1)+' work:1 proof:exhaustive result:x0}\nfn boundary(x:i64)->i64{return x;}\n'
                    'fn main()->i64{return boundary(11);}')
    checked = fixed+['boundary']
    a.trial('one unit per export',src,11,dirty=checked+['main'])
    edit = src.replace('boundary(11)','boundary(12)')
    image = a.trial('reused proofs',edit,12,dirty=['main'],proofs=checked)
    bad = edit.replace('boundary(x:i64)->i64{return x;', 'boundary(x:i64)->i64{return x+0;')
    assert bad!=edit
    error = dict(reason='spec_budget',actual=width,limit=caps['workUnitSize']//3)
    a.trial('cached neighbours cannot fund an edit',bad,None,error=error)
    assert a.trial('after local refusal',edit,12,hit=True)==image
    smaller = bad[bad.index('@spec',1):]
    a.trial('removing another export cannot fund the edit',smaller,None,error=error)
    a.trial('larger local allowance',smaller.replace('work:1','work:2'),12,dirty=checked[1:]+['main'])

def barriers(a):
    # Only the caller changes. The helper's bytes may depend on a relocation,
    # checked state, or trap location. No other clean leaf can mask a replay.
    examples = [
        ('io', 'print(x);return x+9;', [('2',[2,12]),('3',[3,13])]),
        ('array', 'var b=[7;4];b[0]=3;return b[x];', [('0',4),('1',8),('2+2',b'R007 ')]),
        ('trap', 'return 33/x;', [('2',17),('3',12),('1-1',b'R001 ')]),
        ('loop', 'var t=0;for i in 0..x{t=t+(i*3+5);}return t;', [('4',39),('7',99)])]
    for kind,helper,cases in examples:
        a.group(kind)
        for i,(argument,answer) in enumerate(cases):
            src = ('fn main()->i64{var z=pick('+argument+');z=z+1;return z;}'
                   'fn pick(x:i64)->i64{'+helper+'}')
            dirty = ['main','pick'] if not i or kind=='loop' else ['main']
            a.trial(kind+' '+argument,src,answer,dirty=dirty)
            if kind=='loop':
                assert a.machine('pick')['ir']['scheduledLoops']==1


def collisions(a):
    # Both instruction sites occupy the same original planner bucket.
    # Parentheses add tokens without exceeding the checked IR node budget.
    # Every assignment also contributes to the independent arithmetic oracle.
    gap = ''.join('v='+'('*d+'v^'+str(i)+')'*d+';'
                  for i,d in enumerate([13]*255+[10],1))
    tokens = re.findall(r'v|\d+|[=;()+^]', 'v=v+3;'+gap)
    assert ''.join(tokens)=='v=v+3;'+gap and len(tokens)==8192
    assert (7919*len(tokens))%8192==0
    for kind in ('coalesced','divisions'):
        a.group(kind)
        div = kind=='divisions'
        def fixture(arg, constant):
            first, last = ('/','/') if div else ('+','*')
            src = (f'fn main()->i64{{return mix({arg});}}'
                   'fn mix(x:i64)->i64{var v=x;v=v'+first+str(constant)+';'+gap+'v=v'+last+'5;return v;}')
            n = int(arg.split('+')[0])
            value = n//constant if div else n+constant
            for i in range(1,257): value ^= i
            return src, value//5 if div else value*5
        for i,(arg,k) in enumerate([('1970',3),('1991+0',3),('1991+0',7),('1930',7)]):
            source,answer = fixture(arg,k)
            local = i in (0,2)
            a.trial(kind+' '+str(i),source,answer,dirty=['main','mix'] if local else ['main'],
                    scalar=[] if local or div else ['mix'])
            ir = a.machine('mix')['ir']
            a.log(siteDistance=len(tokens), constantDivisions=ir['constantDivisions'])
            assert ir['constantDivisions']==(2 if div else 0), ir


SUITES = dict(graph=graph, proof=proof, barriers=barriers, plans=collisions, budget=budget)

def main():
    if not __debug__:
        raise SystemExit('Run without -O. Assertions are required.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',type=Path)
    parser.add_argument('--out',type=Path)
    parser.add_argument('--suite',choices=['all',*SUITES],default='all')
    args = parser.parse_args()
    build = Path(__file__).resolve().parents[1]/'build'
    cc = (args.compiler or build/('gyeol.exe' if WINDOWS else 'gyeol-linux-x64')).resolve(strict=True)
    if args.out:
        root = args.out.resolve()
        root.mkdir()
    else:
        root = Path(tempfile.mkdtemp(prefix='incremental-graph-',dir=cc.parent))
    audit = Audit(cc,root)
    report = dict(suite=args.suite, work=str(root), ok=False)
    try:
        for name,run in SUITES.items():
            if args.suite in ('all',name):
                run(audit)
        report['ok'] = True
    except BaseException as problem:
        report['failure'] = repr(problem)[:2048]
        raise
    finally:
        report.update(pairsStarted=audit.n,pairsMatched=audit.passed)
        audit.log(**report)
        data = json.dumps(report,sort_keys=True)
        (root/'summary.json').write_text(data+'\n',encoding='utf8')
        print(data)

if __name__ == '__main__':
    main()
