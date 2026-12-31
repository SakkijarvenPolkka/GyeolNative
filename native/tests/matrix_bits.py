"""Exercise the unchanged six product functions on non-finite, signed-zero and wrapping inputs."""
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
import struct
import argparse
from shutil import which
import sys
from tempfile import TemporaryDirectory
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'bench'))
sys.path.insert(0,str(Path(__file__).resolve().parent))
from matmul import source
from vec_numeric_loops import Suite, bits, word, host, MIN, MAX, root, invoke, suffix
from fp_loop_audit import decode

VALUES=[0,MIN,1,-1,MIN+1,MAX,0x3ff0000000000000,-4616189618054758400,
        0x7ff0000000000000,-4503599627370496,0x7ff80000000a1234,0x7ff0000000005678,
        0x3fefffffffffffff,0x3ff0000000000001,0x0010000000000000,4611686018427387904]

SHAPES=[(0,3,5),(2,0,7),(2,3,0),(1,1,1),(3,7,5),(2,32,3),(2,33,5),
        (1,31,256),(1,32,256),(1,33,256),(2,128,256),(1,256,255),(1,256,256),
        (1,256,257),(1,512,512),(1,129,512),(1,64,768)]
# Raw words include both signs of zero, signaling/quiet NaNs, infinities, min subnormals,
# the largest finite number and wrap-sensitive signed integers.
MIX=[*VALUES,0x7fefffffffffffff,word(0xfff800000bcd1234),word(0xfff0000001111111),
     bits(1e16),bits(-1e16),bits(2.),bits(-3.),bits(0.5),bits(-0.25),bits(1.75),
     MIN+15,MAX-10,0xABCDEF012345678,word(0xfeddcba987654321),word(0x7ffffffffffffffe),23]
assert len(MIX)==32
FINITE=[bits(x) for x in [1e16,1.,-1e16,1.,1.0000000000000002,-2.,0.,-0.,
            1e-310,-1e-310,3.,0.5,2.2250738585072014e-308,2.,-1.,0.9999999999999999]]
ZERO=[MIN,0,bits(1.),bits(-1.)]
PATTERN=MIX+FINITE+ZERO

def make(dtype,order):
    prefix=source(dtype,order).split('fn main(')[0]
    as_value='f64_from_bits(x)' if dtype=='f64' else 'x'
    output='f64_bits(c[i])' if dtype=='f64' else 'c[i]'
    fill='for i in 0..d*n { vec_push(b,pick(mode,i,1)); }'
    if order=='rows':
        fill='for j in 0..n { for k in 0..d { vec_push(b,pick(mode,k*n+j,1)); } }'
    return prefix+f"""const DATA=[{','.join(map(str,PATTERN))}];
fn pick(mode:i64,i:i64,side:i64)->{dtype} {{
    var x=DATA[(i*11+side*7)&31];
    if mode==1 {{ x=DATA[32+((i*5+side*3)&15)]; }}
    if mode==2 {{
        x=DATA[48];
        if side==1 {{ x=DATA[50+(i&1)]; }}
    }}
    if mode==3 {{
        x=DATA[32+(i&3)];
        if side==1 {{ x=DATA[50]; }}
        if side==2 {{ x=0; }}
    }}
    return {as_value};
}}
fn main(m:i64,d:i64,n:i64,mode:i64)->unit {{
    vec a:{dtype}; vec b:{dtype}; vec c:{dtype};
    for i in 0..m*d {{ vec_push(a,pick(mode,i,0)); }}
    {fill}
    for i in 0..m*n {{ vec_push(c,pick(mode,i,2)); }}
    product(a,b,c,m,d,n);
    for i in 0..m*n {{ print({output}); }}
}}"""
def oracle(dtype,order,m,d,n,mode):
    real=dtype=='f64'
    def pick(i,side):
        if mode==0:x=MIX[(11*i+side*7)&31]
        elif mode==1:x=FINITE[(5*i+side*3)&15]
        elif mode==2:x=ZERO[2+(i&1)] if side==1 else MIN
        else:x=[FINITE[i&3],ZERO[2],0][side]
        return struct.unpack('<d',struct.pack('<q',x))[0] if real else x
    a=[pick(i,0) for i in range(m*d)]
    b=[pick(i,1) for i in range(d*n)]
    for i in range(m):
        for j in range(n):
            v=pick(i*n+j,2) if order=='ikj' else (0.0 if real else 0)
            for k in range(d):
                left=a[i*d+k]
                right=b[k*n+j]
                v=v+(right*left if order=='rows' else left*right)
            yield bits(v) if real else word(v)
def kind(v):
    f=struct.unpack('<d',struct.pack('<q',v))[0]
    if math.isnan(f):return 'nan'
    if math.isinf(f):return 'infinity'
    if v==MIN:return 'negativeZero'
    if v==0:return 'positiveZero'
    if abs(f)<sys.float_info.min:return 'subnormal'
    return 'normal'
def body(issuer,src,binary,work,target):
    info=json.loads(invoke([issuer,'inspect',src,'--symbols','--target',target],work).stdout)
    loc=next(g for g in info['functions'] if g['name']=='product')['machine']['body']
    raw=binary.read_bytes()[loc['start']:loc['end']]
    return raw
def decode_product(path, raw, offset, records):
    """Extract innermost loops and normalize only known relative address fields."""
    path.write_bytes(raw)
    rows = list(records(path, raw))
    cursor = 0
    starts = {row.pc for row in rows}
    normalized = bytearray(raw)
    fields, targets, back = [], [], []
    for row in rows:
        pc, data, op = row.pc, row.encoded, row.op
        end = pc + len(data)
        assert data and pc == cursor and raw[pc:end] == data, (pc, cursor, op)
        cursor = end
        if (op == 'lea' and data.startswith(b'\x48\x8d\x05')) or (op == 'call' and data[0] == 0xe8):
            assert len(data) == (7 if op == 'lea' else 5)
            fields.append(end-4)
            targets.append(offset + end + int.from_bytes(data[-4:], 'little', signed=True))
            normalized[end-4:end] = bytes(4)
        if not op.startswith('j'):
            continue
        if data[0] == 0xe9 or (data[0] == 15 and 0x80 <= data[1] < 0x90):
            width = 4
        elif data[0] == 0xeb or 0x70 <= data[0] < 0x80:
            width = 1
        else:
            raise AssertionError(('unknown jump', pc, op))
        start = end + int.from_bytes(data[-width:], 'little', signed=True)
        if start < pc:
            assert start in starts, (start, pc)
            back.append((start, end))
    assert cursor == len(raw) and rows
    loops = []
    for a,b in back:
        if any(a <= x < y <= b and (a,b) != (x,y) for x,y in back):
            continue
        block = [r for r in rows if a <= r.pc < b]
        ops = Counter(r.op for r in block)
        loops.append(dict(start=a, end=b, bytes=b-a, ops=dict(ops),
                          rsp=sum('rsp' in arg for r in block for arg in r.args),
                          normalized=sha256(normalized[a:b]).hexdigest()))
    return bytes(normalized), fields, targets, loops


def validate_loops(loops, dtype, order):
    # Only the independent-column reduction adds a prefix. Every ordering
    # must retain both its ordinary fast loop and its checked fallback.
    assert len(loops) == (3 if order == 'ijk' else 2), (dtype, order, loops)
    fast, checked = loops[-2:]
    assert fast['end'] <= checked['start']
    assert not fast['ops'].get('call') and checked['ops']['call'] >= 2
    if dtype == 'f64':
        suffix = 'pd' if order == 'ikj' else 'sd'
        assert fast['ops']['mul'+suffix] == fast['ops']['add'+suffix] == 1
        assert checked['ops']['mulsd'] == checked['ops']['addsd'] == 1
    else:
        assert fast['ops']['imul'] == 1 and checked['ops']['imul'] >= 1
    if order == 'ijk':
        group = loops[0]
        assert group['end'] <= fast['start'] and not group['rsp'] and not group['ops'].get('call')
        if dtype == 'f64':
            assert group['ops']['addpd'] == group['ops']['mulpd'] == 4
        else:
            assert group['ops']['imul'] == 8


def disassemble(path, raw):
    tool = which('objdump')
    if not tool:
        raise RuntimeError('GNU objdump required for independent loop disassembly')
    rows, _ = decode(tool, path, raw, 0, len(raw))
    return rows.values()


def run(folder,peer,previous=None,records=disassemble):
    if not __debug__:
        raise RuntimeError('Run with assertions enabled')
    suite=Suite(folder,peer)
    report=dict(profiles=list(suite.compilers),target=host,windowsExecution=host=='windows-x64',groups=[])
    classes=Counter()
    for dtype in ('i64','f64'):
        for order in ('ijk','ikj','rows'):
            text=make(dtype,order)
            tag=dtype+'-'+order
            bench=folder/(tag+'-ordinary.gy')
            probe=folder/(tag+'-probe.gy')
            bench.write_bytes(source(dtype,order).encode())
            probe.write_bytes(text.encode())
            assert text.split('const DATA')[0]==bench.read_text().split('fn main(')[0]
            details=dict(tag=tag,source=sha256(text.encode()).hexdigest(),artifacts=[],cases=[])
            issuer=suite.compilers['candidate']
            programs={}
            for label,compiler in suite.compilers.items():
                if label=='candidate':continue
                programs[label]=folder/(tag+'-'+label+suffix)
                invoke([compiler,'build',probe,'-o',programs[label]],folder)
            for target in ('linux-x64','windows-x64'):
                code=[]
                images=[]
                for src in (bench,probe):
                    exe=folder/(src.stem+'-'+target+suffix)
                    assert json.loads(invoke([issuer,'check',src,'--json','--target',target],folder).stdout)['ok']
                    invoke([issuer,'build',src,'-o',exe,'--target',target],folder)
                    assert (exe.read_bytes()[:2]==b'MZ')==(target=='windows-x64')
                    if src==probe and target==host:programs['candidate']=exe
                    images.append(exe.read_bytes())
                    code.append(body(issuer,src,exe,folder,target))
                direct,test=code
                # The changed caller can move the function, adjusting RIP-relative fields.
                # Require equal decoded hot loops independently of those relocations.
                def analyze(blob, image):
                    assert image.count(blob) == 1
                    return decode_product(folder/'product.bin', blob, image.index(blob), records)
                prior, fields, refs, loops = analyze(direct, images[0])
                later, other, links, replay = analyze(test, images[1])
                validate_loops(loops, dtype, order)
                assert prior == later and fields == other and refs == links and loops == replay, (tag,target)
                for block in loops[:-1]:
                    lo,hi=block['start'],block['end']
                    assert direct[lo:hi] == test[lo:hi]
                if previous is not None:
                    old=folder/(tag+'-old-'+target+suffix)
                    invoke([previous,'build',bench,'--target',target,'-o',old],folder)
                    previous_body=body(previous,bench,old,folder,target)
                    _,_,_,legacy=analyze(previous_body,old.read_bytes())
                    assert len(legacy)==2
                    assert [p['normalized'] for p in legacy]==[p['normalized'] for p in loops[-2:]]
                    if order!='ijk':
                        assert old.read_bytes()==images[0]
                fast = loops[-2]
                details['artifacts'].append(dict(target=target,ordinaryBody=sha256(direct).hexdigest(),
                    probeBody=sha256(test).hexdigest(),loops=loops,relativeFields=fields,
                    identicalFastLoop=sha256(direct[fast['start']:fast['end']]).hexdigest(),
                    normalizedSHA256=sha256(prior).hexdigest(),bytes=len(direct),checkedBytes=loops[-1]['bytes']))
            assert len(programs)==4
            for shape in SHAPES:
                for mode in range(4):
                    params=(*shape,mode)
                    outputs={invoke([exe,*map(str,params)],folder).stdout for exe in programs.values()}
                    assert len(outputs)==1,(tag,params,'profile disagreement')
                    raw=outputs.pop()
                    actual=list(map(int,raw.splitlines()))
                    assert len(actual)==shape[0]*shape[2]
                    counts=Counter()
                    for i,(a,b) in enumerate(zip(actual,oracle(dtype,order,*params),strict=True)):
                        k=kind(a) if dtype=='f64' else 'integer'
                        # Preserve exact NaN bits across the four compilers. For an independent
                        # Python reference only require NaN classification when it is a NaN.
                        assert a==b or (k=='nan' and kind(b)=='nan'),(tag,params,i,a,b)
                        counts[k]+=1
                    classes.update(counts)
                    details['cases'].append(dict(input=params,words=len(actual),sha256=sha256(raw).hexdigest(),
                                                 classes=dict(counts)))
            report['groups'].append(details)
    report['artifacts']=sum(len(g['artifacts']) for g in report['groups'])
    report['counts']=dict(classes)
    report['cases']=sum(len(g['cases']) for g in report['groups'])
    report['outputWords']=sum(classes.values())
    assert classes['nan'] and classes['negativeZero'] and classes['positiveZero'] and classes['integer']
    assert report['cases']==408 and report['outputWords']==93264
    assert report['artifacts']==12
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('peer',type=Path,help='P43 reference compiler')
    parser.add_argument('--previous',type=Path,help='two-loop matrix compiler for byte comparisons')
    args=parser.parse_args()
    with TemporaryDirectory(dir=root/'build') as tmp:
        result=run(Path(tmp),args.peer.resolve(),args.previous.resolve() if args.previous else None)
    print(json.dumps(result,indent=2))
