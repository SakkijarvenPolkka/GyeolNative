"""Hosted binary32 boundaries, exported integer leaf evidence and cache replay."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix, dev_command, dev_success
from fp_target_isolation import compile_for, targets

HOSTS = ('linux-x64', 'windows-x64')
APP = """// 결
fn main(n:i64)->i64 {
    let x=to_f32(n);
    return f32_bits(step(x,to_f32(2)));
}
"""
LIB = """fn step(x:f32,y:f32)->f32 {return x*y+to_f32(1);}
"""
LEAF = """@spec { range0:0 7 result:add(x0,2) }
@machine_contract { target:x86_64 max_bytes:32 }
fn addtwo(v:i64)->i64 {return v+2;}
"""
VERBS = ('check', 'check --export', 'build', 'inspect', 'object', 'header', 'proof')
EXPORTS = ('check --export', 'object', 'header', 'proof')
WRITERS = ('object', 'header', 'proof', 'build')


def verify_leaf(files, symbols, target):
    proof = json.loads(files['proof'])
    assert proof['objectBytes'] == len(files['object'])
    assert proof['abi'] == ('sysv-amd64' if target == 'linux-x64' else 'ms-x64')
    leaf, = proof['exports']
    assert leaf['symbol'] == 'addtwo' and leaf['arithmetic'] == 'exhaustive'
    assert leaf['spec']['cases'] == 8 and leaf['spec']['result'] == 'add(x0,2)'
    assert leaf['linkSymbol'].encode() in files['header']
    for name in ('step', 'main'):
        assert symbols[name]['proof'] is None and symbols[name]['leaf'] is None
    machine = symbols['addtwo']
    assert machine['proof']['casesPerPath'] == 8
    span, offset = machine['leaf'], leaf['offset']
    code = files['build'][span['start']:span['end']]
    assert len(code) == 14
    assert code == files['object'][offset:offset+len(code)] == bytes.fromhex(leaf['hex'])
    return dict(abi=proof['abi'], appSpan=span, offset=offset, hex=code.hex())


def contracts(work, target, counts):
    variants = {
        'ordinary': ('', '', ''),
        'leaf': (LEAF, '', ''),
        'mismatch': (LEAF.replace('v+2', 'v+3'), 'S324', ''),
        'budget': (LEAF.replace('max_bytes:32', 'max_bytes:1'), 'S324', ''),
        # Mixed signatures are valid. Reject the explicit numeric conversions at the call.
        'parameter': (LEAF.replace('v:i64', 'v:f32').replace('v+2', 'trunc_i64(v)+2'), 'S350', 'trunc_i64'),
        'result': (LEAF.replace('->i64', '->f32').replace('v+2', 'to_f32(v+2)'), 'S350', 'to_f32'),
        'local': (LEAF.replace('return', 'let z=to_f32(v);return'), 'S350', 'to_f32'),
        'conversion': (LEAF.replace('v+2', 'trunc_i64(to_f32(v))+2'), 'S350', 'trunc_i64'),
        'machine': (LEAF.split('\n', 1)[1].replace('v+2', 'trunc_i64(to_f32(v))+2'), 'S350', 'trunc_i64'),
    }
    evidence = {}
    for label, (decl, error, token) in variants.items():
        src = work/(label+'.gy')
        src.write_bytes((APP+LIB+decl).encode())
        files, symbols = {}, {}
        for verb in VERBS:
            opts = ['--symbols'] if verb == 'inspect' else ['--json']
            dest = work/(target+label+verb+suffix)
            if verb in WRITERS:
                opts = ['-o', dest]
            code = 'S350' if label == 'ordinary' and verb in EXPORTS else error
            cmd = dev_command(cc, *verb.split(), src, *opts, '--target', target)
            reply = json.loads(invoke(cmd, work, int(bool(code))).stdout)
            assert reply['ok'] == (not code), (label, verb, reply)
            assert dest.exists() == (not code and verb in WRITERS)
            if code:
                assert reply['code'] == code, (label, verb, reply)
                if token:
                    span = reply['span']
                    assert reply['offset'] == span['start']
                    assert src.read_bytes()[span['start']:span['end']] == token.encode()
                if label in ('mismatch', 'budget'):
                    failure = reply['contractFailure']
                    if label == 'mismatch':
                        assert failure['reason'] == 'spec_mismatch' and failure['inputs'] == [0]
                        assert (failure['actual'], failure['expected']) == (3, 2)
                    else:
                        assert failure['reason'] == 'max_bytes'
                        assert (failure['actual'], failure['limit']) == (14, 1)
                    evidence[label] = failure
                if verb in WRITERS:
                    counts['absentArtifacts'] += 1
                    dest.write_bytes(b'preserve')
                    denied = json.loads(invoke([*cmd, '--force'], work, 1).stdout)
                    assert denied['code'] == code and dest.read_bytes() == b'preserve', denied
                    counts['preservedArtifacts'] += 1
                counts[code] += 1
            else:
                counts['accepted'] += 1
                if verb == 'inspect':
                    symbols = {f['name']: f['machine'] for f in reply['functions']}
                if verb in WRITERS:
                    files[verb] = dest.read_bytes()
                    if verb == 'build' and target == host:
                        assert int(invoke([dest, '3'], work).stdout) == 0x40e00000
                        counts['executions'] += 1
        if label == 'leaf':
            evidence['leaf'] = verify_leaf(files, symbols, target)
    return evidence


def boundaries(work, counts):
    module = 'fn main()->unit{}'
    bad = [
        ('S308', 'fn main(x:f32)->i64{return 0;}'),
        ('S308', 'fn main()->f32{return to_f32(1);}'),
        ('S341', 'fn main()->unit{print(to_f32(2));}'),
        ('S363', '@extern("sample.so","in") fn ext(x:f32)->i64;'+module),
        ('S363', '@extern("sample.so","out") fn ext(x:i64)->f32;'+module),
        ('S363', '@callback fn cb(x:f32)->i64{return 0;}'+module),
        ('S363', '@callback fn cb(x:i64)->f32{return to_f32(x);}'+module),
        ('S362', '@callback fn cb(x:i64)->i64{return f32_bits(to_f32(x));}'+module),
        ('S307', 'fn main()->unit{let x=f32_bits(to_f32(1),2);}')
    ]
    for expr in ('to_f32(false)', 'f32_bits(1.0)', 'to_f64(1.0)', 'to_f32(to_f32(1))',
                 'sqrt_f32(1.0)', 'f32_from_bits(to_f32(1))', 'trunc_i64(3)',
                 'to_f32(1)+1.0', 'to_f64(to_f32(1))*to_f32(2)', 'to_f32(1)==1.0',
                 'sqrt_f64(to_f32(1))', 'f64_bits(to_f32(0))', 'step(to_f32(1),1.0)'):
        bad.append(('S305', 'fn main()->unit{let z='+expr+';}'+LIB))
    constant = work/'initializer.gy'
    constant.write_bytes(('const q=to_f32(1);'+module).encode())
    for target in HOSTS:
        out = work/('initializer-'+target)
        for args in (['check', constant, '--json'], ['build', constant, '-o', out]):
            err = json.loads(invoke(dev_command(cc, *args, '--target', target), work, 1).stdout)
            assert err['code'] == 'S335' and err['offset'] == 8 and not out.exists(), err
        counts['typePairs'] += 1
        for i, (code, body) in enumerate(bad):
            compile_for(cc, work, 'type'+str(i), target, [body], code)
            counts['typePairs'] += 1
    entry = 'fn main(a:i64,b:i64)->i64{BODYreturn a-b;}'
    for target in targets:
        for i, statement in enumerate(('let x=to_f32(a);', 'let x=f32_from_bits(a);',
                                      'let x:f32=to_f32(a);', 'let x=[to_f32(b);4];',
                                      'if false {let x=to_f32(a);}')):
            compile_for(cc, work, 'device'+str(i), target, [entry.replace('BODY', statement)], 'S362')
            counts['devicePairs'] += 1
        compile_for(cc, work, 'deviceLib', target, [entry.replace('BODY', ''), LIB], 'S362')
        counts['devicePairs'] += 1


def cache(work, target, counts):
    app, lib = work/'app.gy', work/'step.gy'
    app.write_bytes(APP.encode())
    cache = work/(target+'.gic')
    digests = []
    for index, (text, status, want) in enumerate(((LIB, 'written', 0x40e00000),
                                                  (LIB, 'hit', 0x40e00000),
                                                  (LIB.replace('+to_f32', '-to_f32'), 'written', 0x40a00000))):
        lib.write_bytes(text.encode())
        cmd = [cc, 'dev', 'check-many', app, lib, '--json', '--target', target]
        assert json.loads(invoke(cmd, work).stdout) == dev_success()
        out = work/(target+str(index)+suffix)
        cmd = [cc, 'dev', 'build-many', app, lib, '-o', out, '--jobs', '2', '--target', target,
               '--incremental', cache]
        info = json.loads(invoke(cmd, work).stdout)
        assert info['ok'] and info['incremental']['cache'] == status, info
        digests.append(sha256(out.read_bytes()).hexdigest())
        assert json.loads(invoke(cmd, work, 1).stdout)['code'] == 'S503'
        assert sha256(out.read_bytes()).hexdigest() == digests[-1]
        if target == host:
            assert int(invoke([out, '3'], work).stdout) == want
            counts['executions'] += 1
        counts['cachePairs'] += 1
    assert digests[0] == digests[1] != digests[2]
    return digests


def main():
    if not __debug__:
        raise SystemExit('Run with Python assertions enabled')
    counts, reports = Counter(), {}
    with TemporaryDirectory(dir=root/'build', prefix='f32-abi-') as tmp:
        work = Path(tmp)
        for target in HOSTS:
            reports[target] = contracts(work, target, counts)
            reports[target]['cache'] = cache(work, target, counts)
        boundaries(work, counts)
    # One decision per CLI request, type/device pair or cache comparison.
    # File preservation, absent outputs and execution are subchecks.
    decisions = ('accepted', 'S324', 'S350', 'typePairs', 'devicePairs', 'cachePairs')
    passed = sum(counts[key] for key in decisions)
    print(json.dumps(dict(host=host, passed=passed, counts=counts, evidence=reports)))


if __name__ == '__main__':
    main()
