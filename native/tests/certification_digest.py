"""Test the issuer's raw-byte interface with a separate SHA-256 oracle.

Pass a reviewed policy and its independently supplied approval. All output
goes into a fresh temporary directory. No production module is imported.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
from subprocess import run
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
CLIENT = """fn main(path:str)->unit {
    let data=read_bytes(path);
    let n=array_len(data);
    print(file_digest(data));
    if n>=2 { print(file_digest(byte_slice(data,1,n-1))); }
}
"""


def require(condition, detail):
    if not condition:
        raise AssertionError(detail)


def invoke(root, args):
    job = run(args, cwd=root, capture_output=True, timeout=180)
    require(job.returncode == 0 and not job.stderr, (job.returncode, job.stdout, job.stderr))
    return job.stdout


def digest_cases(work, compiler):
    client = work / 'client.gy'
    client.write_bytes(CLIENT.encode('ascii'))
    exe = work / ('client.exe' if os.name == 'nt' else 'client')
    response = invoke(work, [compiler, 'dev', 'build-many', '-o', exe,
                             client, ROOT / 'cert/sha256.gy'])
    status = json.loads(response)
    require(status['ok'] is True and status['certified'] is False and
            status['mode'] == 'development', status)
    # Cover both sides of the SHA-256 length trailer and block boundaries.
    block = sha256().block_size
    lengths = {0, 1, 2}
    for end in (block, 2*block):
        for delta in (-1, 0, 1):
            lengths.update((end + delta, end - 8 + delta))
    corpus = [bytes(i % 256 for i in range(n)) for n in sorted(lengths)]
    corpus += [bytes(range(256)), b'a\0b', '결'.encode(), b'abc', b'abc\n', b'abc\r\n']
    inputs = work / 'raw.bin'
    comparisons = 0
    for raw in corpus:
        inputs.write_bytes(raw)
        lines = invoke(work, [exe, inputs.name]).splitlines()
        views = [raw]
        if len(raw) >= 2:
            views.append(raw[1:-1])
        expected = [sha256(part).hexdigest().encode('ascii') for part in views]
        require(lines == expected and inputs.read_bytes() == raw, (len(raw), lines, expected))
        comparisons += len(views)
    return comparisons, exe


def cross_check(work, compiler, client, checker):
    # The single-source verifier and issuer unit must agree with an external
    # oracle on actual proof and object bytes, including the JSON line ending.
    (work / 'math.gy').write_bytes(
        b'@spec { range0: -2 2 result: mul(x0,x0) }\n'
        b'fn square(x:i64)->i64 { return x*x; }\n')
    files = {'proof': 'math.json', 'object': 'math.o'}
    for verb, name in files.items():
        state = json.loads(invoke(work, [compiler, 'dev', verb, 'math.gy', '-o', name]))
        require(state['ok'] is True and state['certified'] is False, state)
    replay = json.loads(invoke(work, [checker, files['proof'], '--object', files['object']]))
    require(replay['ok'] is True and replay['objectCompared'] is True, replay)
    for kind, name in files.items():
        expected = sha256((work / name).read_bytes()).hexdigest()
        got = invoke(work, [client, name]).splitlines()[0].decode('ascii')
        require(replay[kind + 'Sha256'] == got == expected, name)
    return len(files)


def issuer_cases(work, compiler, policy, approval):
    tree = work / 'native'
    (tree / 'bootstrap').mkdir(parents=True)
    shutil.copyfile(ROOT / 'bootstrap/certify.py', tree / 'bootstrap/certify.py')
    shutil.copytree(ROOT / 'cert', tree / 'cert')
    # Remove prose from *all* full-line comments. Never match a marker phrase.
    lines = (ROOT / 'verify_scalar.gy').read_bytes().splitlines(keepends=True)
    revised = b''.join(b'\n' if line.lstrip().startswith(b'//') else
                       line.replace(b'fn ', b'fn  ', 1) if line.startswith(b'fn ') else line
                       for line in lines)
    (tree / 'verify_scalar.gy').write_bytes(revised)
    command = [sys.executable, '-I', '-B', '-S', 'bootstrap/certify.py',
               '--compiler', compiler, '--policy', policy, '--approve-sha256', approval, '--out']
    unit = tree / 'cert/sha256.gy'
    unit.rename(work / unit.name)
    absent = work / 'missing'
    job = run([*command, absent], cwd=tree, capture_output=True, timeout=180)
    require(job.returncode != 0 and not absent.exists() and unit.name.encode() in job.stderr,
            (job.returncode, job.stdout, job.stderr))
    (work / unit.name).rename(unit)
    installed = work / 'installed'
    receipt = json.loads(invoke(tree, [*command, installed]))
    require(receipt == json.loads((installed / 'installation.json').read_bytes()), 'installation record')
    require(receipt['policySha256'] == approval == sha256(policy.read_bytes()).hexdigest(), 'policy')
    binaries = {p.name: sha256(p.read_bytes()).hexdigest()
                for p in installed.iterdir() if p.name != 'installation.json'}
    names = ('gyeol.exe', 'gyeol-cert.exe', 'gyeol-verify.exe') if os.name == 'nt' else (
        'gyeol-linux-x64', 'gyeol-cert', 'gyeol-verify')
    require(set(binaries) == set(names) and binaries == receipt['sha256'], 'installation hashes')
    require(binaries[names[0]] == sha256(compiler.read_bytes()).hexdigest(), 'compiler identity')
    return installed / names[2]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--compiler', type=Path, required=True)
    cli.add_argument('--policy', type=Path, required=True)
    cli.add_argument('--approve-sha256', required=True)
    args = cli.parse_args()
    compiler = args.compiler.resolve(strict=True)
    policy = args.policy.resolve(strict=True)
    with TemporaryDirectory(prefix='issuer-digest-') as folder:
        work = Path(folder)
        comparisons, client = digest_cases(work, compiler)
        checker = issuer_cases(work, compiler, policy, args.approve_sha256)
        artifacts = cross_check(work, compiler, client, checker)
    print(json.dumps(dict(ok=True, digestComparisons=comparisons, artifactComparisons=artifacts,
                          missingUnitRefused=True, commentIndependentIssue=True)))


if __name__ == '__main__':
    main()
