"""Discard an incomplete diagram before replaying every affordable tuple."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parent))
from spec_auto import Suite, TARGETS, TOOL
from variants import host, invoke, root


def test(suite, target):
    source = (root/'examples/scalar_recovery.gy').read_text('ascii')
    files = suite.compile(source,target)
    proof = json.loads(files['proof'].read_bytes())
    row, = proof['exports']
    assert row['arithmetic']=='bitvector' and row['spec']['cases']==0
    manifest = suite.work/('replay-'+target+'.json')
    suite.cmd([*TOOL,'create','--proof',files['proof'],'--object',files['object'],
               '--checker',suite.checker,'--work','1','-o',manifest])
    result = suite.cmd([suite.checker,files['proof'].name,'--object',files['object'].name,
                        '--manifest',manifest.name,'--work','1'])
    assert result['manifestCompared'] and result['objectCompared']
    assert result['exports'] == [dict(symbol='square',arithmetic='bitvector',cases=0,replayCases=8192)]
    suite.counts['recovered'] += 1
    if target==host:
        assert int(invoke([files['build'],'8191'],suite.work).stdout)==8191**2
    # Endpoints and centre are odd or zero. Clear bit 2, which matters at x=2.
    mask = (8192**2-1).to_bytes(4,'little')
    raw = bytes.fromhex(row['hex'])
    assert raw.count(mask)==1
    row['hex'] = raw.replace(mask,(8192**2-5).to_bytes(4,'little')).hex()
    wrong = suite.work/'mutant.json'
    wrong.write_text(json.dumps(proof),'ascii')
    err = suite.cmd([suite.checker,wrong.name,'--work','1'],1)
    assert err['reason']=='spec_mismatch' and err['inputs']==[2] and err['actual']==0,err
    suite.counts['counterexamples'] += 1
    # A compiler with the same tight allowance must use its own full sweep.
    tight = source.replace('proof:symbolic','work:1 proof:auto')
    checked = suite.compile(tight,target,('proof','object'))
    verdict, = suite.replay(checked)['exports']
    assert verdict['arithmetic']=='exhaustive' and verdict['cases']==8192, verdict
    suite.compile(tight.replace('67108863','67108859'),target,reason='spec_mismatch')


if __name__=='__main__':
    if not __debug__: raise SystemExit('enable assertions')
    with TemporaryDirectory(dir=root/'build', prefix='recovery-') as work:
        suite=Suite(Path(work))
        for target in TARGETS: test(suite,target)
        print(json.dumps(dict(passed=sum(suite.counts.values()),**suite.counts)))
