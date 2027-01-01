"""Exhaust a single diagram, then replay the complete domain via fresh regions."""
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import cc, root, invoke, suffix


def test(work):
    verify=work/('verify'+suffix)
    invoke([cc,'build',root/'verify_scalar.gy','-o',verify],work)
    runs=0
    def command(argv,rc=0):
        nonlocal runs
        runs+=1
        p=invoke(argv,work,rc,timeout=120)
        return json.loads(p.stdout)
    def emit(src,target,op='proof',fail=None):
        path=work/'unit.gy'
        if op=='build':src+='fn main(x:i64)->i64{return square(x);}'
        path.write_text(src,'ascii')
        out=work/f'new{runs}'
        d=command([cc,op,path.name,'--target',target,'-o',out.name],int(fail is not None))
        if fail:
            assert not out.exists() and not d['ok'] and d['code']==fail,d
            return d.get('contractFailure')
        assert d['ok'] and out.exists(),d
        return out
    units=command([cc,'capabilities','--json'])['machine']['scalarChecks']['workUnitSize']
    power=units.bit_length()-2
    assert power>3 and 2*power<63
    mask=(1<<(2*power))-1
    last=(1<<power)-1
    src=(f'@spec {{range0:0 {last} work:adaptive(1) proof:symbolic result:mul(x0,x0)}}\n'
         f'fn square(x:i64)->i64{{return x*x&{mask};}}\n')
    for target in ('linux-x64','windows-x64'):
        strict=emit(src.replace('adaptive(1)','1'),target,fail='S324')
        assert strict['reason']=='spec_budget' and strict['limit']==units,strict
        proof=emit(src,target)
        obj=emit(src,target,'object')
        assert proof.read_bytes()==emit(src.replace('adaptive(1)','adaptive'),target).read_bytes()
        cmd=[verify,proof.name,'--object',obj.name,'--work']
        assert command([*cmd,'1'],2)['reason']=='spec_budget'
        for v in ('adaptive:1','adaptive:2','adaptive'):
            report=command([*cmd,v])
            assert report['objectCompared'] and report['exports'][0]['arithmetic']=='bitvector'
        # The endpoints and midpoint agree. The first wrong value is interior.
        mutant=src.replace('&'+str(mask),'&'+str(mask-4))
        for op in ['proof','object','build','header']:
            wrong=emit(mutant,target,op,'S324')
            assert wrong['reason']=='spec_mismatch' and wrong['actual']!=wrong['expected'],wrong
            x,=wrong['inputs']
            assert 0<x<last and wrong['actual']==x*x&(mask-4) and wrong['expected']==x*x
        d=json.loads(proof.read_bytes())
        row,=d['exports']
        raw=bytes.fromhex(row['hex'])
        a,b=[i.to_bytes(4,'little') for i in (mask,mask-4)]
        assert raw.count(a)==1
        row['hex']=raw.replace(a,b).hex()
        (work/'wrong.json').write_text(json.dumps(d),'ascii')
        mismatch=command([verify,'wrong.json','--work','adaptive:1'],1)
        assert mismatch['reason']=='spec_mismatch' and mismatch['actual']!=mismatch['expected']
        for bad in ('adaptive(0)','adaptive(-1)','adaptive(1','adaptive()','adaptive work:2'):
            emit(src.replace('adaptive(1)',bad),target,fail='S357')
        for bad in ('adaptive:0','adaptive:','adaptive:-1','adaptive:1:1'):
            assert command([*cmd,bad],2)['reason']=='usage'
        # Count all tuples beyond one unit even when only one variable is live.
        plain=(f'@spec {{range0:0 {last} range1:-1 1 work:adaptive(1) proof:exhaustive result:x0}}'
               'fn pick(x:i64,y:i64)->i64{return x;}')
        p=emit(plain,target)
        assert command([verify,p.name,'--work','adaptive:1'])['exports'][0]['cases']==3*(last+1)
        assert command([verify,p.name,'--work','1'],2)['reason']=='spec_budget'
    return dict(compiler=sha256(cc.read_bytes()).hexdigest(),passed=runs,axisPoints=last+1)


if __name__=='__main__':
    if not __debug__: raise RuntimeError('enable assertions')
    with TemporaryDirectory(dir=root/'build') as d:print(json.dumps(test(Path(d))))
