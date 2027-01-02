"""Verify both diagnostic streams for missing issuance inputs, using a disposable copy."""
from argparse import ArgumentParser
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

NATIVE = Path(__file__).resolve().parents[1]
POLICY = NATIVE / 'examples/certified-bill/gyeol.policy.json'
APPROVAL = 'cb15d7906581421d99e7d29471679c789c05b869b88f09bbb309cd5f63c0037b'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def inventory(folder):
    return {p.relative_to(folder).as_posix(): digest(p) if p.is_file() else None
            for p in folder.rglob('*')}


def exercise(work, compiler):
    assert digest(POLICY) == APPROVAL
    host = 'windows' if os.name == 'nt' else 'linux'
    units = ['verify_scalar.gy', 'cert/driver.gy', 'cert/paths.gy', 'cert/sha256.gy', 'cert/'+host+'.gy']
    original = {p: digest(p) for p in (POLICY, compiler)}
    for label in ['bootstrap/certify.py', *units]:
        src = NATIVE / label
        original[src] = digest(src)
        target = work / label
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(src, target)
    output = work / 'issued'
    cmd = [sys.executable, '-IBS', 'bootstrap/certify.py', '--compiler', compiler,
           '--policy', POLICY, '--approve-sha256', APPROVAL, '--out', output]
    rows = []
    def rejected(label):
        before = inventory(work)
        child = subprocess.run(cmd, cwd=work, stdin=subprocess.DEVNULL,
                               capture_output=True, timeout=60)
        assert child.returncode == 2 and inventory(work) == before
        assert len(child.stdout.splitlines()) == 1
        reply = json.loads(child.stdout)
        assert reply['ok'] is False and reply['certified'] is False
        assert reply['reason'] == 'issuance_failed' and 'cause' not in reply
        assert label in reply['diagnostic'] and label.encode('ascii') in child.stderr
        assert b'Traceback' not in child.stderr
        rows.append(label)
    for label in units:
        path = work / label
        held = path.with_suffix('.held')
        path.rename(held)
        try:
            rejected(path.name)
            assert not output.exists()
        finally:
            held.rename(path)
    output.mkdir()
    (output/'existing').write_bytes(b'unchanged')
    rejected(output.name)
    assert all(digest(k) == v for k,v in original.items())
    return dict(ok=True, host=host+'-x64', missing=units, preserved=True, refused=len(rows))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Assertions required')
    cli = ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument('--compiler', required=True, type=Path)
    args = cli.parse_args()
    with TemporaryDirectory(prefix='issuer-inputs-') as tmp:
        print(json.dumps(exercise(Path(tmp), args.compiler.resolve(strict=True)), sort_keys=True))
