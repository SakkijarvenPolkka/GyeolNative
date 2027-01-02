"""Issue a private certificate-capable Gyeol toolchain for one reviewed policy.

This installation step is outside ordinary compilation. Obtain the approved
policy digest independently. Keep the resulting directory outside the project
and read-only to project authors. Never run an installer from an untrusted
project to verify that project's own receipt.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
HOST = 'windows-x64' if os.name == 'nt' else 'linux-x64'
PLATFORMS = {
    'windows-x64': ('gyeol.exe', 'gyeol-verify.exe', 'gyeol-cert.exe', 'windows.gy'),
    'linux-x64': ('gyeol-linux-x64', 'gyeol-verify', 'gyeol-cert', 'linux.gy'),
}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def fingerprint(value: str) -> str:
    if not re.fullmatch('[0-9a-f]{64}', value):
        raise ValueError('Expected a full lowercase SHA-256 value.')
    return value


def compile_native(compiler: Path, target: str, output: Path, sources: list[Path]) -> None:
    cmd = 'build' if len(sources) == 1 else 'build-many'
    args = [compiler, 'dev', cmd, '--target', target, '-o', output, *sources]
    result = subprocess.run(args, cwd=ROOT, capture_output=True, timeout=300)
    if result.returncode:
        raise RuntimeError((result.stdout + result.stderr).decode('utf-8', 'replace'))
    status = json.loads(result.stdout)
    if status.get('ok') is not True or status.get('certified') is not False:
        raise RuntimeError('The bootstrap compiler must explicitly report development mode.')
    output.chmod(0o755)


def issue(compiler: Path, target: str, output: Path, policy: Path, approval: str,
          challenge: str | None = None, target_compiler: Path | None = None) -> dict:
    compiler, output, policy = compiler.resolve(), output.resolve(), policy.resolve()
    if digest(policy) != fingerprint(approval):
        raise ValueError('The supplied policy does not match the independently approved digest.')
    if challenge is not None:
        fingerprint(challenge)
    if target_compiler is None:
        if target != HOST:
            raise ValueError('Cross-installation requires a separately rebuilt --target-compiler.')
        target_compiler = compiler
    cc_name, verifier_name, service_name, binding = PLATFORMS[target]
    output.mkdir(parents=True, exist_ok=False)
    cc = output / cc_name
    verifier = output / verifier_name
    service = output / service_name
    shutil.copyfile(target_compiler, cc)
    cc.chmod(0o755)
    verifier_source = ROOT / 'verify_scalar.gy'
    compile_native(compiler, target, verifier, [verifier_source])
    # Freeze both tools before drawing the out-of-sample challenge. Repetition
    # with --challenge is a deterministic replay, not a fresh holdout.
    cc_hash, verifier_hash = digest(cc), digest(verifier)
    nonce = challenge or secrets.token_hex(32)
    with tempfile.TemporaryDirectory(prefix='issuer-', dir=output) as scratch:
        work = Path(scratch)
        issuer = work / 'issuer.gy'
        sha = work / 'sha.gy'
        src = verifier_source.read_text('utf-8')
        sha.write_bytes(src[src.index('fn hexadecimal('):src.index('// A flat, pre-order')].encode())
        identity = {
            'approved_policy': approval, 'compiler_hash': cc_hash,
            'verifier_hash': verifier_hash, 'challenge': nonce,
        }
        declarations = [f'fn {k}()->str {{ return "{v}"; }}' for k, v in identity.items()]
        declarations += [f'fn {k}_size()->i64 {{ return {v.stat().st_size}; }}'
                         for k, v in [('compiler', cc), ('verifier', verifier)]]
        issuer.write_bytes(('\n'.join(declarations) + '\n').encode())
        compile_native(compiler, target, service, [
            ROOT / 'cert' / 'driver.gy', issuer, sha, ROOT / 'cert' / binding,
        ])
    if digest(cc) != cc_hash or digest(verifier) != verifier_hash or digest(policy) != approval:
        raise RuntimeError('Installation inputs changed during issuance. Discard the incomplete installation.')
    result = {
        'schema': 'gyeol.installation', 'version': 1, 'target': target,
        'policySha256': approval, 'challenge': nonce,
        'sha256': {p.name: digest(p) for p in (cc, verifier, service)},
    }
    (output / 'installation.json').write_bytes((json.dumps(result, indent=2, sort_keys=True) + '\n').encode())
    return result


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--compiler', required=True, type=Path)
    cli.add_argument('--target', choices=PLATFORMS, default=HOST)
    cli.add_argument('--target-compiler', type=Path)
    cli.add_argument('--policy', required=True, type=Path)
    cli.add_argument('--approve-sha256', required=True, help='Obtain this value from the independent policy reviewer.')
    cli.add_argument('--challenge', help='For reproducible replay only. Omit for a new holdout.')
    cli.add_argument('--out', required=True, type=Path)
    args = cli.parse_args()
    print(json.dumps(issue(args.compiler, args.target, args.out, args.policy,
                           args.approve_sha256, args.challenge, args.target_compiler), sort_keys=True))


if __name__ == '__main__':
    main()
