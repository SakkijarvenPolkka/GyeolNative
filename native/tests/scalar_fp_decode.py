"""Decode SSE2 operations independently of the selector and raw-bit wrappers."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_auto import Suite, TARGETS
from variants import cc, copy_compiler, host, invoke, suffix

ONE = 0x3ff0000000000000
TWO = 0x4000000000000000
THREE = 0x4008000000000000
NAN_A = 0x7ff0000000000011
NAN_B = 0x7ff8000000000022
SOURCE = f"""@spec {{ range0:{ONE} {ONE+1} range1:{TWO} {TWO+1} result:f64add(x0,x1) }}
@machine_contract {{ target:x86_64 max_bytes:128 max_instructions:8 }}
fn plus(a:i64,b:i64)->i64 {{
    let x:f64 = f64_from_bits(a);
    return f64_bits(x + f64_from_bits(b));
}}
fn main()->i64 {{ return plus({ONE},{TWO}); }}
"""
CASES = f"""@spec {{range0:{NAN_A} {NAN_A} range1:{NAN_B} {NAN_B}
        result:bxor(f64add(x0,x1),f64add(x1,x0))}}
fn order(a:i64,b:i64)->i64 {{
    let x=f64_from_bits(a);
    let y=f64_from_bits(b);
    return f64_bits(x+y) ^ f64_bits(y+x);
}}
@spec {{range0:-5 5 result:band(x0,4294967295)}}
fn narrow(a:i64)->i64 {{ return f32_bits(f32_from_bits(a)); }}
@spec {{range0:-1 1 result:f64mul({ONE},{TWO})}}
fn fixed(a:i64)->i64 {{ return f64_bits(1.0*2.0); }}
@spec {{range0:-5 5 result:bxor(band(x0,4294967295),2147483648)}}
fn sign(a:i64)->i64 {{ return f32_bits(-f32_from_bits(a)); }}
@spec {{range0:-1 1 range1:1 2 range2:3 4 range3:5 5
        range4:1065353216 1065353217 range5:1073741824 1073741825 result:f32mul(x4,x5)}}
fn wide(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64)->i64 {{
    return f32_bits(f32_from_bits(e)*f32_from_bits(f));
}}
fn main()->i64 {{
    print(order({NAN_A},{NAN_B}));
    print(narrow(-2));
    print(fixed(0));
    print(sign(-5));
    return wide(0,1,3,5,1065353216,1073741824);
}}
"""


def check_bytes(suite, target):
    files = suite.compile(CASES, target)
    suite.replay(files)
    rows = {r['symbol']: r for r in json.loads(files['proof'].read_bytes())['exports']}
    # Reversing operands changes which payload a NaN operation propagates.
    assert rows['order']['proof']['simdInstructions'] == 8
    assert rows['fixed']['proof']['simdInstructions'] == 4
    assert '66410f6e' in rows['wide']['hex'] and '66410f7e' in rows['wide']['hex']
    if target == host:
        values = invoke([files['build']], suite.work).stdout.split()
        assert list(map(int, values)) == [0x33,0xfffffffe,TWO,0x7ffffffb,0x40000000]
        suite.counts['executed'] += len(values)
    files = suite.compile('\n'.join(line for line in SOURCE.splitlines()
                                     if not line.startswith('@machine_contract')),target)
    doc = json.loads(files['proof'].read_bytes())
    suite.replay(files)
    row, = doc['exports']
    assert row['proof']['simdInstructions'] == 4
    for count, instruction in enumerate(['movq','movq','addsd','movq']):
        changed = SOURCE.replace('instructions:8', f'instructions:{count}')
        err = suite.compile(changed,target,('proof',),'max_instructions')['failure']
        assert err['instruction'] == instruction and err['actual'] == row['proof']['instructions'], err
    if target != host:
        return
    # Read these unbound claims directly. A hash mismatch from comparing the
    # original object would hide failures in the independent byte decoder.
    path = suite.work/'claim.json'
    for before, after, reason in [
        ('66480f6ec7','664c0f6ec7','invalid_leaf'),  # XMM8
        ('66480f6ece','66480f6ec6','invalid_leaf'),  # missing XMM1
        ('66480f6ece','66480f6e0e','invalid_leaf'),  # memory operand
        ('66480f6ece','66480f6ec8','invalid_leaf'),  # uninitialized RAX
        ('f20f58c1','f30f58c1','invalid_leaf'),      # wrong width
        ('f20f58c1','f20f58c0','invalid_leaf'),      # ignored right operand
        ('66480f7ec7','66480f7ec6','invalid_leaf'),  # wrong writeback
        ('f20f58c1','f20f5cc1','spec_mismatch'),     # valid SUBSD
    ]:
        changed = deepcopy(doc)
        leaf, = changed['exports']
        assert leaf['hex'].count(before) == 1
        leaf['hex'] = leaf['hex'].replace(before, after)
        path.write_text(json.dumps(changed), encoding='ascii')
        err = suite.cmd([suite.checker,path.name],1)
        assert err['reason'] == reason, err
        suite.counts['replayRefused'] += 1


def change_encoder(suite):
    tree = suite.work/'compiler'
    copy_compiler(tree)
    path = tree/'src/scalar_contract.gy'
    prefix, start, source = path.read_text('ascii').partition('fn sc_real_emit(')
    assert start
    unit = suite.work/'leaf.gy'
    unit.write_text(SOURCE,'ascii')
    for index,(before,after,why) in enumerate([
        ('_ = sc_real_move(110,1,src,ty);', '_ = sc_real_move(110,0,src,ty);', 'unexpected_instruction'),
        ('return sc_real_move(126,0,dst,ty);', 'return sc_real_move(126,0,src,ty);', 'unexpected_instruction'),
        ('real_arithmetic(IR_ADD+op-first,ty,0,1,false)', 'real_arithmetic(IR_SUB,ty,0,1,false)', 'spec_mismatch'),
    ]):
        assert source.count(before) == 1
        path.write_text(prefix+start+source.replace(before,after), 'ascii')
        compiler = tree/(str(index)+suffix)
        invoke([cc,'rebuild','-o',compiler],tree,timeout=120)
        for mode in ('check','build','object','header','proof'):
            dest = suite.work/('absent'+suffix)
            flags = ['--json'] if mode == 'check' else ['-o',dest]
            error = suite.cmd([compiler,'dev',mode,unit,*flags],1)
            assert error['code']=='S324' and not dest.exists(), error
            failure = error['contractFailure']
            assert failure['reason']==why, failure
            if why=='spec_mismatch':
                assert failure['inputs']==[ONE,TWO] and failure['instruction']=='subsd'
                assert (failure['actual'],failure['expected']) == (ONE-(1 << 63), THREE)
            suite.counts['mutantRefused'] += 1


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('enable assertions')
    with TemporaryDirectory() as folder:
        suite = Suite(Path(folder))
        for target in TARGETS:
            check_bytes(suite,target)
        change_encoder(suite)
        print(json.dumps(dict(passed=sum(suite.counts.values()), **suite.counts)))
