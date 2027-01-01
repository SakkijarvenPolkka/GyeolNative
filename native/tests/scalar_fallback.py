"""Low-work word congruence, interval refinement and failure isolation."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_auto import HIGH, LOW, Suite, TARGETS
from variants import cc, host, invoke, root

SOURCE = (root/'examples/scalar_fallback.gy').read_text('ascii')
MASK = (1 << 64)-1


def check_target(suite, target):
    files = suite.compile(SOURCE, target)
    report = suite.replay(files, manifest=True, version=4)
    proof = json.loads(files['proof'].read_bytes())
    assert [(r['arithmetic'], r['cases']) for r in report['exports']] == [('bitvector', 0)]*2
    symbols = suite.cmd([cc, 'inspect', files['source'], '--symbols', '--json',
                         '--target', target])['functions']
    for row in proof['exports']:
        record = next(f['machine'] for f in symbols if f['name'] == row['symbol'])
        span = record['leaf']
        raw = bytes.fromhex(row['hex'])
        pos = row['offset']
        assert raw == files['object'].read_bytes()[pos:pos+len(raw)]
        assert raw == files['build'].read_bytes()[span['start']:span['end']]
        assert row['linkSymbol'].encode() in files['header'].read_bytes()
        suite.counts['leafCompared'] += 1
    # The checker allocates its own budget for the whole document.
    args = [suite.checker, files['proof'].name, '--object', files['object'].name, '--work']
    assert suite.cmd(args+['2'])['exports'] == report['exports']
    assert suite.cmd(args+['1'], 2)['reason'] == 'spec_budget'
    suite.counts['replayQuota'] += 2
    if target == host:
        for x, y, z in [(LOW,HIGH,-2000000000), (HIGH,LOW,0), (1,0,2000000000),
                        (-1,-1,-1), (0x1234,0x5678987600000000,1987654321)]:
            out = invoke([files['build'], str(x), str(y), str(z)], suite.work)
            got = list(map(int,out.stdout.split()))
            assert got == [(x & 2147483647)*((y & MASK) >> 33), 2000000000**2-z*z], got
            suite.counts['executed'] += 1

    wrong = SOURCE.replace('b >>> 33', 'b >>> 34')
    err = suite.compile(wrong,target,reason='spec_mismatch')['failure']
    x,y = err['inputs']
    assert err['expected'] == (x & 2147483647)*((y & MASK) >> 33)
    assert err['actual'] == (x & 2147483647)*((y & MASK) >> 34)
    assert err['expected'] != err['actual']
    changed = deepcopy(proof)
    changed['exports'][0]['spec']['result'] = 'mul(band(x0,2147483647),shr(x1,34))'
    suite.replay(files,altered=changed,reason='spec_mismatch')

    # Equal endpoints alone would accept this interior overflow. The
    # implementation and formula have the same structure in both versions.
    bad = SOURCE.replace('2000000000','3100000000')
    err = suite.compile(bad,target,reason='spec_domain')['failure']
    assert err['inputs'] == [0]
    changed = deepcopy(proof)
    spec=changed['exports'][1]['spec']
    inner='mul(add(x0,3100000000),sub(3100000000,x0))'
    spec['result']=f"add({spec['result']},band({inner},0))"
    suite.replay(files,altered=changed,reason='spec_domain')


def limits(suite):
    # Same function over a larger interval requires further subdivisions.
    start = SOURCE.index('@spec', SOURCE.index('fn product'))
    case = SOURCE[start:SOURCE.index('fn main')]
    for radius in (2100000000,2500000000,3000000000):
        files = suite.compile(case.replace('2000000000',str(radius)),host,('proof','object'))
        args = [suite.checker, files['proof'].name, '--object', files['object'].name, '--work','1']
        assert suite.cmd(args)['exports'][0]['arithmetic'] == 'bitvector'
        suite.counts['replayed'] += 1

    # The true product still needs a proof if one dependency is spelled
    # differently. This low allowance cannot cover the multiplication
    # diagram, so even a complete set of agreeing probes is insufficient.
    other = SOURCE.replace('(a & 2147483647)','((a << 33) >>> 33)')
    suite.compile(other,host,reason='spec_budget')
    files = suite.compile(SOURCE[:start],
                          host,('proof','object'))
    changed = json.loads(files['proof'].read_bytes())
    changed['exports'][0]['spec']['result'] = 'mul(shr(shl(x0,33),33),shr(x1,33))'
    raw = suite.work/'unresolved.json'
    raw.write_text(json.dumps(changed),encoding='ascii')
    err = suite.cmd([suite.checker,raw.name,'--work','1'],2)
    assert err['reason']=='spec_budget',err
    suite.counts['replayRefused'] += 1


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('enable assertions')
    with TemporaryDirectory() as folder:
        suite=Suite(Path(folder))
        for target in TARGETS:
            check_target(suite,target)
        limits(suite)
        print(json.dumps(dict(passed=sum(suite.counts.values()), **suite.counts)))
