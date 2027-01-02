"""Exercise the three documented CLI scopes and a complete four-axis domain."""
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix


def selector(work, verify, recheck, raw):
    # This optional dispatcher only chooses native tools. It must never
    # downgrade an explicit pair/triple or recalculate an observation.
    runner = [sys.executable, '-I', '-B', '-S']
    cli = runner + [root/'bootstrap/scalar.py']
    manifest = runner + [root/'bootstrap/scalar_proof.py']
    tools = {'source': ('--compiler', cc), 'verify': ('--checker', verify),
             'recheck': ('--checker', recheck)}
    scopes = {'source': 'scalar-source', 'verify': 'scalar-arithmetic', 'recheck': 'scalar-io'}

    def call(mode, *args, status=0, reason=None, tool=None):
        flag, default = tools[mode]
        data = raw(*cli, mode, *(['--dev'] if mode == 'source' else []), *args, flag, tool or default, code=status)
        result = json.loads(data)
        assert result['ok'] is (status == 0) and result['scope'] == scopes[mode], result
        assert result.get('reason') == reason, result
        if status:
            assert 'exports' not in result, result
        return result

    help_text = raw(*cli, '--help')
    for name in scopes:
        assert name.encode() in help_text and b'usage:' in raw(*cli, name, '--help')
    for args in [[], ['unknown']]:
        bad = json.loads(raw(*cli, *args, code=2))
        assert bad['scope'] == 'scalar-cli' and bad['reason'] == 'usage'
    # A source verdict keeps the selected method, even for a bare report
    # where there is no companion object or independent checker.
    (work/'symbolic.gy').write_text(
        f'@spec {{range0:{-(1 << 63)} {(1 << 63)-1} proof:auto result:bxor(x0,-1)}}\n'
        'fn negateBits(v:i64)->i64{return ~v;}\n', encoding='ascii')
    for target in ('bare-x64', 'windows-x64', 'linux-x64'):
        check = call('source', root/'examples/pixel_offset.gy', '--target', target)
        assert check['independentReplay'] is False and check['target'] == target
        assert check['exports'] == [dict(symbol='pixelOffset', cases=65536, arithmetic='exhaustive')]
        symbolic = call('source', 'symbolic.gy', '--target', target)
        assert symbolic['independentReplay'] is False and symbolic['target'] == target
        assert symbolic['exports'] == [dict(symbol='negateBits', cases=0, arithmetic='bitvector')]
    call('source', root/'examples/pop_delay.gy', '--target', 'bare-x64',
         status=2, reason='unsupported_profile')
    call('source', 'none.gy', status=2, reason='io_error')
    call('source', root/'examples/pop_delay.gy', '--target', 'linux-x64', '--target', 'windows-x64',
         status=2, reason='usage')
    big = (1 << 53) + 1
    values = [-(1 << 63), (1 << 63) - 1, -big, big]
    axes = ' '.join(f'range{i}:{v} {v}' for i, v in enumerate(values))
    unit = '@spec {' + axes + ' result:x3}\nfn last(a:i64,b:i64,c:i64,d:i64)->i64{return d;}\n'
    (work/'edge.gy').write_text(unit, encoding='ascii')
    (work/'error.gy').write_text(unit.replace('return d;', 'return d-1;'), encoding='ascii')
    first = call('source', 'error.gy', status=1, reason='spec_mismatch')['diagnostic']['contractFailure']
    assert (first['inputs'], first['expected'], first['actual']) == (values, big, big - 1)
    raw(*manifest, 'emit', '--dev', 'edge.gy', '--compiler', cc, '--target', 'linux-x64', '-o', 'bundle')
    proof, obj, companion = ['bundle/'+name for name in ('proof.json', 'object.bin', 'manifest.json')]
    pair = [proof, '--object', obj]
    triple = [*pair, '--manifest', companion]
    before = {f: (work/f).read_bytes() for f in (proof, obj, companion)}
    for args in [[proof], pair, triple, [*triple, "--work", "1"]]:
        expected = json.loads(raw(verify, *args))
        assert call('verify', *args) == expected
    for args in [[proof, '--object'], [proof, '--object', '--help'], [proof, '--manifest', companion], [*pair, '--object', obj],
                 [*triple, '--manifest', companion], [proof, '--work', '0'],
                 [proof, '--work', '1', '--work', '2']]:
        call('verify', *args, status=2, reason='usage')
    for args in [['missing.json'], [proof, '--object', 'missing.o'], [*pair, '--manifest', 'missing.json']]:
        err = call('verify', *args, status=2, reason='io_error')
        assert err['code'] == 'R019'
    call('verify', proof, '--object', 'edge.gy', status=1, reason='object_mismatch')
    call('verify', *pair, '--manifest', proof, status=2, reason='unsupported_version')
    call('verify', proof, tool=work/'not-built', status=2, reason='checker_unavailable')
    call('verify', proof, tool=recheck, status=2, reason='wrong_checker')
    call('verify', 'bare-x64.json', status=2, reason='unsupported_profile')
    invalid = json.loads(before[proof])
    invalid['exports'][0]['spec']['result'] = 'sub(x3,1)'
    (work/'changed.json').write_text(json.dumps(invalid), encoding='ascii')
    error = call('verify', 'changed.json', '--object', obj, status=1, reason='spec_mismatch')
    assert (error['inputs'], error['expected'], error['actual']) == (values, big - 1, big)

    statement = dict(schema='gyeol.scalar-io', version=1, symbol='echo', coverage='listed',
                     inputs=[[x] for x in values], result='x0', cases=len(values))
    (work/'echo.json').write_text(json.dumps(statement), encoding='ascii')
    table = ''.join(f'[{x},{x}]\n' for x in values)
    (work/'echo.jsonl').write_bytes(table.encode('ascii'))
    assert call('recheck', 'echo.json', 'echo.jsonl') == json.loads(raw(recheck, 'echo.json', 'echo.jsonl'))
    call('recheck', 'echo.json', 'echo.jsonl', '--work', '1', '--max-bytes', '1',
         status=2, reason='spec_budget')
    (work/'incorrect.jsonl').write_bytes(table.replace(f',{big}]', f',{big-1}]').encode('ascii'))
    mismatch = call('recheck', 'echo.json', 'incorrect.jsonl', status=1, reason='spec_mismatch')
    assert (mismatch['inputs'], mismatch['expected'], mismatch['actual']) == ([big], big, big - 1)
    call('recheck', 'echo.json', 'missing.jsonl', status=2, reason='io_error')
    call('verify', 'echo.json', status=2, reason='unsupported_version')
    for other in (proof, companion, 'bare-x64.json'):
        call('recheck', other, 'echo.jsonl', status=2, reason='unsupported_version')
    assert before == {f: (work/f).read_bytes() for f in before}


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
    assert spec['caseLimit'] == 65536 and spec['exhaustiveInputs'] == 'signature' and spec['polynomialInputs'] == 'signature'
    assert spec['bitvectorInputs'] == 'signature' and {'poly', 'auto', 'exhaustive'} <= set(spec['proofModes'])
    assert spec['workUnits'] > 0 and spec['workUnitSize'] > 0
    verify = work / ('gyeol-verify' + suffix)
    recheck = work / ('gyeol-recheck' + suffix)
    for program, src in [(verify, 'verify_scalar.gy'), (recheck, 'recheck_scalar.gy')]:
        reply(cc, 'dev', 'build', root/src, '-o', program)
    proof = capabilities(verify)
    rows = capabilities(recheck)
    assert proof['tool'] == spec['proofTool'] == 'gyeol-verify' and proof['scope'] == 'scalar-arithmetic'
    assert rows['tool'] == spec['observationTool'] == 'gyeol-recheck' and rows['scope'] == 'scalar-io'
    assert proof['bareReport'] is rows['bareReport'] is False
    for key in ['caseLimit', 'caseLimitRole', 'exhaustiveInputs', 'polynomialInputs', 'bitvectorInputs',
                'workUnits', 'workUnitSize', 'leafBytes', 'graphSlots', 'formulaTerms', 'formulaDepth']:
        assert proof[key] == spec[key]
    assert proof['readLimits'] == spec['readLimits']
    for key in ('scope', 'imageScope', 'imageCompared'):
        assert proof['portable'][key] == spec['portable'][key]
    assert proof['portable']['imageFormats'] == ['ELF64', 'PE32+']
    assert proof['portable']['requiresTrustedRebuild'] is True
    assert proof['formats'] == ['ELF64', 'COFF'] and proof['manifestVersions'] == [1, 2, 3, 4, 5, 6, 7, 8]
    assert rows['maxInputs'] == 'statement' and rows['statementVersion'] == 1 and rows['caseLimit'] == 'work'
    assert rows['workUnitSize'] == spec['workUnitSize'] and rows['workUnits'] == spec['workUnits']
    assert rows['readLimits'] == spec['observationReadLimits']
    assert rows['coverage'] == ['exhaustive', 'listed']
    for program, scope in ((verify, proof['scope']), (recheck, rows['scope'])):
        help_text = raw(program, '--help')
        assert scope.encode() in help_text and b'Exit 0' in help_text
        refusal('usage', program, 'capabilities', '--json', '--extra')

    src = root/'examples/pixel_offset.gy'
    reports = {}
    for target in ['linux-x64', 'windows-x64', 'bare-x64']:
        name = target + '.json'
        reply(cc, 'dev', 'check', '--export', src, '--json', '--target', target)
        reply(cc, 'dev', 'proof', src, '-o', name, '--target', target)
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
            reply(cc, 'dev', 'object', src, '-o', obj, '--target', target)
            verdict = reply(verify, name, '--object', obj)
            assert verdict['objectCompared'] and not verdict['manifestCompared']
            assert verdict['exports'] == [dict(symbol='pixelOffset', arithmetic='exhaustive', cases=65536)]
    assert reports['bare-x64']['hex'] == reports['linux-x64']['hex']
    assert reports['bare-x64']['spec'] == reports['linux-x64']['spec'] == reports['windows-x64']['spec']

    selector(work, verify, recheck, raw)

    # Observation arity follows the statement, independently of the native ABI.
    data = dict(schema='gyeol.scalar-io', version=1, symbol='sum4', result='x0',
                coverage='listed', cases=1, inputs=[[1, 2, 3, 4]])
    (work/'io.json').write_text(json.dumps(data), encoding='ascii')
    (work/'io.jsonl').write_bytes(b'[1,2,3,4,1]\n')
    assert reply(recheck, 'io.json', 'io.jsonl')['arity'] == 4

    unit = src.read_text(encoding='ascii')
    expanded = unit.replace('32 47', '32 48')
    (work/'expanded.gy').write_text(expanded, encoding='ascii')
    reply(cc, 'dev', 'check', 'expanded.gy', '--json', '--target', 'bare-x64')
    for bad, reason in [(expanded.replace('result:', 'work:1 proof:exhaustive result:'), 'spec_budget'),
                        (unit.replace('column * pixelBytes;', 'column * pixelBytes + 1;'), 'spec_mismatch')]:
        (work/'bad.gy').write_bytes(bad.encode('ascii'))
        doc = reply(cc, 'dev', 'proof', 'bad.gy', '-o', 'bad.json', '--target', 'bare-x64', code=1)
        assert doc['code'] == 'S324' and not (work/'bad.json').exists()
        error = doc['contractFailure']
        assert error['reason'] == reason, error
        if reason == 'spec_budget':
            assert error['actual'] == 69632 and 0 < error['limit'] < error['actual']
        else:
            assert (error['inputs'], error['expected'], error['actual']) == ([0, 0, 32, 1], 0, 1)

    # Earlier unbound operands must win over a later infix operator.
    for axis in range(4):
        bounds = ' '.join(f'range{i}:0 1' for i in range(4) if i != axis)
        prefix = f'// 결\r\n@spec {{ {bounds} result:add('.encode()
        case = prefix + f'x{axis}&x0,1)}}\nfn f(a:i64,b:i64,c:i64,d:i64)->i64{{return a;}}'.encode()
        (work/'missing.gy').write_bytes(case)
        doc = reply(cc, 'dev', 'check', 'missing.gy', '--json', code=1)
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
    reply(cc, 'dev', 'build', 'sweep.gy', '-o', exe)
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
