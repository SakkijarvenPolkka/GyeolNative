"""Differential audit of the public Gyeol incremental CLI. No build driver.

Run one suite at a time. Every output uses a fresh path. Only private, generated
input copies and their explicitly named cache are modified. Successful large
images use temporary storage; mismatches and the replay journal survive.
"""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import json, os, re, subprocess, sys

WIN = sys.platform == 'win32'
HOST, OTHER = ('windows-x64', 'linux-x64') if WIN else ('linux-x64', 'windows-x64')
ENV = dict(PATH='', **{k: os.environ[k] for k in ('windir', 'SystemRoot') if k in os.environ})
TIMEOUT = 180
EDITS = 512

def digest(data):
    return sha256(data).hexdigest()

def write(path, data):
    with path.open('xb') as f:
        f.write(data)

def call(cmd, cwd):
    return subprocess.run(cmd, cwd=cwd, env=ENV, input=b'', capture_output=True, timeout=TIMEOUT)

def snapshot(path):
    if not path.exists():
        return {}
    st = path.stat()
    return dict(size=st.st_size, file=st.st_ino, time=st.st_mtime_ns, sha=digest(path.read_bytes()))

def command(cc, paths, out, target, timed=False, cache=None):
    extra = ['--timed'] if timed else []
    if not paths:
        assert not timed
        cmd = [cc, 'rebuild', '-o', out]
    elif len(paths) == 1:
        cmd = [cc, 'build', *paths, '-o', out, *extra]
    else:
        cmd = [cc, 'build-many', *extra, '-o', out, *paths]
    if target:
        cmd.extend(['--target', target])
    if cache is not None:
        cmd.extend(['--incremental', cache])
    return cmd

def check_program(exe, cwd, args, expected, timed):
    proc = call([exe, *map(str, args)], cwd)
    if isinstance(expected, bytes):  # runtime trap including its mapped origin
        assert proc.returncode == 2 and not proc.stdout and proc.stderr.startswith(expected), proc
        return
    want = ''.join(str(v)+'\n' for v in (expected if isinstance(expected, list) else [expected])).encode()
    got = proc.stdout.replace(b'\r\n', b'\n')
    assert proc.returncode == 0 and not proc.stderr and got.startswith(want), (want, proc)
    if timed:
        assert re.fullmatch(rb'\d+ [1-9]\d*\n', got[len(want):]), got
    else:
        assert got == want, (want, got)

class Audit:
    def __init__(self, cc, folder):
        self.cc, self.work = cc, folder
        self.work.mkdir()
        self.cache = folder/'project.gic'
        self.count = 0
        self.skips = []
        self.paths = []
        self.log(compiler=digest(cc.read_bytes()), host=HOST)

    def log(self, **values):
        with (self.work/'events.jsonl').open('a', encoding='utf8') as f:
            f.write(json.dumps(dict(index=self.count, **values), sort_keys=True)+'\n')

    def stage(self, files, keep_mtime=False):
        # Only stage explicitly named leaves in this new test directory.
        if isinstance(files, str):
            files = {'entry.gy': files}
        assert files and all(re.fullmatch(r'[A-Za-z0-9_-]+\.gy', n) for n in files)
        new = [self.work/name for name in files]
        for p in self.paths:
            if p not in new:
                retired = p.with_name(str(self.count)+'-retired-'+p.name)
                assert not retired.exists()
                p.rename(retired)
        for path, text in zip(new, files.values()):
            data = text.encode('utf8')
            if path not in self.paths:
                write(path, data)
            elif path.read_bytes() != data:
                prior = path.stat()
                path.write_bytes(data)
                if keep_mtime:
                    assert prior.st_size == len(data)
                    os.utime(path, ns=(prior.st_atime_ns, prior.st_mtime_ns))
                    assert path.stat().st_mtime_ns == prior.st_mtime_ns
        self.paths = new

    def sources(self):
        if self.paths:
            return [(p.name, digest(p.read_bytes())) for p in self.paths]
        # Self-rebuilds also consume host assembly and input manifests.
        data = [(str(p.relative_to(self.work)),digest(p.read_bytes()))
                for d in ('platform','host','seed','src') for p in sorted((self.work/d).iterdir())
                if p.suffix in ('.txt','.gy','.gya')]
        assert data
        return [('compiler inputs',digest(json.dumps(data).encode()))]

    def pair(self, label, src, expected=None, *, args=(), target=HOST, timed=False,
             error=None, mode=None, keep_mtime=False, witness=None, budget=None, preserve=False):
        self.count += 1
        if src is not None:
            self.stage(src, keep_mtime)
        else:
            assert not self.paths  # compiler rebuild from the staged manifest
        before = snapshot(self.cache)
        sources = self.sources()
        self.log(case=label, inputs=sources, target=target, timed=timed, before=before)
        with TemporaryDirectory(dir=self.work, prefix='output-') as tmp:
            suffix = '.exe' if (target or HOST) == 'windows-x64' else '.elf'
            full, inc = [Path(tmp)/(kind+suffix) for kind in ('full', 'incremental')]
            try:
                replies, images = [], []
                for out, cache in [(full, None), (inc, self.cache)]:
                    if preserve:
                        write(out, b'preserve')
                    p = call(command(self.cc, self.paths, out, target, timed, cache), self.work)
                    assert sources == self.sources(), (label, 'source changed')
                    artifact = out.read_bytes() if out.exists() else None
                    self.log(case=label, cached=cache is not None, rc=p.returncode,
                             stdout=p.stdout.decode('utf8','replace')[:4096],
                             stderr=p.stderr.decode('utf8','replace')[:512],
                             sha=digest(artifact) if artifact is not None else None)
                    assert p.returncode == int(error is not None) and not p.stderr, (label, p)
                    msg = json.loads(p.stdout)
                    if error:
                        assert msg.get('ok') is False and msg['code'] == error, (label, msg)
                        assert artifact == (b'preserve' if preserve else None), (label, out)
                        if budget:
                            fail = msg['contractFailure']
                            reason,limit = budget
                            assert (fail['reason'],fail['limit']) == (reason,limit) and fail['actual'] > limit
                        if witness:
                            fail = msg['contractFailure']
                            assert fail['reason'] == 'spec_mismatch', fail
                            assert (fail['inputs'], fail['expected'], fail['actual']) == witness, fail
                    else:
                        assert msg.get('ok') is True and artifact, (label, msg)
                        assert artifact.startswith(b'MZ' if suffix == '.exe' else b'\x7fELF')
                    if cache is None:
                        assert snapshot(self.cache) == before, 'cache-off build touched the cache'
                    replies.append(p.stdout)
                    images.append(artifact)
                after = snapshot(self.cache)
                if error:
                    assert replies[0] == replies[1], (label, replies)
                else:
                    if mode != 'fallback':
                        assert after.get('size', 0) > 0, (label, 'cache was not written')
                    if images[0] != images[1]:
                        at = next((i for i,(x,y) in enumerate(zip(*images)) if x != y), min(map(len, images)))
                        raise AssertionError((label, 'first differing byte', at, list(map(len, images))))
                    if mode == 'refresh':
                        assert after['sha'] != before.get('sha'), (label, 'cache not refreshed')
                    if mode == 'noop':
                        assert after == before, (label, 'cache rewritten on no-op', before, after)
                    if expected is not None and (target or HOST) == HOST:
                        check_program(inc, self.work, args, expected, timed)
                self.log(case=label, after=after, passed=True)
                return images[0]
            except BaseException:
                for p in (full, inc):
                    if p.exists():
                        write(self.work/('FAILED-'+p.name), p.read_bytes())
                raise

def exports(audit, image, target):
    src, = audit.paths
    with TemporaryDirectory(dir=audit.work) as tmp:
        artifacts = {}
        for verb in ('check', 'proof', 'object', 'header'):
            out = Path(tmp)/verb
            cmd = [verb, '--export', src, '--json'] if verb == 'check' else [verb, src, '-o', out]
            p = call([audit.cc, *cmd, '--target', target], audit.work)
            assert p.returncode == 0 and not p.stderr and json.loads(p.stdout)['ok'], p
            if verb != 'check':
                artifacts[verb] = out.read_bytes()
        row, = json.loads(artifacts['proof'])['exports']
        code, at = bytes.fromhex(row['hex']), row['offset']
        leaf = machine(audit,row['symbol'],target)['leaf']
        assert code and artifacts['object'][at:at+len(code)] == code
        assert image[leaf['start']:leaf['end']] == code
        assert b' '+row['symbol'].encode()+b'(' in artifacts['header']
        audit.log(leaf=digest(code), exports={k:digest(v) for k,v in artifacts.items()})

def machine(a, name, target):
    p = call([a.cc, 'inspect', *a.paths, '--json', '--target', target], a.work)
    assert p.returncode == 0 and not p.stderr
    data = json.loads(p.stdout)
    assert data['target'] == target and data['ok']
    match, = [r for r in data['functions'] if r['name'] == name]
    return match['machine']

def inlined(a):
    return machine(a,'main',HOST)['ir']['inlinedCalls']

def core(a, smoke=False):
    test = a.pair
    src = 'const K=7;fn step(x:i64)->i64{return x+K;}fn main()->i64{return step(9)*2;}'
    image = test('cold', src, 32, mode='refresh')
    assert test('warm', src, 32, mode='noop') == image
    assert inlined(a) > 0
    test('destination protected', src, error='S503', preserve=True)
    assert test('constant same size and mtime', src.replace('K=7','K=8'), 34,
                mode='refresh', keep_mtime=True) != image
    test('restore constant', src, 32, mode='refresh')
    if smoke: return
    assert test('inlined body', src.replace('x+K','x-K'), 4, mode='refresh') != image
    assert inlined(a) > 0
    test('side effects', src.replace('return x','print(x);return x'), [9,32])
    test('pure again', src, 32)
    test('signature mismatch', src.replace('x:i64','x:i64,y:i64'), error='S307')
    test('signature and call', src.replace('x:i64','x:i64,y:i64').replace('x+K','x+y').replace('step(9)','step(9,3)'), 24)
    test('UTF-8 diagnostic', '\ufeff// 결🌱\r\n'+src.replace('step(9)','step(false)'), error='S305')
    test('target foreign', src, 32, target=OTHER, mode='refresh')
    test('target host', src, 32, target=HOST, mode='refresh')
    assert test('timing option', src, 32, timed=True, mode='refresh') != image
    assert test('host default', src, 32, target=None) == image
    # Two distinct names collide in both P37's ID and global-name tables.
    def slot(s):
        n = 0
        for c in s.encode(): n = (131*n+c) % 349529
        return n
    left, right = 'p00a0', 'p0mno'
    assert slot(left) == slot(right) and slot('@id("'+left+'")') == slot('@id("'+right+'")')
    one = f'@id("{left}") fn {left}()->i64{{return 5;}}'
    two = f'@id("{right}") fn {right}()->i64{{return 7;}}'
    main = f'fn main()->i64{{return {left}()*10+{right}();}}'
    test('colliding declarations', one+two+main, 57)
    test('reordered declarations', main+two+one, 57)
    test('rename', (main+two+one).replace(left, 'renamed'), 57)
    test('duplicate stable ID', one+two.replace('"'+right+'"','"'+left+'"')+main, error='S332')
    test('removed function', main+two, error='S306')
    test('added function', main+two+one, 57)
    decl = 'struct Row{left:i64 @offset(0),right:i64 @offset(8)}'
    body = 'fn diff(r:Row)->i64{return r.left-r.right;}fn main()->i64{return diff(Row(11,3));}'
    test('record', decl+body, 8)
    test('layout', decl.replace('offset(8)','offset(120)')+body, 8)
    test('field order', 'struct Row{right:i64,left:i64}'+body, -8)
    test('field removed', decl.replace('left:', 'amount:')+body, error='S329')
    test('overlap', decl.replace('offset(8)','offset(0)')+body, error='S330')
    app = 'import cart;fn main()->i64{return cart.price(21);}'
    price = 'module cart; import tax; fn price(n:i64)->i64{return tax.rate(n)+1;}'
    tax = 'module tax; fn rate(n:i64)->i64{return n*2;}'
    units = dict(zip(('app.gy','price.gy','tax.gy'), (app,price,tax)))
    test('module graph', units, 43)
    test('module no-op', units, 43, mode='noop')
    test('transitive body', {**units,'tax.gy':tax.replace('*2','*3')}, 64)
    test('module timed', units, 43, timed=True)
    test('module foreign', units, 43, target=OTHER)
    test('order files', dict(reversed(list(units.items()))), 43)
    test('rename file', {'app.gy':app,'price.gy':price,'renamed.gy':tax}, 43)
    test('remove file', {'app.gy':app,'price.gy':price}, error='S331')
    test('add file', units, 43)
    test('rename module', {k:v.replace('tax','ratebook') for k,v in units.items()}, 43)
    test('missing import', {**units,'price.gy':price.replace('import tax;','')}, error='S331')
    test('duplicate function', {**units,'extra.gy':tax}, error='S301')
    test('unused invalid definition', {**units,'extra.gy':'fn other()->i64{return false;}'}, error='S305')
    # Reintroduce a cycle while the outer caller remains unchanged.
    a1 = 'module a;import b;fn f(n:i64)->i64{if n==0{return 17;}return b.f(n-1);}'
    b1 = 'module b;import a;fn f(n:i64)->i64{if n==0{return 18;}return a.f(n-1);}'
    items = {'a.gy':a1,'b.gy':b1,'app.gy':'import a;fn main()->i64{return a.f(4);}'}
    cut = {**items,'b.gy':b1.replace('a.f(n-1)', '18')}
    test('acyclic functions', cut, 18)
    test('recursive functions', items, 17)
    test('remove recursion', cut, 18)
    for n in (250,260,250):
        chain = ''.join(f'fn d{i}(x:i64)->i64{{return d{i+1}(x)+1;}}' for i in range(n))
        test(f'call depth {n}', chain+f'fn d{n}(x:i64)->i64{{return x;}}fn main()->i64{{return d0(2);}}', n+2)
    # Same code, different source-map records. The embedded trap changes.
    body = 'fn main(x:i64)->i64{return 44/x;}'
    at = body.index('/')
    for offset in (100,200):
        header = f'//%gy1 1\n//% {at} {at+1} 7 {offset} {offset+1}\n'
        test('origin '+str(offset), header+body, f'R001 1007:{offset}:{offset+1} '.encode(), args=(0,))
    # Only the last input can expose the wrong bound.
    spec = ('@spec {range0:0 15 result:min(x0,15)}\n'
            '@machine_contract {target:x86_64 max_bytes:32}\n'
            'fn keep(x:i64)->i64{return x+0;}\nfn main()->i64{return keep(3);}')
    for target in (HOST, OTHER):
        image = test('spec', spec, 3, target=target)
        exports(a, image, target)
        test('spec no-op', spec, 3, target=target, mode='noop')
        test('contract only', spec.replace('x0,15','x0,14'), target=target,
             error='S324', witness=([15],14,15))
        test('restore proof', spec, 3, target=target)
        test('machine only', spec.replace('x+0','x+1'), target=target,
             error='S324', witness=([0],0,1))
        test('restore machine', spec, 3, target=target)
        test('budget only', spec.replace('max_bytes:32','max_bytes:1'), target=target,
             error='S324', budget=('max_bytes',1))
        test('exhaustion', spec.replace('0 15 result','0 65536 work:4 proof:exhaustive result'), target=target,
             error='S324', budget=('spec_budget',65536))
        test('range starts narrower', spec.replace('0 15 result','0 14 result').replace('x0,15','x0,14'), 3, target=target)
        test('domain only', spec.replace('x0,15','x0,14'), target=target,
             error='S324', witness=([15],14,15))

def random_edits(a, seed):
    rng = Random(seed)
    ops = '+-*^'
    params = [('+',i+11) for i in range(8)]
    seen = set()
    def produce():
        units = {}
        for part, name in enumerate(('supply','pricing')):
            lines = ['module '+name+';']
            if part: lines.append('import supply;')
            for i in range(4*part,4*part+4):
                op,k = params[i]
                v = 'x' if i == 0 else ('supply.' if i == 4 else '')+f'f{i-1}(x)'
                lines.append(f'fn f{i}(x:i64)->i64{{return {v}{op}{k};}}')
            units[name+'.gy'] = '\n'.join(lines)
        units['entry.gy'] = 'import pricing;fn main(n:i64)->i64{return pricing.f7(n);}'
        return units
    def result(n):
        for op,k in params:
            n = {'+':n+k, '-':n-k, '*':n*k, '^':n^k}[op]
            n = (n+2**63)%2**64-2**63
        return n
    seen.add(tuple(params))
    a.pair('seed', produce(), result(17), args=(17,))
    for step in range(EDITS):
        x = rng.randrange(-2**63,2**63)
        old = result(x)
        while True:
            i = rng.randrange(len(params))
            saved = params[i]
            params[i] = (rng.choice(ops),rng.randrange(1,4096))
            if tuple(params) not in seen and result(x) != old: break
            params[i] = saved
        seen.add(tuple(params))
        a.log(edit=step+1, function=i, operation=params[i], input=x, answer=result(x))
        a.pair(f'edit-{step+1}', produce(), result(x), args=(x,), mode='refresh')
    assert len(seen) == EDITS+1

def faults(a):
    test = a.pair
    first = 'fn main()->i64{return 41;}'
    next_text = first.replace('41','42')
    test('cold', first, 41)
    old = a.cache.read_bytes()
    image = test('new', next_text, 42, mode='refresh')
    good = a.cache.read_bytes()
    assert old != good and len(good) > 8
    damage = {'stale':old, 'zero':b'', 'tiny':good[:7], 'short':good[:-1],
              'extra':good+b'\x00', 'half':good[:len(good)//2]}
    for label,i in [('start',0), ('middle',len(good)//2), ('end',len(good)-1)]:
        data = bytearray(good)
        data[i] ^= 0x80
        damage[label] = bytes(data)
    for name, raw in damage.items():
        a.cache.write_bytes(raw)
        assert test('cache '+name, next_text, 42, mode='fallback') == image
        assert a.cache.is_file(), name
        after = a.cache.read_bytes()
        if name == 'start': assert after == raw, 'unknown file replaced'
        if name == 'stale': assert after != raw, 'stale cache not updated'
        a.log(damage=name, repaired=raw != after)
        if after != raw:
            assert test('after repair '+name, next_text, 42, mode='noop') == image
    # Alias cases use only freshly generated copies, including a source that
    # looks like a cache filename. An extension guard alone cannot protect it.
    source = a.work/'named.gic'
    write(source, next_text.encode())
    folder = a.work/'folder.gic'
    folder.mkdir()
    foreign = a.work/'personal.gic'
    write(foreign, b'unrelated text that must survive')
    for i,(src,cache) in enumerate([(a.paths[0],a.paths[0]), (a.paths[0],None),
                                    (source,source), (a.paths[0],folder), (a.paths[0],foreign)]):
        out = a.work/(f'target-{i}'+('.exe' if WIN else '.elf'))
        before = src.read_bytes()
        old = snapshot(foreign)
        p = call(command(a.cc, [src], out, HOST, cache=cache or out), a.work)
        a.log(alias=(cache or out).name, status=p.returncode, result=p.stdout.decode('utf8','replace'))
        assert src.read_bytes() == before and snapshot(foreign) == old
        assert folder.is_dir() and not list(folder.iterdir()) and not p.stderr
        if cache in (folder, foreign):
            assert p.returncode == 0 and json.loads(p.stdout)['ok'] and out.read_bytes() == image
        else:
            assert p.returncode == 1 and not json.loads(p.stdout)['ok'] and not out.exists(), p
    link = a.work/'linked.gic'
    try:
        os.link(a.paths[0], link)
    except OSError as e:
        a.log(skipped='hard-link', reason=str(e))
        a.skips.append('hard-link')
    else:
        out = a.work/('linked.exe' if WIN else 'linked.elf')
        prior = snapshot(link)
        p = call(command(a.cc, a.paths, out, HOST, cache=link), a.work)
        assert not p.stderr and snapshot(a.paths[0]) == snapshot(link) == prior
        assert ((p.returncode == 1 and not json.loads(p.stdout)['ok'] and not out.exists())
            or (p.returncode == 0 and json.loads(p.stdout)['ok'] and out.read_bytes() == image)), p
        a.log(alias='hard-link', status=p.returncode)

def race(a):
    # Private child handles and distinct output paths. Never target a service,
    # an existing PID, a process family or a path supplied by another builder.
    src = ''.join('fn d%d(n:i64)->i64{var x:i64=n;'%i+'x=x+1;'*64+
                  (f'return d{i+1}(x);' if i<63 else 'return x;')+'}' for i in range(64))
    src += 'fn main()->i64{return d0(1);}'
    alt = src.replace('d0(1)', 'd0(2)')
    serial, cache = {}, {}
    for target in (HOST, OTHER):
        serial[target] = a.pair('reference '+target, alt, 4098, target=target, mode='refresh')
        cache[target] = a.cache.read_bytes()
    original = a.pair('pre-race', src, 4097, mode='refresh')
    cache['original'] = a.cache.read_bytes()
    assert original != serial[HOST] and len(set(cache.values())) == 3
    a.stage(alt)
    def start(target, out):
        return subprocess.Popen(command(a.cc,a.paths,out,target,cache=a.cache), cwd=a.work, env=ENV,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    def collect(proc):
        try:
            return proc.communicate(timeout=TIMEOUT)
        except BaseException:
            if proc.poll() is None: proc.kill()
            proc.communicate()
            raise
    def verify(target, out, p):
        stdout, stderr = collect(p)
        data = out.read_bytes() if out.exists() else b''
        a.log(race=target, rc=p.returncode, sha=digest(data), stdout=stdout.decode('utf8','replace'))
        assert not stderr and p.returncode == 0 and json.loads(stdout)['ok'] and data == serial[target]
    for second in (HOST,OTHER):
        out1, out2 = [a.work/(name+second+'.exe') for name in ('a-', 'b-')]
        with start(HOST,out1) as p1, start(second,out2) as p2:
            overlap = p1.poll() is None and p2.poll() is None
            verify(HOST,out1,p1)
            verify(second,out2,p2)
        published = a.cache.read_bytes()
        a.log(overlap=overlap, published=digest(published))
        assert overlap, 'concurrent run inconclusive, no process overlap observed'
        assert published in (cache['original'],cache[HOST],cache[second]), 'unknown published cache image'
        assert a.pair('after race', alt, 4098) == serial[HOST]
        assert a.pair('after race warm', alt, 4098, mode='noop') == serial[HOST]
        assert a.pair('restore prior', src, 4097) == original
        a.stage(alt)
    interrupted = a.work/'interrupt.exe'
    before = a.cache.read_bytes()
    with start(HOST,interrupted) as child:
        killed = False
        try:
            child.wait(timeout=0.005)
        except subprocess.TimeoutExpired:
            if child.poll() is None:
                child.kill()
                killed = True
        collect(child)
        state = a.cache.read_bytes()
        a.log(killed=killed, rc=child.returncode, cacheSha=digest(state),
              artifact=snapshot(interrupted))
        assert killed and child.returncode != 0, 'inconclusive, child finished before interruption'
        assert state in (before,cache[HOST]), 'partial or unexpected cache survived interrupt'
        assert not interrupted.exists() or interrupted.read_bytes() == serial[HOST]
    assert a.pair('interrupted writer recovery', alt, 4098) == serial[HOST]
    assert a.pair('recovery warm', alt, 4098, mode='noop') == serial[HOST]

def stage_compiler(a, root):
    names = {'platform/sources.txt','platform/inputs.txt','seed/sources.txt','host/history.gya'}
    for manifest in sorted(names):
        if manifest.endswith('.txt'):
            names.update((root/manifest).read_text('ascii').splitlines())
    copied = {}
    for leaf in sorted(names):
        assert re.fullmatch(r'[\w-]+/[\w-]+\.(?:gya?|txt)', leaf), leaf
        src, dst = root/leaf, a.work/leaf
        assert src.resolve().is_relative_to(root) and dst.resolve().is_relative_to(a.work)
        dst.parent.mkdir(exist_ok=True)
        data = src.read_bytes()
        assert b'\0' not in data
        data.decode('utf8')
        write(dst, data)
        copied[leaf] = digest(data)
    a.log(manifest=copied)
    return a.work/'src/inline.gy'

def self_test(a, root):
    src = stage_compiler(a, root)
    text = src.read_bytes()
    policy = b'fn inline_policy()->bool { return true; }'
    assert text.count(policy) == 1
    base = a.pair('rebuild cold', None, mode='refresh')
    assert a.pair('rebuild warm', None, mode='noop') == base
    src.write_bytes(text.replace(policy,policy.replace(b'true',b'false')))
    changed = a.pair('rebuild changed policy', None, mode='refresh')
    assert changed != base
    src.write_bytes(text)
    assert a.pair('rebuild restored policy', None, mode='refresh') == base
    manifest = a.work/'platform/sources.txt'
    listing = manifest.read_bytes()
    moved = listing.replace(b'src/kernel_alloc.gy',b'src/moved_g03.gy')
    assert listing != moved
    write(a.work/'src/moved_g03.gy',(a.work/'src/kernel_alloc.gy').read_bytes())
    manifest.write_bytes(moved)
    assert a.pair('rebuild moved manifest entry', None) == base
    added = a.work/'src/audit_g03.gy'
    write(added,b'fn audit_g03()->i64{return 17;}\n')
    manifest.write_bytes(moved.rstrip(b'\r\n')+b'\nsrc/audit_g03.gy\n')
    assert a.pair('rebuild added entry', None) != base
    added.write_bytes(added.read_bytes().replace(b'17',b'false'))
    a.pair('rebuild invalid added entry', None, error='S305')
    manifest.write_bytes(moved.rstrip(b'\r\n')+b'\n../outside.gy')
    a.pair('rebuild invalid manifest', None, error='S507')
    manifest.write_bytes(listing)
    assert a.pair('rebuild removed entry', None) == base
    # Same absolute compiler path, a changed compiler and unchanged inputs.
    binary = a.work/('swapped.exe' if WIN else 'swapped')
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os,'O_BINARY',0)
    with os.fdopen(os.open(binary,flags,0o700),'wb') as f:
        f.write(base)
    child = Audit(binary, a.work/'compiler-swap')
    app = 'const K=7;fn step(x:i64)->i64{return x+K;}fn main()->i64{return step(9)*2;}'
    image = child.pair('ordinary compiler', app, 32)
    assert inlined(child) > 0
    binary.write_bytes(changed)
    child.log(replacement=digest(changed))
    assert child.pair('changed compiler', app, 32, mode='refresh') != image
    assert inlined(child) == 0
    binary.write_bytes(base)
    assert child.pair('compiler restored', app, 32, mode='refresh') == image
    a.log(otherPairs=child.count)

def self_random(a, root, seed):
    from itertools import permutations
    src = stage_compiler(a, root)
    raw = src.read_bytes()
    starts = [m.start() for m in re.finditer(rb'(?m)^fn ',raw)]
    assert len(starts) >= 7
    blocks = [raw[i:j] for i,j in zip(starts[:6],starts[1:7])]
    assert all(not re.search(rb'(?m)^(const|struct) ',b) for b in blocks)
    identity = tuple(range(len(blocks)))
    orders = Random(seed).sample([p for p in permutations(identity) if p != identity], EDITS)
    last = a.pair('rebuild seed', None)
    for i, order in enumerate(orders, 1):
        data = raw[:starts[0]]+b''.join(blocks[k] for k in order)+raw[starts[6]:]
        src.write_bytes(data)
        a.log(compilerEdit=i, order=order, inputSha=digest(data))
        image = a.pair(f'compiler edit-{i}', None, mode='refresh')
        assert image != last, 'independent full rebuild did not change after reordering'
        last = image

def main():
    if not __debug__:
        raise RuntimeError('Run without -O. Assertions are the oracle.')
    opts = ArgumentParser(description=__doc__)
    opts.add_argument('--compiler', required=True, type=Path)
    opts.add_argument('--native', type=Path, default=Path.cwd())
    opts.add_argument('--out', required=True, type=Path, help='fresh private directory')
    opts.add_argument('--suite', required=True, choices=['smoke','core','random','faults','race','self','self-random'])
    opts.add_argument('--seed', type=int, default=314159)
    args = opts.parse_args()
    root = args.native.resolve(strict=True)
    a = Audit(args.compiler.resolve(strict=True),args.out.resolve())
    report = dict(suite=args.suite, seed=args.seed, ok=False)
    a.log(**report)
    try:
        if args.suite in ('core','smoke'): core(a, args.suite == 'smoke')
        elif args.suite == 'random': random_edits(a,args.seed)
        elif args.suite == 'faults': faults(a)
        elif args.suite == 'race': race(a)
        elif args.suite == 'self': self_test(a,root)
        elif args.suite == 'self-random': self_random(a,root,args.seed)
        report['ok'] = not a.skips
    except BaseException as e:
        report['failure'] = repr(e)[:4096]
        raise
    finally:
        report.update(pairsStarted=a.count, skipped=a.skips)
        a.log(**report)
        data = json.dumps(report,sort_keys=True)
        write(a.work/'summary.json',data.encode('utf8'))
        print(data)
    if not report['ok']: raise SystemExit(2)

if __name__ == '__main__':
    main()
