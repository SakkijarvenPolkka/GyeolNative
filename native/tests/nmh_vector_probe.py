"""Parameterized NMH vector probe. Run with -I -B -S, one host compiler.

The arithmetic model below uses signed integers times powers of two, including
round-to-nearest-even after every FP operation. No compiler plan is an oracle.
Only the existing instruction-boundary decoder and CFG helpers are shared.
"""
import argparse
from collections import Counter
import ctypes as ct
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import re
import secrets
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fp_loop_audit import executable_ranges, graph, natural_loops
from meta_numeric import fixture_rows
from nmh_loop_shapes import classify
from variants import cc, root, dev_command

WIN = sys.platform == 'win32'
HOST = 'windows-x64' if WIN else 'linux-x64'
MASK = (1 << 64)-1


def signed(a):
    return ((a+(1 << 63)) & MASK) - (1 << 63)


class Values:
    def __init__(self, kind):
        self.kind = kind
        self.fp = kind != 'i64'
        self.width = 4 if kind == 'f32' else 2 if self.fp else 1
        self.frac, self.bias = (23, 127) if kind == 'f32' else (52, 1023)
        self.unit = 1 << self.frac
        self.sign = (2*self.bias+2)*self.unit
        self.inf = self.sign-self.unit
        self.mag = self.sign-1

    def literal(self, a):
        return a if self.kind == 'f32' else signed(a)

    def split(self, a):
        e, m = divmod(a & self.mag, self.unit)
        m += self.unit if e else 0
        return (-m if a & self.sign else m), max(1,e)-self.bias-self.frac

    def rounded(self, n, power, zero_sign=0):
        if not n:
            return zero_sign
        sign = self.sign if n < 0 else 0
        n = abs(n)
        scale = max(1-self.bias, n.bit_length()-1+power)-self.frac
        shift = scale-power
        if shift > 0:
            q, r = divmod(n, 1 << shift)
            halfway = 1 << (shift-1)
            q += int(r > halfway or r == halfway and (q & 1))
        else:
            q = n << -shift
        if q >= 2*self.unit:
            q >>= 1
            scale += 1
        exponent = scale+self.frac+self.bias
        if exponent > 2*self.bias:
            return sign | self.inf
        return sign | (q if q < self.unit else (exponent-1)*self.unit + q)

    def op(self, op, x, y):
        if not self.fp:
            return (x+y if op == '+' else x*y) & MASK
        # None denotes a computed NaN only. Raw input words have exact payloads.
        if x is None or y is None:
            return None
        a, b = x & self.mag, y & self.mag
        if max(a, b) > self.inf:
            return None
        s = (x ^ y) & self.sign
        if max(a, b) == self.inf:
            if op == '*':
                return None if not min(a,b) else self.inf | s
            if a == b and s:
                return None
            return x if a == self.inf else y
        m, e = self.split(x)
        n, f = self.split(y)
        if op == '*':
            return self.rounded(m*n, e+f, s)
        k = min(e,f)
        return self.rounded((m << (e-k)) + (n << (f-k)), k, x & y & self.sign)

    def table(self, rng, size, edges):
        if not self.fp:
            row = [rng.getrandbits(64) for _ in range(size)]
            specials = [0, 1, MASK, 1 << 63, MASK >> 1, 1 << rng.randrange(32,63)]
        else:
            row = [self.rounded(rng.randrange(1,65536)*rng.choice((-1,1)),rng.randrange(-20,-8))
                   for _ in range(size)]
            payload = rng.randrange(1,self.unit//2)
            specials = [0, self.sign, 1, self.sign+1, self.unit-1, self.unit,
                        self.inf-1, self.inf, self.sign+self.inf, self.inf+payload,
                        self.sign+self.inf+payload, self.inf+self.unit//2+payload]
        if edges:
            for i, v in zip(rng.sample(range(size), len(specials)), specials):
                row[i] = v
        return row

    def compare(self, raw, expected, counts):
        if len(raw) != len(expected):
            return ('size', len(raw), len(expected))
        for k, (got, ref) in enumerate(zip(raw, expected)):
            if got != self.literal(got & (self.sign*2-1 if self.fp else MASK)):
                return ('word-domain', k, got)
            if ref is None:
                if (got & self.mag) < self.inf+self.unit//2:
                    return ('quiet-NaN', k, got)
                counts['computed_nan'] += 1
            elif got != self.literal(ref):
                return ('bit-mismatch', k, got, self.literal(ref))
            elif self.fp and (ref & self.mag) > self.inf and not (ref & (self.unit//2)):
                counts['raw_snan'] += 1
        counts['words'] += len(raw)


def expression(rng):
    # Independent values may be bound in either order. Keep the first checked
    # load A ahead of B, and never permute or reassociate floating operands.
    tree = ['*','a','b']
    for j in range(rng.randint(1, 2)):
        leaf = 'a' if j == 0 else rng.choice(('a','b'))
        op = '+' if j == 0 else rng.choice(('+','*'))
        tree = [op,leaf,tree] if leaf == 'a' and rng.randrange(2) else [op,tree,leaf]
    return tree


def render(tree, a, b):
    if isinstance(tree, str):
        return a if tree == 'a' else b
    op, l, r = tree
    return '('+render(l,a,b)+op+render(r,a,b)+')'


def evaluate(tree, arithmetic, a, b):
    if isinstance(tree, str):
        return a if tree == 'a' else b
    op,l,r = tree
    return arithmetic(op, evaluate(l,arithmetic,a,b),evaluate(r,arithmetic,a,b))


# The roles below are reporting labels only. Each module gets fresh identifiers.
ROLES = ('expanded', 'bound', 'interchanged', 'overlap', 'overlap_bound', 'readback', 'extra')
REL = {'expanded':0, 'bound':0, 'interchanged':0, 'overlap':1, 'overlap_bound':1}


def module(seed, model, length):
    t, width = model.kind, model.width
    rng = random.Random(str(seed)+'/'+t)
    size = length or rng.randint(16,28)
    lens = [size, size+rng.randint(-2,2), size+rng.randint(0,4)]
    banks = [[model.table(rng,n,edge) for n in lens] for edge in (False, True)]
    tree = expression(rng)
    u, v = rng.randint(-13,13), rng.randint(-13,13)
    q = rng.randrange(max(2,width))
    gap = rng.randint(1,max(2,width))
    names = rng.sample(range(10000000),len(ROLES)+4)
    i, a, b, c = ['t'+str(n) for n in names[-4:]]
    text, dispatch, marks = '', [], {}
    kernels, obligations = {}, {}
    for j, role in enumerate(ROLES):
        kernel = 'v'+str(names[j])
        kernels[role] = kernel
        defs = [f'let {a}=lo+({u});', f'let {c}=dest+({v});', f'let {b}={q};']
        if role == 'interchanged':
            defs.reverse()
        def idx(name, rev):
            return f'{i}+{name}' if rev else f'{name}+{i}'
        rev = role == 'interchanged'
        x = ('z' if role.startswith('overlap') else 'x')+'['+idx(a,rev)+']'
        w = 'w['+idx(b,not rev)+']'
        z = 'z['+idx(c,rev)+']'
        extra = f'x[{i}+({a}+{gap})]'
        before, read = '', x
        if role in ('bound','overlap_bound'):
            before, read = f'let item={x}; ', 'item'
        if role == 'readback':
            before, read = f'{z}={x}; ', z
        rhs = render(tree,read,w)
        if role == 'extra':
            rhs += '+'+extra
        body = f'{before}{z}={rhs};'
        bits = 32 if t == 'f32' else 64
        need = classify(body, widths=dict(x=bits, w=bits, z=bits), counter=i, symbols=(a,b,c))
        obligations[role] = dict(fallback=need.fallback, addresses=len(need.addresses),
                                 operations=need.operations)
        line = f'    for {i} in 0..n {{ {body} }}'
        text += (f'fn {kernel}(x:vec[{t}],w:vec[{t}],z:mut vec[{t}],n:i64,lo:i64,dest:i64)->unit {{\n'
                 +'    '+' '.join(defs)+'\n')
        marks[role] = {k:(text.count('\n')+1,line.index(token)+token.index('[')+1)
                       for k,token in [('a',x),('b',w),('out',z),('extra',extra)] if token in line}
        text += line+'\n}\n'
        dispatch.append(f'    if code%{len(ROLES)}=={j} {{ {kernel}(x,w,z,n,lo,dest); }}')
    setup, finish = [], []
    for j, name in enumerate('xwz'):
        table = name.upper()+'VALUE'
        raw = ','.join(str(model.literal(x)) for bank in banks for x in bank[j])
        text += f'const {table}=[{raw}];\n'
        init = f'{table}[bank*{lens[j]}+j]'
        expose = name+'[j]'
        if model.fp:
            init = f'{t}_from_bits({init})'
            expose = f'{t}_bits({expose})'
        setup.append(f'    vec {name}:{t}; for j in 0..{lens[j]} {{ vec_push({name},{init}); }}')
        finish.append(f'    for j in 0..{lens[j]} {{ print({expose}); }}')
    text += ('fn main(n:i64,lo:i64,dest:i64,code:i64)->unit {\n'
             +f'    let bank=code/{len(ROLES)};\n'+'\n'.join(setup+dispatch+finish)+'\n}\n')
    return text, dict(seed=seed,kind=t,shape=lens,lanes=width,tree=tree,delta=[u,v],q=q,
                      gap=gap,names=kernels,sites=marks,requirements=obligations),banks


def cases(meta):
    x,w,z = meta['shape']
    width = meta['lanes']
    q = meta['q']
    rng = random.Random(str(meta['seed'])+'cases'+meta['kind'])
    end = min(x-meta['gap'],w-q,z)
    out = [(0,-1,-1,1), (1,0,0,1), (end,0,0,0), (end,0,0,1)]
    for shift in range(max(2,width)):
        out += [(max(1,width-1),shift,0,1), (width,shift,shift,0),
                (2*width+1,0,shift,0)]
    out += [(2*width+1,0,width,1), (width+1,1,0,1),
            (width+1,-1,-1,0), (width+1,0,-1,1),
            (width+1,x-width,z-width,1), (w-q+1,0,0,0),
            (2,(1<<63)-1,0,0)]
    rng.shuffle(out)
    return list(dict.fromkeys(out))


def reference(m, model, data, role, case):
    n, start, dst, bank = case
    x,w,z = [list(v) for v in data[bank]]
    source = z if role.startswith('overlap') else x
    def access(buf, index, label):
        index = signed(index)
        if index < 0 or index >= len(buf):
            raise IndexError(label)
        return index
    try:
        for i in range(n):
            a = source[access(source,start+i,'a')]
            if role == 'readback':
                j = access(z,dst+i,'out')
                z[j] = a
                a = z[j]
            b = w[access(w,m['q']+i,'b')]
            result = evaluate(m['tree'],model.op,a,b)
            if role == 'extra':
                k = access(x,start+i+m['gap'],'extra')
                result = model.op('+',result,x[k])
            z[access(z,dst+i,'out')] = result
        return x+w+z,None
    except IndexError as err:
        line,col = m['sites'][role][err.args[0]]
        return [],f'R007 {line}:{col} '

class StopQA(Exception):
    pass


def resident(handle):
    c = ct.c_size_t
    class Info(ct.Structure):
        _fields_ = [('size',ct.c_uint32),('faults',ct.c_uint32),('peak',c),('now',c),('rest',c*6)]
    record = Info()
    n = ct.sizeof(record)
    record.size = n
    if not ct.windll.kernel32.K32GetProcessMemoryInfo(ct.c_void_p(handle),ct.byref(record),n):
        raise StopQA('cannot measure QA process memory')
    return record.peak


def memory(report, handle=None):
    if not WIN:
        return
    stat = (ct.c_uint64*8)()
    stat[0] = ct.sizeof(stat)
    if not ct.windll.kernel32.GlobalMemoryStatusEx(ct.byref(stat)):
        raise StopQA('cannot check available memory')
    report['minAvailable'] = min(report.get('minAvailable',stat[2]),stat[2])
    if stat[2] < 1 << 30:
        raise StopQA('less than 1 GiB free')
    peak = resident(-1) + (resident(handle) if handle is not None else 0)
    report['peakSum'] = max(report.get('peakSum',0),peak)
    if peak >= 300 << 20:
        raise StopQA('process peaks reached 300 MiB')


def call(cmd, work, report):
    memory(report)
    env = {'PATH':''}
    if WIN:
        env.update((k,os.environ[k]) for k in ('SystemRoot','windir') if k in os.environ)
    with subprocess.Popen(cmd, cwd=work, env=env, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        try:
            out,err = p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.communicate()
            raise StopQA('child timeout: '+str(cmd[:3]))
        memory(report, int(p._handle) if WIN else None)
        return p.returncode, out, err


def audit(body, model):
    rows = fixture_rows(body)
    edges,pred,seen,_ = graph(rows)
    result = Counter()
    for nodes in natural_loops(edges,pred,seen).values():
        ops = {rows[x].op for x in nodes}
        if {'jb','call'} <= ops:
            result['checked'] += 1
        if 'jb' in ops or 'call' in ops:
            continue
        if not model.fp:
            if 'imul' in ops:
                result['affine'] += 1
            continue
        packed = 'ps' if model.width == 4 else 'pd'
        if not {'mul'+packed,'add'+packed} <= ops:
            continue
        code = [rows[x].encoded for x in nodes]
        # These memory accesses are checked on decoded instruction boundaries.
        moves = {m[1] for raw in code if (m:=re.match(
            rb'[\xf3\x66][\x40-\x4f]?\x0f([\x6f\x7f])(.)(.)',raw,re.S))
            and m[2][0] < 192 and (m[2][0]&7)==4 and (m[3][0]>>6) == (2 if model.width==4 else 3)}
        step = any(re.fullmatch(rb'[\x48-\x4f][\x81\x83][\xc0-\xc7].+',b,re.S)
                   and int.from_bytes(b[3:],'little') == model.width for b in code)
        if len(moves)==2 and step:
            result['packed'] += 1
        else:
            result['unclassifiedPacked'] += 1
    return result


def check_coverage(module, planned, actual):
    """Dropping, duplicating or replacing one trial must not create a pass."""
    difference = Counter(planned)
    difference.subtract(actual)
    missing = [(k, n) for k, n in difference.items() if n]
    if missing:
        module['unscored'].append(['incomplete or duplicate trials', missing])


def grade(compiler, work, model, seed, length, report):
    text,m,banks = module(seed,model,length)
    work.mkdir()
    src = work/'input.gy'
    src.write_bytes(text.encode('ascii'))
    exe = work/('probe.exe' if WIN else 'probe.elf')
    rows, counts = [], Counter()
    m.update(sourceSha=sha256(src.read_bytes()).hexdigest(),directory=work.name,counts=counts,
             code={},loss=[],unsupported=[],wrong=[],unscored=[],fallback=Counter())
    report['modules'].append(m)
    for cmd in (['check',src,'--json'],['build',src,'-o',exe],['inspect',src,'--symbols']):
        rc,out,err = call(dev_command(compiler,*cmd),work,report)
        if rc or err or (cmd[0]=='check' and not json.loads(out)['ok']):
            target='unsupported' if cmd[0]=='check' and rc==1 else 'unscored'
            m[target].append([cmd[0],rc,(err or out)[:700].decode('utf8','replace')])
            return
    symbols = json.loads(out)
    assert symbols['target']==HOST
    bodies = {f['name']:f['machine']['body'] for f in symbols['functions'] if f['name'] in m['names'].values()}
    image = exe.read_bytes()
    m['imageSha'] = sha256(image).hexdigest()
    for role,name in m['names'].items():
        lo,hi=(bodies[name][key] for key in ('start','end'))
        assert any(a<=lo<hi<=b<=len(image) for a,b in executable_ranges(image,HOST))
        try:
            evidence=audit(image[lo:hi],model)
            m['code'][role] = evidence
            if evidence['unclassifiedPacked']:
                m['unscored'].append([role,'unknown packed memory or induction encoding'])
            reason=m['requirements'][role]['fallback']
            if reason:
                m['fallback'][reason] += 1
            elif not evidence['checked'] or not evidence['packed' if model.fp else 'affine']:
                m['loss'].append(role)
        except (AssertionError,IndexError,ValueError) as error:
            m['unscored'].append([role,str(error)])
    schedule = cases(m)
    if not schedule or not ROLES or len(set(ROLES)) != len(ROLES) or set(ROLES) != set(m['names']):
        raise StopQA('empty schedule or inconsistent roles')
    for case in schedule:
        n,start,dst,bank=case
        raw_seen={}
        for j, role in enumerate(ROLES):
            expected,site=reference(m,model,banks,role,case)
            args=[n,signed(start-m['delta'][0]),signed(dst-m['delta'][1]), j+bank*len(ROLES)]
            rc,out,err=call([exe,*map(str,args)],work,report)
            key=[role,args]
            issue=None
            if rc != (2 if site else 0) or (not err.startswith(site.encode()) if site else bool(err)):
                issue=['exit/first-fault',rc,site,err[:200].decode('utf8','replace')]
            else:
                try:
                    issue=model.compare(list(map(int,out.splitlines())),expected,counts)
                except ValueError:
                    issue=['non-numeric',out[:160].decode('ascii','replace')]
            if not issue and role in REL and not site:
                group=REL[role]
                first=group not in raw_seen
                peer=raw_seen.setdefault(group,out)
                if peer!=out:
                    issue=['equivalent bits',next((k for k,(x,y) in enumerate(
                        zip(peer.splitlines(),out.splitlines())) if x!=y),None)]
                else:
                    counts['pairs'] += int(not first)
            if issue:
                m['wrong'].append([key,issue])
            else:
                counts['fault' if site else 'complete'] += 1
            if site:
                m['fallback']['invalid interval'] += 1
            elif model.fp and not m['requirements'][role]['fallback'] and n < model.width:
                m['fallback']['tail only'] += 1
            elif model.fp and role.startswith('overlap') and 0<dst-start<model.width:
                m['fallback']['forward dependence'] += 1
            rows.append([role,case,args,site,rc,sha256(out+b'\0'+err).hexdigest(),issue])
    check_coverage(m, ((r, case) for r in ROLES for case in schedule),
                   ((r, case) for r, case, *_ in rows))
    if not counts['complete'] or not counts['fault'] or not counts['pairs']:
        m['unscored'].append(['missing normal, trap or paired observation'])
    if not any(not req['fallback'] for req in m['requirements'].values()):
        m['unscored'].append(['no fast path obligation'])
    (work/'trials.json').write_text(json.dumps(rows),encoding='ascii')



def distance_pair(compiler, work, model, seed, length, report):
    """Hold the whole vector and bounds fixed, change only the forward distance."""
    rng = random.Random(str(seed)+'pair/'+model.kind)
    size = length or rng.randint(18,34)
    lo = rng.randint(1,min(4,size-2*(model.width+1)-3))
    n = (size-lo-3)//2
    hi = lo+n
    assert 0 < lo < hi and hi+n+2 < size and n > model.width
    t = model.kind
    z = model.table(rng,size,False)
    if model.fp:
        one = model.rounded(1,0)
        z[0],z[-1] = model.sign+model.inf+3, model.inf+11
        z[lo],z[lo+1] = model.rounded(3,-1),model.rounded(-5,0)
    else:
        one = 1
        z[0],z[-1] = MASK-7, (1<<63)+41
        z[lo],z[lo+1] = (1<<63)-1, 5
    raw = ','.join(str(model.literal(v)) for v in z)
    cast = 'INPUT[j]' if not model.fp else f'{t}_from_bits(INPUT[j])'
    bits = 'z[j]' if not model.fp else f'{t}_bits(z[j])'
    inc = {'f32':'to_f32(1)', 'f64':'1.0', 'i64':'1'}[t]
    name = 'v'+str(rng.randrange(10**7))
    text = f"""const INPUT=[{raw}];
fn {name}(z:mut vec[{t}],lo:i64,hi:i64,d:i64)->unit {{
    let one={inc};
    for i in lo..hi {{ z[d+i]=z[i]+one; }}
}}
fn main(lo:i64,hi:i64,d:i64)->unit {{
    vec z:{t};
    for j in 0..{size} {{ vec_push(z,{cast}); }}
    {name}(z,lo,hi,d);
    for j in 0..{size} {{ print({bits}); }}
}}
"""
    work.mkdir()
    src = work/'input.gy'
    src.write_bytes(text.encode('ascii'))
    exe = work/('probe.exe' if WIN else 'probe.elf')
    m = dict(seed=seed,kind=t,size=size,n=n,prefix=lo,suffix=size-hi-(n+2),
             counts=Counter(),sourceSha=sha256(src.read_bytes()).hexdigest(),
             wrong=[],unsupported=[],unscored=[],loss=[],trials=[])
    report['modules'].append(m)
    for cmd in (['check',src,'--json'],['build',src,'-o',exe]):
        rc,out,err=call(dev_command(compiler,*cmd),work,report)
        if rc or err or (cmd[0]=='check' and not json.loads(out)['ok']):
            m['unsupported' if cmd[0]=='check' and rc==1 else 'unscored'].append(
                [cmd[0],rc,(err or out)[:500].decode('utf8','replace')])
            return
    m['imageSha']=sha256(exe.read_bytes()).hexdigest()
    for d in (1,n+2):
        expected = z.copy()
        snapshot = z.copy()
        for i in range(lo,hi):
            expected[d+i] = model.op('+',expected[i],one)
            snapshot[d+i] = model.op('+',z[i],one)
        witness = [i for i in range(size) if expected[i]!=snapshot[i]]
        assert bool(witness)==(d==1)
        args = [lo,hi,d]
        rc,out,err=call([exe,*map(str,args)],work,report)
        try:
            actual = list(map(int,out.splitlines()))
        except ValueError:
            actual = []
        issue = model.compare(actual,expected,m['counts'])
        untouched = list(range(lo+d))+list(range(hi+d,size))
        guarded = len(actual)==size and all(actual[i]==model.literal(z[i]) for i in untouched)
        if rc or err or issue or not guarded:
            m['wrong'].append([args,rc,err[:120].decode('utf8','replace'),issue,guarded])
        else:
            m['counts']['complete']+=1
            m['counts']['unchanged_words']+=len(untouched)
        m['trials'].append(dict(args=args,output=actual,unwritten=untouched,
                                expected=[model.literal(x) for x in expected],snapshotMismatch=witness))
    check_coverage(m, (1, n+2), (row['args'][2] for row in m['trials']))
    (work/'trials.json').write_text(json.dumps(m['trials']),encoding='ascii')


def main(default_path):
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--compiler',default=cc,type=Path)
    ap.add_argument('--seed',action='append',type=lambda s:int(s,0))
    ap.add_argument('--type',action='append',choices=('f32','f64','i64'))
    ap.add_argument('--length',type=int,choices=range(14,49),metavar='14..48')
    ap.add_argument('--out',type=Path,help='fresh output directory, never overwritten')
    ap.add_argument('--distance-pair',action='store_true',
                    help='only z[d+i]=z[i]+1 with d=1 or n+2 and two guard regions')
    opt=ap.parse_args()
    seeds=list(dict.fromkeys(opt.seed or [secrets.randbits(64)]))
    kinds=list(dict.fromkeys(opt.type or ['f32','f64','i64']))
    compiler=opt.compiler.resolve(strict=True)
    if opt.out:
        out=opt.out.resolve()
        out.mkdir()
    else:
        out=default_path
    report=dict(host=HOST,compiler=str(compiler),compilerSha=sha256(compiler.read_bytes()).hexdigest(),
                scriptSha=sha256(Path(__file__).read_bytes()).hexdigest(),seeds=seeds,types=kinds,
                length=opt.length,distancePair=opt.distance_pair,modules=[],planned=len(kinds)*len(seeds))
    if opt.out:
        print('out',out,'seeds',seeds,flush=True)
    start=monotonic()
    try:
        for i,seed in enumerate(seeds):
            for t in kinds:
                evaluate_module=distance_pair if opt.distance_pair else grade
                evaluate_module(compiler,out/f'{i}-{t}',Values(t),seed,opt.length,report)
                m=report['modules'][-1]
                print(i,t,dict(m['counts']),'loss',m['loss'],'wrong',m['wrong'][:1],
                      'unsupported',m['unsupported'][:1],'unscored',m['unscored'][:1],flush=True)
    except StopQA as reason:
        report['stopped']=str(reason)
    finally:
        report['seconds']=round(monotonic()-start,3)
        report['totals']={key:sum(len(m[key]) for m in report['modules'])
                          for key in ('wrong','loss','unsupported','unscored')}
        report['counts']=dict(sum((m['counts'] for m in report['modules']),Counter()))
        planned = Counter((s,t) for s in seeds for t in kinds)
        actual = Counter((m['seed'],m['kind']) for m in report['modules'])
        if actual != planned or not report['counts'].get('complete'):
            report.setdefault('stopped','missing modules or successful executions')
        (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf8')
        scored=report['counts'].get('complete',0)+report['counts'].get('fault',0)
        ok='stopped' not in report and not any(report['totals'].values())
        print(json.dumps(dict(host=HOST, ok=ok, passed=scored, counts=report['counts'],
                              totals=report['totals'], stop=report.get('stopped'), seeds=seeds)))
    if 'stopped' in report or report['totals']['unscored'] or report['totals']['unsupported']:
        return 2
    return int(any(report['totals'].values()))


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('requires Python assertions')
    with TemporaryDirectory(dir=root/'build', prefix='nmh-probe-') as tmp:
        sys.exit(main(Path(tmp)))
