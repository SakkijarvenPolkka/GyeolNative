"""Compare the broker's packed views to independent standalone invocations."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory

if not __debug__:
    raise RuntimeError('enable assertions')

HOST = 'windows-x64' if os.name == 'nt' else 'linux-x64'
COMPILER = 'gyeol.exe' if os.name == 'nt' else 'gyeol-linux-x64'
FAMILIES = ['original', 'alpha', 'result-binding', 'holdout-commutation-identity', 'holdout-input-aliases']
SOURCE = b"""@spec { range0:0 7 proof:exhaustive nmh:data result:add(x0,1) }
@machine_contract { target:x86_64 max_bytes:64 max_instructions:16 max_branches:0 max_literals:3 max_rodata_bytes:0 branchless:true }
fn bump(x:i64)->i64 {return x+1;}
fn main(x:i64)->i64 {return bump(x);}
"""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def invoke(cc, folder, *args, reject=False):
    def snapshot():
        return {p.name: p.read_bytes() for p in folder.iterdir()}
    if reject:
        before = snapshot()
    p = subprocess.run([cc, *args], cwd=folder, capture_output=True, input=b'', timeout=90)
    assert not p.stderr, (args, p)
    if reject:
        assert p.returncode in (1, 2) and not json.loads(p.stdout)['ok'], (args, p)
        assert before == snapshot(), args
    else:
        assert not p.returncode and json.loads(p.stdout)['ok'], (args, p)
    return p.stdout


def packet(obj, proof, header):
    return obj + proof + header + struct.pack('<4sIII', b'GEV1', len(obj), len(proof), len(header))


def compare(cc, acceptance, target, scratch):
    # certification.py still runs all eight independent commands per case
    # and replays the original audit after its fault-injection matrix.
    manual = acceptance / ('audit-' + target)
    stage = manual / json.loads((manual / 'protocol.json').read_bytes())[0]
    name = ('bill' if target == HOST else 'cross') + ('.exe' if target == 'windows-x64' else '')
    image = acceptance / 'app' / name
    receipt = (manual / 'accepted.json').read_bytes()
    assert receipt == (stage / 'receipt.json').read_bytes() == image.with_name(name + '.gyeol.json').read_bytes()
    signed = json.loads(receipt)
    assert signed['target'] == target and signed['compilerSha256'] == digest(cc.read_bytes())
    assert signed['imageSha256'] == digest(image.read_bytes())
    assert [c['family'] for c in signed['cases']] == FAMILIES
    for i, case in enumerate(signed['cases']):
        def read(suffix, prefix='u'):
            return (stage / f'{prefix}{i}.{suffix}').read_bytes()
        source, obj, proof, header, symbols, binary = map(read, ('gy', 'obj', 'json', 'h', 'map', 'bin'))
        assert case['loweredSha256'] == digest(source) and case['headerSha256'] == digest(header)
        assert header == read('h', 'r') and binary == read('bin', 'r')
        replay = case['replay']
        assert replay['ok'] and replay['target'] == target
        for view, data in [('object', obj), ('proof', proof), ('symbols', symbols),
                           ('image', binary), ('reference', read('bin', 'r'))]:
            assert replay[view + 'Sha256'] == digest(data)
            if view != 'proof':
                assert replay[view + 'Compared'] is True
        (scratch / 'case.gy').write_bytes(source)
        dest = scratch / f'{target}-{i}.gev'
        actual = invoke(cc, scratch, 'dev', 'evidence', 'case.gy', '--target', target, '-o', dest.name)
        assert actual == symbols and dest.read_bytes() == packet(obj, proof, header), (target, i)
    return digest(receipt)


def boundaries(cc, target, scratch):
    source = scratch / 'input.gy'
    source.write_bytes(SOURCE)
    inputs = ['input.gy', '--target', target]
    args = ['dev', 'evidence', *inputs, '-o', 'result.gev']
    invoke(cc, scratch, 'dev', 'check', *inputs, '--json')
    for kind in ('object', 'proof', 'header', 'build'):
        invoke(cc, scratch, 'dev', kind, *inputs, '-o', kind + '.out')
    symbols = invoke(cc, scratch, 'dev', 'inspect', *inputs, '--symbols')
    assert invoke(cc, scratch, *args) == symbols
    expected = packet(*[(scratch / (view + '.out')).read_bytes() for view in ('object', 'proof', 'header')])
    assert (scratch / 'result.gev').read_bytes() == expected
    invoke(cc, scratch, *args, reject=True)  # existing output is immutable
    (scratch / 'result.gev').unlink()
    for bad in [args[1:], ['dev', 'evidence', *inputs], ['dev', 'evidence', 'input.gy', '-o', 'result.gev'],
                ['dev', 'evidence', 'input.gy', '--target', 'bare-x64', '-o', 'result.gev'],
                [*args, '--incremental', 'app.gic'], [*args, '--jobs', '2'], [*args, '--overwrite'],
                [*args, '--force'], [*args, '--timed'], [*args, '--target', target], [*args, '-o', 'duplicate.gev']]:
        invoke(cc, scratch, *bad, reject=True)
    for data, reason in [(SOURCE.replace(b'x+1', b'x+2'), 'spec_mismatch'),
                         (SOURCE.replace(b'max_bytes:64', b'max_bytes:1'), 'max_bytes')]:
        source.write_bytes(data)
        packed = invoke(cc, scratch, *args, reject=True)
        check = invoke(cc, scratch, 'dev', 'check', *inputs, '--json', reject=True)
        obj = invoke(cc, scratch, 'dev', 'object', *inputs, '-o', 'failed.obj', reject=True)
        assert packed == obj and json.loads(packed)['code'] == 'S324'
        # dev check can use the host object's layout on a cross target.
        # Match the exact target offset above and all other fields below.
        checked, actual = json.loads(check), json.loads(packed)
        for error in (checked, actual):
            assert error['contractFailure'].pop('objectOffset') >= 0
        assert checked == actual
        fault = actual['contractFailure']
        assert fault['reason'] == reason
        if reason == 'spec_mismatch':
            x, = fault['inputs']
            assert 0 <= x <= 7 and fault['expected'] == x + 1 and fault['actual'] == x + 2
        else:
            assert fault['actual'] > fault['limit'] == 1
    gir = Path(__file__).resolve().parents[1] / 'examples/ir-affine.gir'
    for unavailable in [SOURCE.split(b'fn main')[0], b'fn main(x:i64)->i64 {return x;}', gir.read_bytes()]:
        source.write_bytes(unavailable)
        invoke(cc, scratch, *args, reject=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--tools', required=True, type=Path)
    parser.add_argument('--acceptance', required=True, type=Path)
    options = parser.parse_args()
    cc = (options.tools / COMPILER).resolve()
    receipts = {}
    for target in ('linux-x64', 'windows-x64'):
        with TemporaryDirectory() as name:
            receipts[target] = compare(cc, options.acceptance, target, Path(name))
            boundaries(cc, target, Path(name))
    print(json.dumps(dict(ok=True, host=HOST, variants=len(receipts) * len(FAMILIES), receipts=receipts)))


if __name__ == '__main__':
    main()
