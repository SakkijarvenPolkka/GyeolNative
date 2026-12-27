"""Compare small @spec programs against a separate P37 compiler, byte for byte.

Run from native with --reference PATH --compiler PATH --out NEW.
This integration test requires two native CLIs. No reference hash is updated.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root

targets = ('windows-x64', 'linux-x64')


def digest(data):
    return sha256(data).hexdigest()


def cli(compiler, args, work, code=0):
    result = invoke([compiler, *args], work, code, timeout=120)
    status = json.loads(result.stdout)
    assert status['ok'] == (code == 0), (args, status)
    return result.stdout


def examples():
    read = lambda name: (root / 'examples' / (name + '.gy')).read_text('ascii')
    yield 'affine', read('affine'), 'affine', [], 41
    yield 'poly', read('polynomial'), 'blend_sum', [], 32640
    yield 'signed', read('clamp_offset'), 'clamp_offset', ['4294967280'], 2**32
    yield 'pcm', read('pcm_double') + """
fn main()->i64 {
    let data:[]mut u8 = bytes(18);
    data[0]=0; data[1]=64;
    data[16]=0; data[17]=128;
    assert(pcm_double(data,18)==0);
    assert(data[1]==127);
    assert(data[16]==0);
    return data[0]+data[17];
}
""", 'pcm_double', [], 383
    yield 'rgba', read('premultiply_rgba8_asm') + """
fn main()->i64 {
    let data:[]mut u8 = bytes(4);
    data[0]=255; data[1]=0; data[2]=0; data[3]=128;
    assert(premultiply_rgba8(data,4)==0);
    assert(data[3]==128);
    return data[0];
}
""", 'premultiply_rgba8', [], 128


def collect(compiler, work, source, symbol, target, arguments, expected):
    """Keep the raw status and all artifacts. Validate the code independently."""
    work.mkdir()
    suffix = ['--target', target]
    files = {}
    for name, args in [
        ('check', ['check', source, '--json', *suffix]),
        ('export', ['check', '--export', source, '--json', *suffix]),
        ('inspect', ['inspect', source, '--symbols', '--json', *suffix]),
        ('query', ['query', source, '--function', symbol]),
    ]:
        files[name] = cli(compiler, args, work)
    for verb, ext in [('proof', 'json'), ('header', 'h'), ('object', 'o'),
                      ('build', 'exe' if target == 'windows-x64' else 'elf')]:
        path = work / ('app.' + ext)
        reply = cli(compiler, [verb, source, '-o', path, *suffix], work)
        assert path.is_file() and json.loads(reply) == {'ok': True}, (verb, reply)
        files[verb + '-status'] = reply
        files[verb] = path.read_bytes()
        if verb == 'build' and target == host:
            answer = invoke([path, *arguments], work).stdout
            assert answer.strip() == str(expected).encode('ascii'), (symbol, answer, expected)
            files['run'] = answer
    entry, = [r for r in json.loads(files['proof'])['exports'] if r['symbol'] == symbol]
    code = bytes.fromhex(entry['hex'])
    start = entry['offset']
    assert code and files['object'][start:start + len(code)] == code
    assert entry['linkSymbol'].encode('ascii') in files['header']
    inspect, = [r for r in json.loads(files['inspect'])['functions'] if r['name'] == symbol]
    leaf = inspect['machine']['leaf']
    assert files['build'][leaf['start']:leaf['end']] == code, (symbol, target, leaf)
    methods = [entry['arithmetic'], inspect['machine']['proof']['arithmetic'],
               json.loads(files['query'])['symbol']['machine']['proof']['arithmetic']]
    # A byte comparison cannot establish that an old label was truthful.
    for key, raw in files.items():
        if key not in ('proof', 'object', 'header', 'build'):
            (work / (key + '.txt')).write_bytes(raw)
    return files, methods


def rejected(compiler, source, work, target):
    work.mkdir()
    results = {}
    for mode in ('check', 'build', 'object', 'header', 'proof'):
        path = work / (mode + ('.exe' if target == 'windows-x64' else '.elf'))
        args = [mode, source, *(['--json'] if mode == 'check' else ['-o', path]),
                '--target', target]
        raw = cli(compiler, args, work, 1)
        status = json.loads(raw)
        assert not path.exists() and status['code'] == 'S324', status
        error = status['contractFailure']
        assert (error['reason'], error['inputs'], error['expected'], error['actual']) == (
            'spec_mismatch', [1, 0, 1], 255, 257), status
        (work / (mode + '-failure.json')).write_bytes(raw)
        results[mode] = raw
    return results

def compare(reference, compiler, out):
    out.mkdir()
    paths = {'reference': reference, 'candidate': compiler}
    hashes = {name: digest(p.read_bytes()) for name, p in paths.items()}
    records, differences, warnings = {}, [], []
    inputs = list(examples())
    bad = (root / 'examples/polynomial.gy').read_text('ascii').replace('(b-a)', '(b+a)')
    inputs.append(('wrong', bad, 'blend_sum', [], None))
    for name, text, symbol, args, value in inputs:
        folder = out / name
        folder.mkdir()
        file = folder / 'source.gy'
        file.write_bytes(text.encode('utf8'))
        for target in targets:
            case = name + '-' + target
            run = {}
            for label, exe in paths.items():
                work = folder / (label + '-' + target)
                if value is None:
                    run[label] = rejected(exe, file, work, target)
                else:
                    run[label], methods = collect(exe, work, file, symbol, target, args, value)
                    if len(set(methods)) > 1:
                        warnings.append(dict(case=case, compiler=label, proof=methods[0],
                                             inspect=methods[1], query=methods[2]))
            left, right = run['reference'], run['candidate']
            assert set(left) == set(right)
            records[case] = {k: [digest(left[k]), digest(right[k])] for k in left}
            for key in left:
                if left[key] != right[key]:
                    differences.append([case, key])
    assert hashes == {name: digest(p.read_bytes()) for name, p in paths.items()}
    report = dict(host=host, compilers=hashes, byteIdentical=not differences,
                  byteDifferences=differences, methodDisagreements=warnings, artifacts=records)
    (out / 'report.json').write_bytes((json.dumps(report, indent=2) + '\n').encode())
    print(json.dumps(dict(byteIdentical=not differences, byteDifferences=differences,
                          methodDisagreements=warnings, report=str(out / 'report.json'))))
    return int(bool(differences))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', required=True, type=Path)
    parser.add_argument('--compiler', default=cc, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    sys.exit(compare(args.reference.resolve(strict=True), args.compiler.resolve(strict=True),
                     args.out.resolve()))
