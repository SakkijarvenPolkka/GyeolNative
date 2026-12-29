"""Exercise the three documented CLI scopes and a complete four-axis domain."""
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix


def check(work):
    runs = 0

    def raw(*cmd, code=0):
        nonlocal runs
        result = invoke(list(cmd), work, code, timeout=90)
        runs += 1
        assert not result.stderr
        return result.stdout

    def reply(*cmd, code=0):
        doc = json.loads(raw(*cmd, code=code))
        assert doc['ok'] is (code == 0), doc
        return doc

    def refusal(reason, *cmd, code=2):
        doc = reply(*cmd, code=code)
        assert doc['reason'] == reason, doc

    def capabilities(program):
        assert b'capabilities --json' in raw(program, '--help')
        return json.loads(raw(program, 'capabilities', '--json'))

    catalog = capabilities(cc)
    # The full catalog version must reach stdout, including its line ending.
    version = raw(cc, '--version')
    assert version.replace(b'\r\n', b'\n') == catalog['version'].encode('ascii') + b'\n', version
    spec = catalog['machine']['scalarChecks']
    assert spec['caseLimit'] == 65536 and spec['exhaustiveInputs'] == 4 and spec['polynomialInputs'] == 3
    verify = work / ('gyeol-verify' + suffix)
    recheck = work / ('gyeol-recheck' + suffix)
    for program, src in [(verify, 'verify_scalar.gy'), (recheck, 'recheck_scalar.gy')]:
        reply(cc, 'build', root/src, '-o', program)
    proof = capabilities(verify)
    rows = capabilities(recheck)
    assert proof['tool'] == spec['proofTool'] == 'gyeol-verify' and proof['scope'] == 'scalar-arithmetic'
    assert rows['tool'] == spec['observationTool'] == 'gyeol-recheck' and rows['scope'] == 'scalar-io'
    assert proof['bareReport'] is rows['bareReport'] is False
    for key in ['caseLimit', 'exhaustiveInputs', 'polynomialInputs']:
        assert proof[key] == spec[key]
    assert proof['formats'] == ['ELF64', 'COFF'] and proof['manifestVersions'] == [1, 2]
    assert rows['maxInputs'] == 3 and rows['statementVersion'] == 1 and rows['caseLimit'] == spec['caseLimit']
    assert rows['coverage'] == ['exhaustive', 'listed']
    for program in (verify, recheck):
        refusal('usage', program, 'capabilities', '--json', '--extra')

    src = root/'examples/pixel_offset.gy'
    reports = {}
    for target in ['linux-x64', 'windows-x64', 'bare-x64']:
        name = target + '.json'
        reply(cc, 'check', '--export', src, '--json', '--target', target)
        reply(cc, 'proof', src, '-o', name, '--target', target)
        report = json.loads((work/name).read_bytes())
        item, = report['exports']
        assert len(item['inputRanges']) == 4 and item['spec']['cases'] == 65536
        assert item['arithmetic'] == 'exhaustive' and item['symbol'] == 'pixelOffset'
        reports[target] = item
        if target == 'bare-x64':
            assert report['format'] == spec['bareReport'] and report['image'] is False
            assert report['basis'] == 'checked-symbol' and 'proof' not in item
            refusal('unsupported_profile', verify, name)
            refusal('unsupported_version', recheck, name, 'unused.jsonl')
        else:
            obj = target + '.bin'
            reply(cc, 'object', src, '-o', obj, '--target', target)
            verdict = reply(verify, name, '--object', obj)
            assert verdict['objectCompared'] and not verdict['manifestCompared']
            assert verdict['exports'] == [dict(symbol='pixelOffset', arithmetic='exhaustive', cases=65536)]
    assert reports['bare-x64']['hex'] == reports['linux-x64']['hex']
    assert reports['bare-x64']['spec'] == reports['linux-x64']['spec'] == reports['windows-x64']['spec']

    # The v1 observation schema cannot accept a fourth positional input.
    data = dict(schema='gyeol.scalar-io', version=1, symbol='sum4', result='x0',
                coverage='listed', cases=1, inputs=[[1, 2, 3, 4]])
    (work/'io.json').write_text(json.dumps(data), encoding='ascii')
    (work/'io.jsonl').write_bytes(b'[1,2,3,4,1]\n')
    refusal('invalid_statement', recheck, 'io.json', 'io.jsonl', code=1)

    unit = src.read_text(encoding='ascii')
    for bad, reason in [(unit.replace('32 47', '32 48'), 'spec_budget'),
                        (unit.replace('column * pixelBytes;', 'column * pixelBytes + 1;'), 'spec_mismatch')]:
        (work/'bad.gy').write_bytes(bad.encode('ascii'))
        doc = reply(cc, 'proof', 'bad.gy', '-o', 'bad.json', '--target', 'bare-x64', code=1)
        assert doc['code'] == 'S324' and not (work/'bad.json').exists()
        error = doc['contractFailure']
        assert error['reason'] == reason, error
        if reason == 'spec_budget':
            assert (error['actual'], error['limit']) == (69632, 65536)
        else:
            assert (error['inputs'], error['expected'], error['actual']) == ([0, 0, 32, 1], 0, 1)

    # Earlier unbound operands must win over a later infix operator.
    for axis in range(4):
        bounds = ' '.join(f'range{i}:0 1' for i in range(4) if i != axis)
        prefix = f'// 결\r\n@spec {{ {bounds} result:add('.encode()
        case = prefix + f'x{axis}&x0,1)}}\nfn f(a:i64,b:i64,c:i64,d:i64)->i64{{return a;}}'.encode()
        (work/'missing.gy').write_bytes(case)
        doc = reply(cc, 'check', 'missing.gy', '--json', code=1)
        assert doc['code'] == 'S357' and doc['span'] == dict(start=len(prefix), end=len(prefix)+2), doc
        assert 'range' in doc['hint']

    # Execute the full grid once on the host. Use a separate integer oracle
    # and two bytes per result to avoid one output system call per tuple.
    source = unit + """
fn main()->unit {
    let result = bytes(131072);
    var k = 0;
    for size in 1..5 { for stride in 32..48 {
        for row in 0..32 { for col in 0..32 {
            let offset = pixelOffset(col,row,stride,size);
            result[k] = offset & 255;
            result[k+1] = offset >> 8;
            k = k+2;
        }}
    }}
    write_bytes(result);
}
"""
    (work/'sweep.gy').write_bytes(source.encode('ascii'))
    exe = work/('sweep'+suffix)
    reply(cc, 'build', 'sweep.gy', '-o', exe)
    expected = b''.join(pack('<H', (y*pitch+x)*size)
                        for size in range(1, 5) for pitch in range(32, 48)
                        for y in range(32) for x in range(32))
    assert raw(exe) == expected
    return dict(host=host, passed=runs, observedTuples=len(expected)//2)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('enable assertions')
    with TemporaryDirectory(prefix='scalar-cli-', dir=root/'build') as path:
        print(json.dumps(check(Path(path))))
