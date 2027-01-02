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
import sys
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


class PolicyRejected(ValueError):
    def __init__(self, decision: dict):
        self.decision = decision
        super().__init__(f"Policy rejected by gyeol-verify ({decision['reason']}).")


def policy_bytes(path: Path) -> bytes:
    # Match the broker's I/O bound. The verifier also enforces PROJECT_BYTES.
    limit = 64 * 1024
    if not path.is_file():
        raise ValueError('Expected a regular policy file.')
    with path.open('rb') as policy:
        raw = policy.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('Project policy exceeds 64 KiB.')
    return raw


def admit(verifier: Path, target: str, raw: bytes, approval: str) -> None:
    result = subprocess.run([verifier, '--project-policy', target], cwd=verifier.parent,
                            input=raw, capture_output=True, timeout=300)
    expected = f'gyeol.project-policy/1 {target} {approval}'.encode('ascii')
    if not result.stderr:
        if result.returncode == 0 and result.stdout in (expected + b'\n', expected + b'\r\n'):
            return
        if result.returncode in (1, 2):
            decision = json.loads(result.stdout)
            if (isinstance(decision, dict) and decision.get('ok') is False
                    and isinstance(decision.get('reason'), str)):
                raise PolicyRejected(decision)
    raise RuntimeError('Missing or mismatched independent policy decision.')


def compile_native(compiler: Path, target: str, output: Path, sources: list[Path]) -> None:
    cmd = 'build' if len(sources) == 1 else 'build-many'
    args = [compiler, 'dev', cmd, '--target', target, '-o', output, *sources]
    result = subprocess.run(args, cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, timeout=300)
    if result.returncode or result.stderr:
        raise RuntimeError((result.stdout + result.stderr).decode('utf-8', 'replace'))
    status = json.loads(result.stdout)
    if (status.get('ok') is not True or status.get('certified') is not False
            or status.get('mode') != 'development'):
        raise RuntimeError('The bootstrap compiler must explicitly report development mode.')
    output.chmod(0o755)


def issue(compiler: Path, target: str, output: Path, policy: Path, approval: str,
          challenge: str | None = None, target_compiler: Path | None = None) -> dict:
    compiler, policy = compiler.resolve(strict=True), policy.resolve(strict=True)
    output = output.absolute()
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    raw = policy_bytes(policy)
    if hashlib.sha256(raw).hexdigest() != fingerprint(approval):
        raise PolicyRejected(dict(ok=False, certified=False, reason='policy_unapproved',
                                  message='The policy does not match the independently approved digest.'))
    if challenge is not None:
        fingerprint(challenge)
    if target_compiler is None:
        if target != HOST:
            raise ValueError('Cross-installation requires a separately rebuilt --target-compiler.')
        target_compiler = compiler
    cc_name, verifier_name, service_name, binding = PLATFORMS[target]
    target_compiler = target_compiler.resolve(strict=True)
    verifier_source = ROOT / 'verify_scalar.gy'
    driver = ROOT / 'cert' / 'driver.gy'
    sha = ROOT / 'cert' / 'sha256.gy'
    paths = ROOT / 'cert' / 'paths.gy'
    adapter = ROOT / 'cert' / binding
    inputs = {path: digest(path) for path in
              {compiler, target_compiler, verifier_source, driver, paths, sha, adapter}}
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='issuer-', dir=output.parent) as scratch:
        work = Path(scratch)
        # Run only a native verifier. Cross-issuance checks the requested
        # target with the same source before building any foreign tools.
        native = work / PLATFORMS[HOST][1]
        compile_native(compiler, HOST, native, [verifier_source])
        checked = digest(native)
        admit(native, target, raw, approval)
        # Informational metadata only. The native verifier decided admission.
        policy_info = json.loads(raw)
        if digest(native) != checked:
            raise RuntimeError('The verifier changed during policy admission.')
        cc, verifier, service = (work / name for name in (cc_name, verifier_name, service_name))
        if target != HOST:
            compile_native(compiler, target, verifier, [verifier_source])
        shutil.copyfile(target_compiler, cc)
        cc.chmod(0o755)
        # Freeze both tools before drawing the holdout. --challenge replays it.
        cc_hash = digest(cc)
        verifier_hash = checked if target == HOST else digest(verifier)
        nonce = challenge or secrets.token_hex(32)
        issuer = work / 'issuer.gy'
        identity = {
            'approved_policy': approval, 'compiler_hash': cc_hash,
            'verifier_hash': verifier_hash, 'challenge': nonce,
        }
        declarations = [f'fn {k}()->str {{ return "{v}"; }}' for k, v in identity.items()]
        declarations += [f'fn {k}_size()->i64 {{ return {v.stat().st_size}; }}'
                         for k, v in [('compiler', cc), ('verifier', verifier)]]
        issuer.write_bytes(('\n'.join(declarations) + '\n').encode())
        compile_native(compiler, target, service, [driver, paths, issuer, sha, adapter])
        if (cc_hash != inputs[target_compiler] or digest(cc) != cc_hash
                or digest(verifier) != verifier_hash or policy_bytes(policy) != raw
                or any(digest(path) != pin for path, pin in inputs.items())):
            raise RuntimeError('Installation inputs changed during issuance.')
        result = {
            'schema': 'gyeol.installation', 'version': 1, 'target': target,
            'policySha256': approval, 'challenge': nonce,
            'policyVersion': policy_info['version'], 'policyProfile': policy_info['profile'],
            'dependencyModel': 'named-policy' if policy_info['version'] == 2 else 'legacy-unique-numeric',
            'sha256': {cc.name: cc_hash, verifier.name: verifier_hash, service.name: digest(service)},
        }
        record = work / 'installation.json'
        record.write_bytes((json.dumps(result, indent=2, sort_keys=True) + '\n').encode())
        # mkdir is exclusive even when two issuers race. The manifest is last.
        output.mkdir(mode=0o700)
        published = []
        try:
            for file in (cc, verifier, service, record):
                published.append(file.rename(output / file.name))
        except OSError:
            for file in reversed(published):
                file.unlink()
            output.rmdir()
            raise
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
    try:
        info = issue(args.compiler, args.target, args.out, args.policy,
                     args.approve_sha256, args.challenge, args.target_compiler)
    except PolicyRejected as error:
        print(json.dumps(dict(ok=False, certified=False, reason='policy_rejected', cause=error.decision)))
        raise SystemExit(2) from None
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        # Keep the machine-readable refusal on stdout. Report system I/O
        # failures separately so a damaged installation identifies the path
        # even when a caller redirects the issuer receipt.
        if isinstance(error, OSError):
            print('gyeol issuer:', error, file=sys.stderr)
        print(json.dumps(dict(ok=False, certified=False, reason='issuance_failed', diagnostic=str(error))))
        raise SystemExit(2) from None
    print(json.dumps(info, sort_keys=True))


if __name__ == '__main__':
    main()
