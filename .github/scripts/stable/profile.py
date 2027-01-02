"""Cross-check the original 146-command profile via the public development CLI and replay actual exported code on both targets."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import subprocess
import sys


TARGETS = ('windows-x64', 'linux-x64')
HOST = TARGETS[0] if sys.platform == 'win32' else TARGETS[1]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def checked(directory, tool, *args, expected=0):
    env = {'PATH': ''}
    if sys.platform == 'win32':
        env.update({k: os.environ[k] for k in ('SystemRoot', 'windir') if k in os.environ})
    result = subprocess.run([tool, *args], cwd=directory, env=env, input=b'',
                            capture_output=True, timeout=90)
    if result.returncode != expected or result.stderr:
        raise ValueError((tool.name, args, result.returncode, result.stderr[:240], result.stdout[:240]))
    return json.loads(result.stdout)


def cases(native):
    def unit(ty, body, formula='x0', *, prefix='', limit='max_bytes:256 max_literals:8'):
        machine = '@machine_contract {target:x86_64 ' + limit + '}\n' if limit else ''
        return (prefix + '\n@spec {range0:0 3 result:' + formula + '}\n' + machine +
                'fn score(x:' + ty + ')->' + ty + '{' + body + '}\nfn main()->i64{return 0;}\n')

    yield 'int', unit('i64', 'return x+1;', 'add(x0,1)'), None
    yield 'bytesOnly', unit('i64', 'return x+1;', 'add(x0,1)', limit='max_bytes:256'), None
    yield 'badint', unit('i64', 'return x+1;'), 'S324'
    yield 'lookup', unit('i64', 'return lookup[x];', prefix='const lookup=[0,1,2,3];'), 'S350'
    yield 'cycle', unit('i64', 'return score(x);'), 'S350'
    yield 'unbounded', unit('i64', 'var i=x;while i>0 {i=i+1;}return i;', limit=''), 'S359'
    yield 'dynamic', unit('i64', 'return x<<x;', limit=''), 'S350'
    yield 'fp32', unit('f32', 'return x;'), None
    yield 'fp64', unit('f64', 'return x;'), None
    yield 'finite', unit('i64', 'if x==0 {return 0;}return 1+score(x-1);', limit=''), None
    for name, file in [('mutual', 'scalar_real_cycle'), ('mixed', 'scalar_mixed'), ('six', 'scalar_six')]:
        yield name, (native / 'examples' / (file + '.gy')).read_text('utf8'), None


def trial(compiler, verifier, folder, name, text, code, target):
    folder.mkdir()
    source = folder / 'sample.gy'
    source.write_bytes(text.encode())
    record = dict(case=name, target=target, source=digest(source), commands=[])
    commands = record['commands']
    binary = 'sample.exe' if target == 'windows-x64' else 'sample.elf'
    for verb, output in [('check', None), ('build', binary), ('object', 'unit.obj'),
                         ('header', 'unit.h'), ('proof', 'unit.json')]:
        tail = ['-o', output] if output else ['--json']
        result = checked(folder, compiler, 'dev', verb, source.name, '--target', target, *tail, expected=int(bool(code)))
        if not code and (result.get('certified') is not False or result.get('mode') != 'development'):
            raise ValueError(('not an explicit development result', target, name, verb, result))
        if result.get('certified') is True or (output and (folder/(output + '.gyeol.json')).exists()):
            raise ValueError(('unexpected project credential',target,name,verb,result))
        row = dict(verb=verb, ok=result['ok'], decision=result)
        if code:
            if result['ok'] is not False or result['code'] != code or (output and (folder / output).exists()):
                raise ValueError((target, name, verb, result))
            row.update(code=code, artifact=False)
        else:
            if result['ok'] is not True:
                raise ValueError((target, name, verb, result))
            if output:
                row.update(sha256=digest(folder / output), bytes=(folder / output).stat().st_size)
        commands.append(row)
    if code:
        return record
    proof = folder / 'unit.json'
    exports = json.loads(proof.read_bytes())['exports']
    image, obj = (folder / binary).read_bytes(), (folder / 'unit.obj').read_bytes()
    if not exports:
        raise ValueError('missing exports')
    for entry in exports:
        data = bytes.fromhex(entry['hex'])
        offset = entry['offset']
        if not data or offset < 0 or data != obj[offset:offset + len(data)] or data not in image:
            raise ValueError((target, name, 'export bytes disagree'))
    unsupported = name == 'bytesOnly'
    result = checked(folder, verifier, proof.name, '--object', 'unit.obj', expected=2 if unsupported else 0)
    if unsupported:
        if result['ok'] is not False or result['reason'] != 'unsupported_profile':
            raise ValueError((target, name, result))
    elif not (result['ok'] is True and result['objectCompared'] is True and result['proofSha256'] == digest(proof)):
        raise ValueError((target, name, result))
    commands.append(dict(verb='verify', ok=result['ok'], reason=result.get('reason'), exports=len(exports)))
    return record


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--native', type=Path, default=Path.cwd())
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    native = args.native.resolve(strict=True)
    build = native / 'build'
    cc = build / ('gyeol.exe' if HOST == 'windows-x64' else 'gyeol-linux-x64')
    verifier_name = 'gyeol-verify.exe' if HOST == 'windows-x64' else 'gyeol-verify'
    rows = []
    with TemporaryDirectory(dir=build, prefix='cli-profile-') as directory:
        tmp = Path(directory)
        portable = build / 'portable'
        verifier = tmp / 'installed' / verifier_name
        verifier.parent.mkdir()
        if digest(cc) != digest(portable / cc.name):
            raise ValueError('compiler differs from portable copy')
        identity = checked(native,cc,'dev','build','verify_scalar.gy','-o',verifier)
        if identity != {'ok':True, 'certified':False, 'mode':'development'}:
            raise ValueError(identity)
        tools = {k: digest(portable / k) for k in ('gyeol.exe', 'gyeol-linux-x64', 'gyeol-seed.exe',
                                                'gyeol-seed-linux-x64', 'gyeol-history.exe')}
        for target in TARGETS:
            for kind in ('verify', 'recheck'):
                label = 'gyeol-' + kind + ('.exe' if target == 'windows-x64' else '')
                tool = tmp / label
                if checked(native, cc, 'dev', 'build', kind + '_scalar.gy', '-o', tool, '--target', target) != {'ok': True, 'certified':False, 'mode':'development'}:
                    raise ValueError(label)
                tools[label] = digest(tool)
            for name, text, code in cases(native):
                rows.append(trial(cc, verifier, tmp / (target + '-' + name), name, text, code, target))
        if digest(verifier) != tools[verifier.name]:
            raise ValueError('installed verifier differs from fresh build')
    result = dict(host=HOST, sha=os.environ.get('GITHUB_SHA'), products=tools, cases=rows,
                  commands=sum(len(r['commands']) for r in rows), ok=True)
    if result['commands'] != 146 or len(rows)!=26:
        raise ValueError('incomplete historical profile')
    with args.report.open('x', encoding='utf8') as out:
        json.dump(result, out, indent=2, sort_keys=True)
    print(json.dumps(dict(host=HOST, commands=result['commands'], products=len(tools), ok=True)))


if __name__ == '__main__':
    main()
