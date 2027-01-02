#!/usr/bin/env python3
"""Direct hosted CLI differential test for guarded loop-invariant motion.

Run on Linux for a structural audit of both targets with GNU objdump.
Use --native to identify the arithmetic oracle and byte reader.
The verifier and both compilers are standalone executables.
"""
import argparse
import collections
import hashlib
import json
import re
from fractions import Fraction
from pathlib import Path
from random import Random
import shutil
import subprocess
import sys

if not __debug__:
    raise RuntimeError("assertions required")

MASK=(1<<64)-1
def signed(a):
    return ((a+(1<<63)) & MASK)-(1<<63)

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def record(path, data):
    path.write_text(json.dumps(data,sort_keys=True,indent=2)+'\n',encoding='utf-8')

def trace(path, data):
    with path.open('a',encoding='utf-8') as f:
        f.write(json.dumps(data,sort_keys=True)+'\n')

# Include signed zeros, normal and subnormal numbers, infinities, signaling
# and quiet NaNs. Interpret every decimal word in Gyeol as a signed i64.
SAMPLES={
  32:[0x3f800001,0x80000000,0x80000001,0,0x3f7fffff,0x7f7fffff,0x7f800000,
      0xff800000,0x7f800019,0xffc12345,0x3e000000,0x00800000,0xbe800000],
  64:[0x3ff0000000000001,1<<63,(1<<63)+1,0,0x3fefffffffffffff,0x7fefffffffffffff,
      0x7ff0000000000000,0xfff0000000000000,0x7ff0000000000019,0xfff8000001234567,
      0x3fc0000000000000,0x0010000000000000,0xbfd0000000000000]}
N=len(SAMPLES[32])
FILL={32:0x7f800045,64:0x7ff0000000000045}
assert N==len(SAMPLES[64])

def ieee(width):
    return single if width==32 else double

def binary(w,op,a,b):
    f=ieee(w)
    for raw in (a,b):
        if (raw & f.MAG)>f.INF:
            return raw | f.NAN   # x86 preserves the first NaN's sign and payload
    if op in ('+','-'):
        r=f.add(a,b if op=='+' else b^f.SIGN)
    elif w==32:
        r=f.product(a,b,divide=(op=='/'))
    else:
        r=(f.div if op=='/' else f.mul)(a,b)
    if r==f.NAN:
        return r | f.SIGN         # invalid with no NaN input
    return r

def convert(src,dst,bits):
    f,g=ieee(src),ieee(dst)
    if (bits & f.MAG)>f.INF:
        payload=bits & ((1<<(23 if src==32 else 52))-1)
        return (g.SIGN if bits & f.SIGN else 0) | g.NAN | (payload<<29 if dst==64 else payload>>29)
    return single.convert(bits,f,g)

def truncdiv(a,b):
    return signed((abs(a)//abs(b)) * (-1 if (a<0)!=(b<0) else 1))

# Each definition pairs public syntax with an independent word-level
# expression. 'once' requires the listed arithmetic to stay out of all
# reachable loops. A negative case makes no new performance requirement.
def specimens(rng,extended=False):
    cases=[]
    def add(label,expr,expected,w=32,*,style='word',pack=True,once=(),before='',after='',guard=False,
            binding='',division=False,precedence=False,body_op=None):
        cases.append(dict(label=label,expr=expr,expected=expected,w=w,style=style,
                          pack=pack,once=once,before=before,after=after,guard=guard,
                          binding=binding,division=division,precedence=precedence,
                          body_op=body_op))
    e=single.encode
    d=double.encode
    def scale(x,k): return binary(32,'*',x,k)
    k=rng.choice([3,5,9,13,29,45])
    add('word_chain',f'x[i]*to_f32((a+b)*{k})',
        lambda a,b,i,x:scale(x,e(signed((a+b)*k))),once=('cvtsi2ss',))
    add('reordered',f'to_f32({k}*(b+a))*x[i]',
        lambda a,b,i,x:scale(e(signed(k*(b+a))),x),once=('cvtsi2ss',))
    add('bit_chain','f32_from_bits(a^b)',
        lambda a,b,i,x:(a^b)&single.MASK)
    add('double_bits','f64_from_bits(a^b)',
        lambda a,b,i,x:(a^b)&MASK,64)
    add('double_param','to_f32(-((a+b)*b))',
        lambda a,b,i,x:convert(64,32,double.SIGN^binary(64,'*',binary(64,'+',a,b),b)),
        style='raw64',once=('addsd','mulsd','cvtsd2ss'))
    add('double_map','x[i]*(-(a-b))',
        lambda a,b,i,x:binary(64,'*',x,double.SIGN^binary(64,'-',a,b)),64,
        style='raw64',once=('subsd',))
    add('float_fill','-((a-b)*b)',
        lambda a,b,i,x:single.SIGN^scale(binary(32,'-',a,b),b),style='raw32',once=('subss','mulss'))
    add('float_map','x[i]*(a+b)',
        lambda a,b,i,x:scale(x,binary(32,'+',a,b)),style='raw32',once=('addss',))
    add('word_widen','to_f64(a-b)',
        lambda a,b,i,x:d(signed(a-b)),64,once=('cvtsi2sd',))
    add('float_widen','to_f64(a+b)',
        lambda a,b,i,x:convert(32,64,binary(32,'+',a,b)),64,style='raw32',once=('addss','cvtss2sd'))
    add('narrow_wide','to_f32(to_f64(a)+to_f64(b))',
        lambda a,b,i,x:convert(64,32,binary(64,'+',d(a),d(b))),once=('cvtsi2sd','addsd','cvtsd2ss'))
    add('cancel','(a+b)-a',
        lambda a,b,i,x:binary(32,'-',binary(32,'+',a,b),a),
        style='raw32',once=('addss','subss'))
    add('literal_divisor','x[i]*to_f32((a-b)/7)',
        lambda a,b,i,x:scale(x,e(truncdiv(signed(a-b),7))),once=('cvtsi2ss',))
    add('shared_private','x[i]*(t+t)',
        lambda a,b,i,x:scale(x,binary(32,'+',e(signed(a-b)),e(signed(a-b)))),
        binding='let t=to_f32(a-b);',once=('cvtsi2ss','addss'))
    add('shared_public','x[i]*t+(t+t)',
        lambda a,b,i,x:binary(32,'+',scale(x,e(signed(a-b))),binary(32,'+',e(signed(a-b)),e(signed(a-b)))),
        binding='let t=to_f32(a-b);',once=('cvtsi2ss',))
    add('repeated_word','x[i]*to_f32(a+b)+to_f32(a-b)',
        lambda a,b,i,x:binary(32,'+',scale(x,e(signed(a+b))),e(signed(a-b))),once=('cvtsi2ss',))
    add('same_home','(a*a)-(b*b)',
        lambda a,b,i,x:binary(64,'-',binary(64,'*',a,a),binary(64,'*',b,b)),
        64,style='raw64',once=('mulsd','subsd'))
    add('counter','to_f32((i+a)*b)',lambda a,b,i,x:e(signed((i+a)*b)),
        pack=False,body_op='cvtsi2ss')
    add('late_write','to_f32((cur+b)*3)',lambda a,b,i,x:e(signed((a+i+b)*3)),
        pack=False,before='var cur=a;',after='cur=cur+1;',body_op='cvtsi2ss')
    add('late_real','to_f32(cur+b)',lambda a,b,i,x:convert(64,32,binary(64,'+',a,b)),
        style='raw64',pack=False,before='var cur=a;',after='cur=cur+b;',body_op='cvtsd2ss')
    add('scalar_if','to_f32((a+b)*5)',lambda a,b,i,x:e(signed(5*(a+b))),
        guard=True,pack=False,body_op='cvtsi2ss')
    add('guarded_trap','to_f32(a/b)',lambda a,b,i,x:e(truncdiv(a,b)),
        guard=True,pack=False,division=True)
    add('divide','x[i]*to_f32(a/b)',lambda a,b,i,x:scale(x,e(truncdiv(a,b))),
        pack=False,division=True)
    add('first_fault','x[i+1]*to_f32(a/b)',lambda a,b,i,x:scale(x,e(truncdiv(a,b))),
        pack=False,division=True,precedence=True)
    add('read_dependent','to_f32(to_f64(x[i])+to_f64(a))',
        lambda a,b,i,x:convert(64,32,binary(64,'+',convert(32,64,x),d(a))),
        pack=False,body_op='cvtsd2ss')
    add('float_division','to_f32(a/b)',
        lambda a,b,i,x:convert(64,32,binary(64,'/',a,b)),style='raw64',
        pack=False,body_op='divsd')
    add('sqrt','to_f32(sqrt_f64(a))',
        lambda a,b,i,x:convert(64,32,((a|double.NAN) if double.nan(a) else
            (double.SIGN|double.NAN) if a&double.SIGN and a!=double.SIGN else double.square_root(a))),
        style='raw64',pack=False,body_op='sqrtsd')
    # Vary the depth, arithmetic and operand orientation independently from names.
    for j in range(6):
        w=rng.choice([32,64])
        expr='a'
        ops=[]
        for _ in range(2+rng.randrange(4)):
            op=rng.choice(['+','-','*'])
            flip=bool(rng.getrandbits(1))
            ops.append((op,flip))
            expr=f'(b{op}{expr})' if flip else f'({expr}{op}b)'
        def eval_chain(a,b,i,x,ops=ops,w=w):
            for op,flip in ops:
                a=binary(w,op,b,a) if flip else binary(w,op,a,b)
            return a
        suffix='ss' if w==32 else 'sd'
        once=sorted({{'+':'add','-':'sub','*':'mul'}[op]+suffix for op,_ in ops})
        add('tree'+str(j),expr,eval_chain,w,style='raw'+str(w),once=once)
    if extended:
        eighth=d(Fraction(1,8))
        one_half=d(Fraction(3,2))
        def factor(a):
            return binary(64,'*',binary(64,'+',a,eighth),one_half)
        add('literal_duo','x[i]*to_f32((a+0.125)*1.5)',
            lambda a,b,i,x:scale(x,convert(64,32,factor(a))),style='raw64',
            once=('addsd','mulsd','cvtsd2ss'))
        add('literal_wide','(a+0.125)*1.5',lambda a,b,i,x:factor(a),64,
            style='raw64',once=('addsd','mulsd'))
        add('raw_neg','-f32_from_bits(a^b)',
            lambda a,b,i,x:single.SIGN^((a^b)&single.MASK))
        add('bit_shift','x[i]*to_f32((a^b)<<1)',
            lambda a,b,i,x:scale(x,e(signed((a^b)<<1))),once=('cvtsi2ss',))
        add('round_trip','to_f32(to_f64(a))',
            lambda a,b,i,x:convert(64,32,convert(32,64,a)),
            style='raw32',once=('cvtss2sd','cvtsd2ss'))
        add('old_opposite','x[i]*to_f32(-a)',
            lambda a,b,i,x:scale(x,convert(64,32,double.SIGN^a)),
            style='raw64',once=('cvtsd2ss',))
        def trunc(a):
            if double.nan(a): return 0
            if a==double.INF: return (1<<63)-1
            if a==double.INF|double.SIGN: return -(1<<63)
            return max(-(1<<63),min((1<<63)-1,int(double.finite(a))))
        add('truncation','to_f32(trunc_i64(a))',
            lambda a,b,i,x:e(trunc(a)),style='raw64',pack=False,body_op='cvttsd2si')
    rng.shuffle(cases)
    for c in cases:
        c['name']='p'+format(rng.getrandbits(48),'012x')
    return cases

FORMULA='@spec { range0: -2 2 range1: 0 3 result: add(mul(x0,3),x1) }'
LEAF='fn combine(a:i64,b:i64)->i64 { return a*3+b; }'
def module(cases):
    lines=[FORMULA,LEAF]
    calls=[]
    empty=next(k for k,c in enumerate(cases) if c['precedence'])
    for k,c in enumerate(cases):
        w=c['w']
        ty={'word':'i64','raw32':'f32','raw64':'f64'}[c['style']]
        a,b=(('l','r') if ty=='i64' else (f'{ty}_from_bits(l)',f'{ty}_from_bits(r)'))
        stmt=c['binding']+'y[i]='+c['expr']+';'+c['after']
        if c['guard']: stmt='if i>0 { '+stmt+' }'
        lines.extend([f"fn {c['name']}(x:vec[f{w}],y:mut vec[f{w}],n:i64,a:{ty},b:{ty})->unit {{",
                      f"    {c['before']}for i in 0..n {{ {stmt} }}",'}'])
        calls.append(f"    if tag=={k} {{ {c['name']}(x{w},y{w},n,{a},{b}); }}")
    lines.extend([f'const SRC{w}={[signed(x) for x in SAMPLES[w]]};' for w in [32,64]])
    lines.extend(['fn main(tag:i64,n:i64,l:i64,r:i64)->unit {',
                  '    vec x32:f32; vec x64:f64; vec y32:f32; vec y64:f64;',
                  f'    for i in 0..{N} {{',
                  f'        if tag!={empty} || r!=0 {{ vec_push(x32,f32_from_bits(SRC32[i])); }}',
                  '        vec_push(x64,f64_from_bits(SRC64[i]));',
                  f'        vec_push(y32,f32_from_bits({FILL[32]}));',
                  f'        vec_push(y64,f64_from_bits({FILL[64]}));',
                  '    }',*calls,
                  f'    for i in 0..{N} {{ print(f32_bits(y32[i])); print(f64_bits(y64[i])); }}',
                  '    print(combine(1,2));','}'])
    return '\n'.join(lines)+'\n'

def domain(c,rng):
    pairs=[]
    if c['style']=='word':
        pairs=[(57,-3),(31,0),(0,0),(-4,1),((1<<24)+1,-1),((1<<53)+1,3),
               (-(1<<63),7),((1<<63)-1,13),(-(1<<63),-1)]
        if c['label']=='double_bits': pairs.extend((signed(v),0) for v in SAMPLES[64])
        if c['label']=='bit_chain': pairs.extend((v,0) for v in SAMPLES[32])
    else:
        w=int(c['style'][-2:])
        f=ieee(w)
        pairs=[(f.ONE+1,f.ONE-1),(f.SIGN,0),(0,f.SIGN),(f.SIGN,f.SIGN),
               (f.INF,f.INF|f.SIGN),(f.INF-1,f.ONE+1),(f.NAN+19,f.INF+33),
               (1,f.ONE),(f.ONE,f.encode(1<<(-1+({32:26,64:55}[w])))),
               (f.ONE,f.encode(3)),(f.ONE|f.SIGN,f.ONE)]
        pairs.extend(zip(SAMPLES[w],reversed(SAMPLES[w])))
    pairs.extend((signed(rng.getrandbits(64)),signed(rng.getrandbits(64))) for _ in range(3))
    seen=set()
    for ix,(a,b) in enumerate(pairs):
        for n in ([-3,0,1,2,3,4,5,7,8,9,12,N,N+1] if ix<=1 else [N]):
            v=(n,signed(a),signed(b))
            if v not in seen:
                seen.add(v)
                yield v

def expected(text,c,n,a,b):
    def fail(code,at):
        start=text.index('fn '+c['name']+'(')
        site=text.index(at,start)+len(at)-1
        return (2,'',f'{code} {1+text.count(chr(10),0,site)}:{site-text.rfind(chr(10),0,site)} ')
    if c['style']!='word':
        mask=(1<<int(c['style'][-2:]))-1
        a,b=a&mask,b&mask
    w=c['w']
    result={w:[FILL[w]]*N for w in (32,64)}
    for i in range(n):
        if c['guard'] and not i: continue
        p=i+int(c['precedence'])
        if 'x[' in c['expr'] and (p>=N or (c['precedence'] and not b)):
            return fail('R007','x[')
        if c['division'] and b==0: return fail('R001','/')
        if i>=N: return fail('R007','y[')
        result[w][i]=c['expected'](a,b,i,SAMPLES[w][p])
        if c['label']=='late_real': a=binary(64,'+',a,b)
    return (0,''.join(f'{x}\n{signed(y)}\n' for x,y in zip(result[32],result[64]))+'5\n','')

def run(cwd,argv):
    p=subprocess.run([str(z) for z in argv],cwd=cwd,capture_output=True,timeout=15,env={'PATH':''})
    return p.returncode,p.stdout.decode(),p.stderr.decode()

def cli(folder,cc,args,rc=0):
    actual=run(folder,[cc,*args])
    trace(folder/'commands.jsonl',dict(tool=cc.name,args=[str(a) for a in args],actual=actual))
    assert actual[0]==rc and not actual[2], (args,actual[0],actual[1][:480],actual[2][:200])
    j=json.loads(actual[1])
    if rc==0 and args[0]=='dev':
        assert j['ok'] and j['mode']=='development' and j['certified'] is False, j
    return j

def parse_math(app,image,lo,hi,expression):
    # RC3 can interleave a skipped pool of binary64 operands with code.
    # Account for every byte. Each data word must be a source literal used
    # by a reachable, RIP-relative scalar operation, and every code segment
    # must pass the unmodified repository reader. Fail on an ambiguous pool.
    tool=shutil.which('objdump')
    constants={double.encode(Fraction(s)).to_bytes(8,'little')
               for s in re.findall(r'\b[0-9]+\.[0-9]+\b',expression)}
    possible=[]
    for at in range(lo,hi-5):
        if image[at]!=0xe9: continue
        n=int.from_bytes(image[at+1:at+5],'little',signed=True)
        start,end=at+5,at+5+n
        if n<=0 or n%8 or end>=hi: continue
        if all(image[p:p+8] in constants for p in range(start,end,8)):
            possible.append((at,start,end))
    if not possible:
        return audit.decode(tool,app,image,lo,hi)[0],{}
    (at,start,end),=possible
    head,_=audit.decode(tool,app,image,lo,start)
    tail,_=audit.decode(tool,app,image,end,hi)
    assert head[at].op=='jmp' and int(head[at].args[0],16)==end
    rows={**head,**tail}
    _,_,seen,_=audit.graph(rows)
    assert at in seen and end in seen
    refs={}
    for pc in seen:
        ins=rows[pc]
        if (ins.op in ('addsd','subsd','mulsd','divsd','ucomisd') and
            any('qword ptr [rip' in a for a in ins.args)):
            word=pc+len(ins.encoded)+int.from_bytes(ins.encoded[-4:],'little',signed=True)
            assert start<=word<end and (word-start)%8==0
            refs[word]=dict(bits=image[word:word+8].hex(),op=ins.op,reader=pc)
    assert set(refs)==set(range(start,end,8))
    return rows,refs

def decoded(folder,target,symbol,image,app,c):
    lo,hi=[symbol['body'][key] for key in ['start','end']]
    assert any(a<=lo<hi<=b<=len(image) for a,b in audit.executable_ranges(image,target))
    rows,pool=parse_math(app,image,lo,hi,c['expr'])
    edges,pred,seen,end=audit.graph(rows)
    loops=list(audit.natural_loops(edges,pred,seen).values())
    inside=set().union(*loops)
    ops=collections.Counter(rows[p].op for p in inside)
    pre=collections.Counter(rows[p].op for p in seen-inside)
    def indexed_store(p,op,width):
        row=rows[p]
        return (row.op==op and len(row.args)==2 and row.args[1].startswith('xmm') and
                row.args[0].startswith(width+' ptr [') and
                row.args[0].endswith('*'+str(c['w']//8)+']'))
    # Require a reachable group store and a different checked scalar loop.
    # RC3 writes the exact 64-bit word with MOVQ for a double-precision lane.
    bulk=[region for region in loops if not any(rows[p].op=='jb' for p in region)
          and any(indexed_store(p,'movdqu','xmmword') for p in region)]
    sop,width=('movss','dword') if c['w']==32 else ('movq','qword')
    tails=[region for region in loops if any(rows[p].op=='jb' for p in region)
           and any(indexed_store(p,sop,width) for p in region)]
    packed=bool(bulk)
    scalar=bool(tails)
    if packed and 'x[' in c['expr']:
        op='mulps' if c['w']==32 else 'mulpd'
        assert any(any(rows[p].op==op for p in r) for r in bulk),c['label']
    if packed:
        assert not any(r & t for r in bulk for t in tails)
        assert any(rows[p].op==('pshufd' if c['w']==32 else 'unpcklpd') for p in seen-inside)

    with (folder/'math.log').open('a') as f:
        f.write(f"\n{c['label']}  {c['name']}  offset={lo}  size={hi-lo}\n")
        for p in sorted(seen):
            row=rows[p]
            if row.op.startswith(('movdqu','movss','movsd','movq','cvt','pshufd','unpcklpd','sqrt')) or row.op.endswith(('ss','sd','ps','pd')):
                f.write(f"  {p-lo:04x}  {'loop ' if p in inside else 'outer'}  {row.encoded.hex()}  {row.op} {','.join(row.args)}\n")
    literals={}
    for value in re.findall(r'\b[0-9]+\.[0-9]+\b',c['expr']):
        bits=double.encode(Fraction(value))
        literals[value]=image[lo:hi].count(bits.to_bytes(8,'little'))
    return dict(literalPool=pool,literals=literals,start=lo,length=hi-lo,bodySha256=digest(image[lo:hi]),flags=symbol['ir']['flags'],
                scheduled=symbol['ir']['scheduledLoops'],packed=packed,scalar=scalar,
                loopArithmetic={k:ops[k] for k in sorted(ops) if k.startswith(('cvt','sqrt','pshuf','unpck','movdqu')) or k.endswith(('ss','sd','ps','pd'))},
                outsideArithmetic={k:pre[k] for k in sorted(pre) if k.startswith(('cvt','sqrt','pshuf','unpck','movdqu')) or k.endswith(('ss','sd','ps','pd'))},
                invariantSites={op:dict(inside=ops[op],outside=pre[op]) for op in c['once']},
                requiredBody=ops[c['body_op']] if c['body_op'] else None)

def inspect_cases(folder,cc,target,text,cases):
    (folder/'module.gy').write_text(text)
    args=['--target',target]
    cli(folder,cc,['dev','check','module.gy','--json',*args])
    cli(folder,cc,['dev','check','--export','module.gy','--json',*args])
    for cmd,path in [('build','app'),('object','module.obj'),('header','module.h'),('proof','module.json')]:
        cli(folder,cc,['dev',cmd,'module.gy','-o',path,*args])
    symbols=cli(folder,cc,['inspect','module.gy','--symbols','--json',*args])
    assert symbols['ok'] and symbols['target']==target
    functions={f['name']:f['machine'] for f in symbols['functions']}
    app=folder/'app'
    image=app.read_bytes()
    return {c['label']:decoded(folder,target,functions[c['name']],image,app,c) for c in cases},functions['combine']['leaf']

def check_leaf(folder,cc,target,leaf,verifier,text):
    paths=['module.json','module.h','module.obj']
    hashes={p:digest((folder/p).read_bytes()) for p in paths}
    proof=json.loads((folder/'module.json').read_text())
    exp,=proof['exports']
    assert exp['symbol']=='combine' and exp['spec']['cases']==20 and exp['arithmetic']=='exhaustive'
    octets=bytes.fromhex(exp['hex'])
    off=exp['offset']
    assert octets and (folder/'module.obj').read_bytes()[off:off+len(octets)]==octets
    assert exp['linkSymbol'] in (folder/'module.h').read_text()
    assert (folder/'app').read_bytes()[leaf['start']:leaf['end']]==octets
    verdict=cli(folder,verifier,['module.json','--object','module.obj'])
    assert verdict['ok'] and verdict['scope']=='scalar-arithmetic' and verdict['objectCompared'] is True
    assert verdict['proofSha256']==hashes['module.json'] and verdict['objectSha256']==hashes['module.obj']
    assert verdict['exports']==[dict(symbol='combine',cases=20,arithmetic='exhaustive')]
    bad=text.replace('return a*3+b;', 'return a*3+b+1;')
    large=text.replace(FORMULA,'@spec { range0: 0 1000000000 range1: 0 0 work: 8 proof: exhaustive result: add(mul(x0,3),x1) }')
    controls={}
    for name,body,reason in [('wrong',bad,'spec_mismatch'),('budget',large,'spec_budget')]:
        assert body!=text
        (folder/(name+'.gy')).write_text(body)
        for cmd,ext in [('check',''),('object','.obj'),('header','.h'),('proof','.json'),('build','.app')]:
            path=name+ext
            opts=['--export',name+'.gy','--json'] if cmd=='check' else [name+'.gy','-o',path]
            j=cli(folder,cc,['dev',cmd,*opts,'--target',target],1)
            assert j['ok'] is False and j['code']=='S324' and j['contractFailure']['reason']==reason,j
            err=j['contractFailure']
            if name=='wrong':
                assert (err['inputs'],err['expected'],err['actual'])==([-2,0],-6,-5)
            else: assert err['actual']==1000000001 and err['actual']>err['limit']
            assert not (folder/path).exists(),path
            controls[name+'_'+cmd]=j
    return dict(hashes=hashes,verifier=verdict,negative=controls,leafBytes=len(octets),leafSha256=digest(octets))

def main():
    global single,double,audit
    ap=argparse.ArgumentParser(description=__doc__)
    for n in ('native','base','candidate','verifier','out'):
        ap.add_argument('--'+n,type=lambda s: Path(s).resolve(),required=True)
    ap.add_argument('--seed',type=int,required=True)
    ap.add_argument('--extended',action='store_true')
    args=ap.parse_args()
    assert sys.platform=='linux' and shutil.which('objdump')
    tests=args.native/'tests'
    sys.path.insert(0,str(tests))
    import f32_scalar as single
    import fp_loop_audit as audit
    double=single.double
    dest=args.out
    dest.mkdir(parents=True)
    rng=Random(args.seed)
    cases=specimens(rng,args.extended)
    text=module(cases)
    (dest/'module.gy').write_text(text)
    modes={'base':args.base,'candidate':args.candidate}
    stats=dict(seed=args.seed,extended=args.extended,sourceSha256=digest(text.encode()),cases=len(cases),
               tools={k:digest(v.read_bytes()) for k,v in dict(modes,verifier=args.verifier).items()},
               imports={p.name:digest(p.read_bytes()) for p in (tests/'f32_scalar.py',tests/'f64_rounding_oracle.py',tests/'fp_loop_audit.py',tests/'variants.py')},
               targets={},images={},failures=[])
    failures=stats['failures']
    record(dest/'plan.json',[{k:v for k,v in c.items() if k!='expected'} for c in cases])
    for target in ('linux-x64','windows-x64'):
        structure={}
        leaf_checks={}
        for key,cc in modes.items():
            folder=dest/target/key
            folder.mkdir(parents=True)
            structure[key],leaf=inspect_cases(folder,cc,target,text,cases)
            stats['images'].setdefault(target,{})[key]=digest((folder/'app').read_bytes())
            record(folder/'analysis.json',structure[key])
            leaf_checks[key]=check_leaf(folder,cc,target,leaf,args.verifier,text)
            record(folder/'leaf.json',leaf_checks[key])
        if leaf_checks['base']!=leaf_checks['candidate']: failures.append([target,'export_or_diagnostic_drift'])
        t=dict(newPacked=[],previousPacked=[],candidatePacked=[],smaller=[],larger=[],equal=[],
               requiredInvariants=0,oldRepeated=[],stillRepeated=[],unmoved=[],negativeBody=[],export=leaf_checks['candidate']['hashes'])
        stats['targets'][target]=t
        for c in cases:
            k=c['label']
            old,new=(structure[side][k] for side in modes)
            if old['packed']: t['previousPacked'].append(k)
            if new['packed']: t['candidatePacked'].append(k)
            if new['packed'] and not old['packed']: t['newPacked'].append(k)
            if old['packed'] and not new['packed']: failures.append([target,k,'packing_regression'])
            delta=new['length']-old['length']
            t['larger' if delta>0 else 'smaller' if delta<0 else 'equal'].append([k,delta])
            for side,d in zip(modes,[old,new]):
                if d['packed']!=bool(d['flags']&4): failures.append([target,k,side,'flag_drift'])
            if any(count!=1 for count in new['literals'].values()):
                failures.append([target,k,'literal duplication',new['literals']])
            if c['pack']:
                t['requiredInvariants']+=1
                if not (new['packed'] and new['scalar'] and new['scheduled']):
                    t['unmoved'].append(k)
                    failures.append([target,k,'missing_group_or_tail'])
                if any(v['inside'] for v in old['invariantSites'].values()): t['oldRepeated'].append(k)
                for op,where in new['invariantSites'].items():
                    if where['inside'] or not where['outside']:
                        t['stillRepeated'].append([k,op,where])
                        failures.append([target,k,'arithmetic_not_lifted',op])
            else:
                if new['packed']: failures.append([target,k,'unexpected_group'])
                if c['body_op']:
                    if not new['requiredBody']: failures.append([target,k,'lost_body_op',c['body_op']])
                    else: t['negativeBody'].append(k)
        print(target,'new groups',t['newPacked'],'negative controls',t['negativeBody'],'missing',t['unmoved'],flush=True)
        record(dest/'summary.json',stats)

    outcomes=collections.Counter()
    by_kernel=collections.defaultdict(collections.Counter)
    for k,c in enumerate(cases):
        for n,a,b in domain(c,rng):
            exp=expected(text,c,n,a,b)
            argv=list(map(str,[k,n,a,b]))
            got={key:run(dest,[dest/'linux-x64'/key/'app',*argv]) for key in modes}
            matches={}
            for key,(rc,out,err) in got.items():
                matches[key]=rc==exp[0] and out==exp[1] and (err.startswith(exp[2]) if exp[2] else not err)
            equal=got['base']==got['candidate']
            ok=all(matches.values()) and equal
            tag=exp[2][:4] if exp[0] else 'complete'
            trace(dest/'outputs.jsonl',dict(label=c['label'],argv=argv,expected=exp,actual=got,matches=matches,equal=equal))
            if not ok:
                failures.append(['linux-x64',c['label'],argv,matches,equal])
            outcomes[tag if ok else 'error']+=1
            by_kernel[c['label']][tag if ok else 'error']+=1
    stats.update(runtime=dict(outcomes),invocations=2*sum(outcomes.values()),runtimeCases=sum(outcomes.values()),
                 byKernel=by_kernel,ok=not failures)
    print('cases',outcomes,'failures',len(failures),failures[:12])
    record(dest/'summary.json',stats)
    sys.exit(int(bool(failures)))
if __name__=='__main__': main()
