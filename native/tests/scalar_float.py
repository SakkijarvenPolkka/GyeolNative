"""Validate scalar IEEE arithmetic across the integer model, native SSE and replay."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_auto import Suite, TARGETS
from variants import cc, host, invoke, root, suffix

DEMO = (root/'examples/scalar_float.gy').read_text('ascii')
OPS = [('add','+'), ('sub','-'), ('mul','*'), ('div','/')]


def arithmetic_trials(suite):
    # Compile the actual integer model and the verifier's independent
    # native arithmetic in the same test driver. This compares every bit.
    model = '\n'.join((root/'src'/name).read_text('ascii')
                      for name in ('scalar_round.gy', 'scalar_fp.gy'))
    checker = (root/'verify_scalar.gy').read_text('ascii')
    spec = (root/'src/spec.gy').read_text('ascii')
    ops = re.findall(r'const SP_F(?:ADD|SUB|MUL|DIV)(?:64|32) = [0-9]+;',spec)
    assert len(ops) == 8
    numeric = suite.work/'replay.gy'
    numeric.write_text('module replay;\n'+checker, 'ascii')
    unit = 'import replay;\n'+'\n'.join(ops)+'\n'+model
    unit += """
fn examine(a:i64,b:i64)->i64 {
    for op in SP_FADD64..(SP_FDIV32+1) {
        let actual=replay.fp_replay(op,a,b);
        let expected=sf_eval(op,a,b);
        if actual!=expected {
            print(a);print(b);print(op);print(expected);print(actual);
            return 1;
        }
    }
    return 0;
}
fn main()->i64 {
    let v=[0,1,-1,2,(-9223372036854775808),4503599627370495,4503599627370496,4607182418800017408,
      4607182418800017409,4607182418800017407,9218868437227405311,9218868437227405312,
      9218868437227405313,9221120237041090561,9223372036854775807,-4503599627370496,-4503599627370495,
      2147483648,8388607,8388608,1065353215,1065353216,1065353217,2139095039,2139095040,
      2139095041,2143289345,4290772992,4290772993,4294967295];
    var n=0;
    for i in 0..array_len(v) {for j in 0..array_len(v) {
        if examine(v[i],v[j])!=0 {return -1;}
        n=n+8;
    }}
    var a=12345;
    for i in 0..100000 {
        a=a*6364136223846793005+1442695040888963407;
        let b=a*6364136223846793005+1442695040888963407;
        if examine(a,b)!=0 {return -2;}
        if examine(a,a^(b&4503599627370495))!=0 {return -3;}
        n=n+16;
    }
    return n;
}
"""
    source, driver = suite.work/'trials.gy', suite.work/('trials'+suffix)
    source.write_text(unit, 'ascii')
    suite.cmd([cc,'dev','build-many',source,numeric,'-o',driver])
    output = invoke([driver],suite.work).stdout.strip()
    assert output == b'1607200', output
    suite.counts['modelCompared'] += 1
    return int(output)


def full(suite,target):
    files = suite.compile(DEMO,target)
    verdict = suite.replay(files,manifest=True,version=5)
    assert [(r['arithmetic'],r['cases']) for r in verdict['exports']] == [('bitvector',0)]*2
    doc = json.loads(files['proof'].read_bytes())
    for row in doc['exports']:
        raw = bytes.fromhex(row['hex'])
        offset = row['offset']
        assert files['object'].read_bytes()[offset:offset+len(raw)] == raw
        assert raw in files['build'].read_bytes() and row['proof']['simdInstructions']==8
        suite.counts['leafCompared'] += 1
    if target==host:
        assert int(invoke([files['build']],suite.work).stdout) == 11
    # A mixed module selects the highest required companion version,
    # independently of whether v4 occurs before or after v5.
    six = (root/'examples/scalar_six.gy').read_text('ascii').split('fn main')[0]
    for src in [six+DEMO, DEMO+six]:
        bundle = suite.compile(src,target,('proof','object'))
        suite.replay(bundle,manifest=True,version=5)


def sweep(suite,target):
    for width,one in [(32,1065353216),(64,4607182418800017408)]:
        label=f'f{width}'
        for op,sign in OPS:
            expr=f'{label}_bits({label}_from_bits(a){sign}{label}_from_bits(b))'
            src=(f'@spec {{range0:{one-2} {one+2} range1:{one-2} {one+2} '
                 f'proof:exhaustive result:{label}{op}(x0,x1)}}\n'
                 f'fn calc(a:i64,b:i64)->i64 {{return {expr};}}\n'
                 f'fn main()->i64 {{return calc({one},{one});}}')
            files=suite.compile(src,target)
            row,=suite.replay(files,manifest=True,version=5)['exports']
            assert row['arithmetic']=='exhaustive' and row['cases']==25
            if target==host:
                expected={'+':one+(1<<(23 if width==32 else 52)),'-':0,'*':one,'/':one}
                assert int(invoke([files['build']],suite.work).stdout)==expected[sign]
            # The checker must reject a changed operation even if it
            # receives a standalone proof without a companion object.
            raw=json.loads(files['proof'].read_bytes())
            changed=deepcopy(raw)
            item=changed['exports'][0]
            hexcode=item['hex']
            prefix='f20f' if width==64 else 'f30f'
            old=prefix+{'+':'58','-':'5c','*':'59','/':'5e'}[sign]+'c1'
            new=prefix+('5c' if sign=='+' else '58')+'c1'
            assert hexcode.count(old)==1
            item['hex']=hexcode.replace(old,new)
            path=suite.work/'wrong.json'
            path.write_text(json.dumps(changed),'ascii')
            bad=suite.cmd([suite.checker,path.name],1)
            assert bad['reason']=='spec_mismatch' and bad['expected']!=bad['actual'],bad
            suite.counts['wrongBytesRejected']+=1
            wrong=expr.replace(')'+sign+label,')'+('-' if sign=='+' else '+')+label)
            fail=suite.compile(src.replace(expr,wrong),target,reason='spec_mismatch')['failure']
            assert fail['actual']!=fail['expected']
    costly=DEMO.replace('result: f64add','work:1 proof:exhaustive result: f64add')
    suite.compile(costly,target,reason='spec_budget')
    src=suite.work/'badpoly.gy'
    src.write_text(DEMO.replace('result: f64add','proof:poly result: f64add'),'ascii')
    out=suite.work/'absent'
    error=suite.cmd([cc,'dev','proof',src,'-o',out,'--target',target],1)
    assert error['code']=='S357' and not out.exists(),error
    suite.counts['invalidMode']+=1


if __name__=='__main__':
    if not __debug__: raise SystemExit('enable assertions')
    with TemporaryDirectory(dir=root/'build',prefix='float-') as work:
        suite=Suite(Path(work))
        pairs=arithmetic_trials(suite)
        for target in TARGETS:
            full(suite,target)
            sweep(suite,target)
        print(json.dumps(dict(passed=sum(suite.counts.values()),ieeeComparisons=pairs,**suite.counts)))
