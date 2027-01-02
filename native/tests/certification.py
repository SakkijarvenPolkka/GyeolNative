"""Exercise installed project certification through the real CLI.

Run from native with --tools pointing at a trusted metered-bill installation
and --out pointing at a new private directory. No user program is accepted as
a test fixture. Only the checked-in test applications are executed.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bootstrap'))
from certify import HOST, PLATFORMS, compile_native, digest, issue

COMPILER, VERIFIER, BROKER, _ = PLATFORMS[HOST]
SUFFIX = '.exe' if os.name == 'nt' else ''
BILL = ROOT / 'examples/certified-bill'
EXPECTED_POLICY = 'cb15d7906581421d99e7d29471679c789c05b869b88f09bbb309cd5f63c0037b'
FAMILIES = ['original', 'alpha', 'result-binding', 'holdout-commutation-identity', 'holdout-input-aliases']


def project_refusal(reply, phase=None):
    assert reply['ok'] is False and reply['certified'] is False, reply
    assert reply['scope'] == 'closed-scalar-v1' and reply['reason'], reply
    if phase:
        assert reply['phase'] == phase and reply['message'], reply


def dump(path, data):
    path.write_bytes((json.dumps(data, indent=2, sort_keys=True) + '\n').encode())


def total(units, rebate):
    # Independent table of the cumulative charges for this utility plan.
    cents = 500
    for _ in range(units):
        cents += 17
    return cents - rebate


def flip(data, offset):
    assert 0 <= offset < len(data)
    return data[:offset] + bytes([data[offset] ^ 1]) + data[offset+1:]


def invoke(cwd, *cmd):
    begin = time.perf_counter_ns()
    p = subprocess.run(list(map(str, cmd)), input=b'', capture_output=True, cwd=cwd, timeout=180)
    return p, time.perf_counter_ns() - begin


def refusal_fixture(tools, info, before, box, rejection):
    # Model an already admitted hash without creating an installation
    # record or adding an unchecked issuance option to the product.
    assert rejection['reason'] == 'policy_rejected'
    assert rejection['cause']['reason'] in ('dependency_ambiguous', 'budget_unacceptable')
    cc, verifier = tools/COMPILER, tools/VERIFIER
    box.mkdir()
    for name in (COMPILER, VERIFIER):
        shutil.copy2(tools / name, box / name)
        assert digest(box / name) == info['sha256'][name]
    params = dict(approved_policy=before, compiler_hash=digest(cc),
                  verifier_hash=digest(verifier), challenge=info['challenge'])
    decl = [f'fn {k}()->str {{ return "{v}"; }}' for k, v in params.items()]
    decl.extend(f'fn {key}_size()->i64 {{ return {tool.stat().st_size}; }}'
                for key, tool in [('compiler', cc), ('verifier', verifier)])
    authority = box / 'authority.gy'
    authority.write_bytes(('\n'.join(decl)+'\n').encode())
    cert = ROOT / 'cert'
    compile_native(cc, HOST, box / BROKER,
                   [cert / 'driver.gy', cert / 'paths.gy', authority, cert / 'sha256.gy', cert / PLATFORMS[HOST][3]])
    assert not (box / 'installation.json').exists()
    return box / COMPILER


class Qualification:
    def __init__(self, tools, output):
        self.tools = tools
        self.output = output
        self.cc = tools / COMPILER
        self.verifier = tools / VERIFIER
        self.info = json.loads((tools / 'installation.json').read_bytes())
        assert self.info['policySha256'] == digest(BILL / 'gyeol.policy.json') == EXPECTED_POLICY
        assert self.info['target'] == HOST
        for filename in [COMPILER, VERIFIER, BROKER]:
            assert digest(tools / filename) == self.info['sha256'][filename]
        self.app = output / 'app'
        shutil.copytree(BILL, self.app)
        self.file = self.app / 'bill.gy'
        self.policy = self.app / 'gyeol.policy.json'
        self.source = self.file.read_text('utf-8')
        self.approved = self.policy.read_bytes()
        self.report = {'ok': False, 'host': HOST, 'installation': self.info, 'tests': [], 'timing': {}}
        self.names = set()

    def note(self, key, **fields):
        assert key not in self.names, key
        self.names.add(key)
        self.report['tests'].append(dict(name=key, **fields))

    def call(self, key, *args, reject=None, cwd=None, cc=None):
        here = cwd or self.app
        proc, elapsed = invoke(here, cc or self.cc, *args)
        detail = (key, proc.returncode, proc.stdout[:520], proc.stderr[:180])
        assert not proc.stderr, detail
        result = json.loads(proc.stdout)
        cause = result.get('cause', {})
        reason = cause.get('reason', cause.get('code', result.get('reason', result.get('code'))))
        if reject:
            accepted = [reject] if isinstance(reject, str) else reject
            assert proc.returncode in (1, 2) and result['ok'] is False and reason in accepted, detail
            assert result.get('certified', False) is False, detail
            # The host can refuse a missing broker before entering any project scope.
            if args[0] != 'dev' and result.get('reason') != 'certifier_unavailable':
                project_refusal(result)
                assert len(proc.stdout.splitlines()) == 1, detail
                phase = {'policy_rejected': 'plan', 'verification_rejected': 'audit'}.get(result['reason'])
                if phase:
                    project_refusal(cause, phase)
            if args[0] in ('build', 'header', 'proof', 'object', 'build-many') and '-o' in args and reason != 'output_exists':
                name = args[args.index('-o') + 1]
                assert not (here / name).exists() and not (here / (name + '.gyeol.json')).exists(), detail
        else:
            assert not proc.returncode and result['ok'], detail
            if args[0] == 'dev':
                assert result['certified'] is False and result['mode'] == 'development', detail
            else:
                assert len(proc.stdout.splitlines()) == 1, detail
                assert result['certified'] is True and result['scope'] == 'closed-scalar-v1', detail
                if '-o' in args:
                    name = args[args.index('-o') + 1]
                    assert digest(here / name) == result['artifactSha256'], detail
                    assert (here / (name + '.gyeol.json')).is_file(), detail
        assert not list(here.glob('gyeol-stage-*')), detail
        self.note(key, exit=proc.returncode, ns=elapsed, reason=reason, sha256=sha256(proc.stdout).hexdigest(),
                  decision=result)
        return result

    def run_app(self):
        name = 'bill' + SUFFIX
        image = self.app / name
        receipt = self.app / (name + '.gyeol.json')
        a = self.call('check', 'check', 'bill.gy', '--json')
        assert not image.exists() and not receipt.exists()
        b = self.call('cold', 'build', 'bill.gy', '-o', name, '--incremental', 'app.gic')
        c = self.call('warm', 'build', 'bill.gy', '-o', 'warm' + SUFFIX, '--incremental', 'app.gic')
        assert b['developmentEngine']['incremental']['cache'] == 'written'
        assert c['developmentEngine']['incremental']['cache'] == 'hit'
        assert a['imageSha256'] == b['imageSha256'] == c['imageSha256'] == digest(image)
        assert receipt.read_bytes() == (self.app / ('warm' + SUFFIX + '.gyeol.json')).read_bytes()
        self.call('independent-recheck', 'verify', 'bill.gy', '-o', name)
        raw = json.loads(receipt.read_bytes())
        assert raw['sourceSha256'] == digest(self.file) and raw['policy'] == json.loads(self.approved)
        assert raw['policySha256'] == EXPECTED_POLICY and raw['imageSha256'] == digest(image)
        assert raw['compilerSha256'] == digest(self.cc) and raw['verifierSha256'] == digest(self.verifier)
        assert raw['challenge'] == self.info['challenge'] and raw['requiresTrustedReplay']
        assert [r['family'] for r in raw['cases']] == FAMILIES
        assert len({r['loweredSha256'] for r in raw['cases']}) == len(FAMILIES)
        for row in raw['cases']:
            check = row['replay']
            assert check['scope'] == 'scalar-image' and check['leafOnly'] and check['objectCompared']
            assert check['referenceCompared'] and check['symbolsCompared'] and check['imageCompared']
            assert check['referenceSha256'] == check['imageSha256'] and check['target'] == HOST
            assert check['relocations']['leafCount'] == 0
            assert [s['symbol'] for s in check['linked']] == ['usage_charge', 'certified_entry']
            assert row['entry']['functions'] == 2 and row['entry']['policyEdges'] == 1
            assert row['entry']['guardedInputs'] == row['entry']['runtimeCalls'] == 2
        first = raw['cases'][0]
        assert first['replay']['imageSha256'] == raw['imageSha256']
        for verb, out, expected in [('proof', 'claims.json', first['replay']['proofSha256']),
                                    ('object', 'code.obj', first['replay']['objectSha256']),
                                    ('header', 'code.h', first['headerSha256'])]:
            response = self.call('export-' + verb, verb, 'bill.gy', '-o', out)
            assert response['artifactSha256'] == expected
            assert (self.app / (out + '.gyeol.json')).read_bytes() == receipt.read_bytes()
        proof, _ = invoke(self.app, self.verifier, 'claims.json', '--object', 'code.obj')
        assert not proof.returncode and json.loads(proof.stdout)['objectCompared'], (proof.stdout, proof.stderr)
        standalone = json.loads(proof.stdout)
        assert standalone['scope'] == 'scalar-arithmetic' and 'certified' not in standalone
        self.note('standalone-proof', result=standalone)
        rows = []
        for units in range(51):
            for rebate in range(8):
                p, _ = invoke(self.app, image, units, rebate)
                assert not p.returncode and not p.stderr and int(p.stdout) == total(units, rebate), (units, rebate, p)
                rows.append([units, rebate, int(p.stdout)])
        dump(self.output / 'metered-bill-results.json', rows)
        self.note('real-bill-domain', runs=len(rows), sha256=digest(self.output / 'metered-bill-results.json'))
        for i, args in enumerate([(-1, 0), (51, 1), (20, -1), (20, 8)]):
            p, _ = invoke(self.app, image, *args)
            assert p.returncode and not p.stdout.strip().isdigit(), (args, p)
            self.note('runtime-guard-' + str(i), exit=p.returncode, args=args,
                      error=(p.stderr + p.stdout).decode('utf8', 'replace')[:160])
        other = 'linux-x64' if HOST == 'windows-x64' else 'windows-x64'
        cross = 'cross' + ('.exe' if other == 'windows-x64' else '')
        self.call('cross-build', 'build', '--target', other, 'bill.gy', '-o', cross)
        self.call('cross-verify', 'verify', 'bill.gy', '--target', other, '-o', cross)
        self.report['artifacts'] = {HOST: digest(image), other: digest(self.app / cross)}
        self.report['cost'] = [dict(family=r['family'], **r['staticCost']) for r in raw['cases']]
        self.call('no-overwrite', 'build', 'bill.gy', '-o', name, reject='output_exists')
        assert digest(image) == b['imageSha256']
        print('app and exact replay', self.report['artifacts'], flush=True)

    def refusals(self):
        rejected = ('build', 'bill.gy', '-o', 'refused' + SUFFIX)
        snapshot = digest(self.app / 'app.gic')
        self.policy.rename(self.app / 'saved-policy')
        self.call('missing-policy', *rejected, reject='policy_missing')
        (self.app / 'saved-policy').rename(self.policy)
        self.policy.write_bytes(self.approved + b' ')
        self.call('policy-byte-change', *rejected, '--incremental', 'app.gic', reject='policy_unapproved')
        self.policy.write_bytes(self.approved)
        self.call('unknown-option', *rejected, '--strict', reject='unsupported_argument')
        self.call('duplicate-target', *rejected, '--target', HOST, '--target', HOST, reject='unsupported_argument')
        self.call('bare', *rejected, '--target', 'bare-x64', reject='unsupported_target')
        self.call('multi', 'build-many', '-o', 'refused', 'bill.gy', reject='unsupported_profile')
        self.call('path-traversal', 'check', '../app/bill.gy', reject='unsupported_argument')
        self.call('multi-check', 'check-many', 'bill.gy', reject='unsupported_profile')
        if os.name == 'nt':
            self.call('implicit-run', 'run', 'bill.gy', reject='unsupported_profile')
        original = self.source
        first_spec = next(s for s in original.splitlines() if s.startswith('@spec'))
        first_contract = next(s for s in original.splitlines() if s.startswith('@machine_contract'))
        call = 'usage_charge(units, rebate)'
        cases = [
            ('omit-spec', first_spec, '', 'declaration_missing'),
            ('omit-contract', first_contract, '', 'declaration_missing'),
            ('omit-nmh', 'nmh:data ', '', 'nmh_required'),
            ('omit-proof', 'proof:exhaustive ', '', 'declaration_missing'),
            ('false-formula', 'mul(x0,17)', 'mul(x0,18)', 'spec_mismatch'),
            ('wrong-code', 'UNIT_PRICES[1]', 'UNIT_PRICES[0]', 'spec_mismatch'),
            ('narrow', 'range0:0 50', 'range0:1 49', 'range_mismatch'),
            ('widen', 'range0:0 50', 'range0:-1 50', 'range_mismatch'),
            ('loosen', 'max_bytes:64', 'max_bytes:65536', 'budget_mismatch'),
            ('remove-resource', 'max_literals:3 ', '', 'declaration_missing'),
            ('other-physical-field', 'max_literals:3', 'max_stack:3', 'unsupported_profile'),
            ('table-mutation', '[11,17,23]', '[11,18,23]', 'constant_mismatch'),
            ('scalar-mutation', 'BASE_FEE = 500', 'BASE_FEE = 0', 'constant_mismatch'),
            ('dynamic-lookup', 'UNIT_PRICES[1]', 'UNIT_PRICES[rebate]', 'unsupported_profile'),
            ('unknown-table', 'UNIT_PRICES[1]', 'OTHER[1]', 'unsupported_profile'),
            ('floating', 'units:i64', 'units:f64', 'unsupported_profile'),
            ('untrusted-proof', 'proof:exhaustive', 'proof:auto', 'unsupported_profile'),
            ('indirect', call, 'callback(units, rebate)', 'unsupported_call'),
            ('recursive', call, 'main(units, rebate)', 'unsupported_call'),
            ('shuffle', call, 'usage_charge(rebate, units)', 'coverage_mismatch'),
            ('masked-leaf', call, call + ' * 0 + units * 17 - rebate', 'inactive_call'),
            ('unreachable-leaf', call, 'units * 17 - rebate', 'dead_evidence'),
            ('discard', 'return ' + call, 'let dummy=' + call + '; return units*17-rebate', 'dead_evidence'),
            ('extra-source', 'BASE_FEE;\n}', 'BASE_FEE;\n}\nfn hidden(x:i64)->i64{return x;}', 'coverage_mismatch'),
            ('unknown-effect', 'let energy', 'print(units); let energy', 'unsupported_profile'),
            ('syntactic-truncation', 'return energy - rebate;', 'return energy - ;', 'unsupported_profile'),
        ]
        for label, before, after, error in cases:
            assert before in original
            self.file.write_bytes(original.replace(before, after, 1).encode())
            result = self.call(label, *rejected, '--incremental', 'app.gic', reject=error)
            if label == 'wrong-code':
                c = result['cause']
                assert c['expected'] != c['actual'] and len(c['inputs']) == 2
            if label in ('loosen', 'narrow', 'wrong-code'):
                cold = self.call(label + '-uncached', *rejected, reject=error)
                assert cold == result
        bare = original[:original.rindex('@spec')] + original[original.rindex('fn main'):]
        self.file.write_bytes(bare.encode())
        self.call('uncovered-main', *rejected, reject='declaration_missing')
        self.file.write_bytes(original.encode())
        assert digest(self.app / 'app.gic') == snapshot
        no_gate = self.output / 'missing'
        no_gate.mkdir()
        shutil.copy2(self.cc, no_gate / COMPILER)
        self.call('no-broker', *rejected, cc=no_gate / COMPILER, reject='certifier_unavailable')
        shutil.copy2(self.tools / BROKER, no_gate / BROKER)
        self.call('no-verifier', *rejected, cc=no_gate / COMPILER, reject='tool_identity')
        (no_gate / VERIFIER).write_bytes(b'not the reviewed verifier')
        self.call('incorrect-verifier', *rejected, cc=no_gate / COMPILER, reject='tool_identity')
        print('policy, coverage, omissions and tool identity', len(self.names), flush=True)

    def tamper(self):
        name = 'bill' + SUFFIX
        original = self.app / name
        receipt = self.app / (name + '.gyeol.json')
        image_bytes = original.read_bytes()
        full = receipt.read_bytes()
        fields = json.loads(full)
        body = fields['cases'][0]
        offsets = [0, body['entry']['mainBodyStart'], body['replay']['linked'][0]['start'], len(image_bytes)-1]
        for i, offset in enumerate(offsets):
            original.write_bytes(flip(image_bytes, offset))
            self.call('changed-image-' + str(i), 'verify', 'bill.gy', '-o', name, reject='image_mismatch')
        original.write_bytes(image_bytes)
        mutations = [('policy', ['policy', 'revision'], 999),
                     ('symbols', ['cases', 0, 'replay', 'symbolsSha256'], 'a' * 64),
                     ('relocations', ['cases', 0, 'replay', 'relocations', 'count'], 113),
                     ('holdouts', ['cases'], fields['cases'][:3]),
                     ('trusted-root', ['compilerSha256'], '0' * 64)]
        for key, path, value in mutations:
            doc = deepcopy(fields)
            node = doc
            for k in path[:-1]:
                node = node[k]
            node[path[-1]] = value
            dump(receipt, doc)
            self.call('changed-receipt-' + key, 'verify', 'bill.gy', '-o', name, reject='receipt_mismatch')
        receipt.unlink()
        self.call('missing-receipt', 'verify', 'bill.gy', '-o', name, reject='evidence_missing')
        receipt.write_bytes(full)
        self.file.write_bytes(self.source.encode() + b'\n')
        self.call('different-source-same-machine', 'verify', 'bill.gy', '-o', name, reject='receipt_mismatch')
        self.file.write_bytes(self.source.encode())
        self.call('restored', 'verify', 'bill.gy', '-o', name)
        corrupt = self.app / 'corrupt.gic'
        snapshot = (self.app / 'app.gic').read_bytes()
        at = snapshot.index(image_bytes)
        corrupt.write_bytes(flip(snapshot, at + offsets[2]))
        out = 'recovered' + SUFFIX
        r, elapsed = invoke(self.app, self.cc, 'build', 'bill.gy', '-o', out, '--incremental', corrupt.name)
        decision = json.loads(r.stdout)
        if r.returncode:
            assert not decision['certified'] and not (self.app / out).exists()
            assert not (self.app / (out + '.gyeol.json')).exists()
            assert decision['reason'] in ('verification_rejected', 'build_rejected'), decision
        else:
            assert decision['certified'] and (self.app / out).read_bytes() == image_bytes
            assert (self.app / (out + '.gyeol.json')).read_bytes() == full
        self.note('altered-cache-never-published', exit=r.returncode, ns=elapsed, decision=decision)

    def prepare(self, directory, target, policy, source, number=1):
        stage = directory / ('gyeol-stage-' + str(number))
        stage.mkdir()
        (stage / 'original.gy').write_bytes(source)
        (stage / 'policy.json').write_bytes(policy)
        args = [stage.name, target, sha256(policy).hexdigest(), digest(self.cc), digest(self.verifier),
                self.info['challenge'], sha256(source).hexdigest()]
        return stage, args

    def audit(self, target):
        directory = self.output / ('audit-' + target)
        directory.mkdir()
        stage, args = self.prepare(directory, target, self.approved, self.file.read_bytes())
        dump(directory / 'protocol.json', args)
        plan, _ = invoke(directory, self.verifier, '--project-plan', *args)
        assert not plan.returncode and plan.stdout.strip() == b'gyeol.project-plan/1', plan
        for i in range(len(FAMILIES)):
            unit = f'{stage.name}/u{i}'
            reference = f'{stage.name}/r{i}'
            source = unit + '.gy'
            commands = [('check', ['--json']), ('proof', ['-o', unit + '.json']),
                        ('header', ['-o', unit + '.h']), ('header', ['-o', reference + '.h']),
                        ('object', ['-o', unit + '.obj']), ('inspect', ['--symbols']),
                        ('build', ['-o', unit + '.bin']), ('build', ['-o', reference + '.bin'])]
            for verb, tail in commands:
                p, _ = invoke(directory, self.cc, 'dev', verb, source, '--target', target, *tail)
                assert not p.returncode and not p.stderr, (target, verb, source, p)
                if verb == 'inspect':
                    (directory / (unit + '.map')).write_bytes(p.stdout)
            if target == HOST:
                probe = directory / ('run-' + str(i) + SUFFIX)
                shutil.copy2(directory / (unit + '.bin'), probe)
                for units, rebate in [(0, 0), (0, 7), (50, 7), (27, 4), (1, 4), (36, 1)]:
                    p, _ = invoke(directory, probe, units, rebate)
                    assert not p.returncode and int(p.stdout) == total(units, rebate), p
                self.note('executable-variant-' + str(i), sha256=digest(probe), runs=6)
        cmd = [self.verifier, '--project-audit', *args]
        cert = stage / 'receipt.json'
        r, _ = invoke(directory, *cmd)
        assert not r.returncode and r.stdout.startswith(b'gyeol.project-audit/1 '), (target, r)
        signed = cert.read_bytes()
        assert r.stdout.decode().split()[1:] == [digest(stage / s) for s in
                                                   ['u0.bin', 'receipt.json', 'u0.json', 'u0.obj', 'u0.h']]
        raw = json.loads(signed)['cases'][0]
        self.note('manual-' + target, receiptSha256=digest(cert), decision=r.stdout.decode().strip())
        cert.rename(directory / 'accepted.json')

        def fault(key, changes, wanted):
            saved = {name: (stage / name).read_bytes() for name in changes}
            for name, value in changes.items():
                (stage / name).write_bytes(value)
            try:
                r, elapsed = invoke(directory, *cmd)
                assert r.returncode in [1, 2] and not cert.exists() and not r.stderr, (key, r)
                reason = json.loads(r.stdout)
                project_refusal(reason, 'audit')
                assert reason['ok'] is False and reason['reason'] == wanted, (key, reason)
                self.note('fault-' + target + '-' + key, exit=r.returncode, ns=elapsed, decision=reason)
            finally:
                for name, data in saved.items():
                    (stage / name).write_bytes(data)

        def file(name):
            return (stage / name).read_bytes()
        fault('holdout-replaced', {'u4.gy': file('u3.gy')}, 'nmh_mismatch')
        fault('header', {'u0.h': file('u0.h') + b' '}, 'header_mismatch')
        fault('policy-replaced', {'policy.json': file('policy.json') + b'\n'}, 'inputs_changed')
        symbols = json.loads(file('u0.map'))
        symbols['functions'][0]['calls'][0]['target'] = 1
        fault('wrong-root', {'u0.map': json.dumps(symbols).encode()}, 'image_mismatch')
        report = json.loads(file('u0.json'))
        data = file('u0.obj')
        start = report['exports'][0]['offset']
        fault('object-leaf', {'u0.obj': flip(data, start)}, 'object_mismatch')
        bad_proof = deepcopy(report)
        first = bad_proof['exports'][0]
        first['hex'] = flip(bytes.fromhex(first['hex']), 0).hex()
        fault('false-proof', {'u0.json': json.dumps(bad_proof).encode()}, 'object_mismatch')
        relocation = raw['replay']['relocations']
        if target == 'windows-x64':
            assert relocation['count'] > 0
            fault('object-relocation', {'u0.obj': flip(data, relocation['fileStart'])}, 'object_mismatch')
        else:
            assert relocation['count'] == 0
            fault('object-format', {'u0.obj': flip(data, 0)}, 'object_mismatch')
        # Simultaneously change both images to exercise the independent
        # instruction decoder beyond the fresh whole-file comparison.
        for label, p in [('guard', raw['entry']['mainBodyStart']),
                         ('call', raw['entry']['mainBodyEnd'] - 9),
                         ('prologue', raw['entry']['logicalEntry']),
                         ('leaf', raw['replay']['linked'][-1]['start'])]:
            pair = flip(file('u0.bin'), p)
            fault('both-images-' + label, {'u0.bin': pair, 'r0.bin': pair}, 'image_mismatch')
        # Independent checks of entry stack allocation, argument
        # transfer, deallocation and register restoration. Change the
        # candidate and the reference together, retaining all evidence.
        stop = raw['entry']['mainBodyEnd']
        body = raw['entry']['mainBodyStart']
        spill = file('u0.bin').rindex(b'\x48\x81\xec', 0, body)
        # One SUB rsp,imm32 and four register moves in the word ABI.
        assert spill + 7 + 4*3 == body
        assert file('u0.bin')[stop:stop+3] == b'\x48\x81\xc4'
        for role, offset in [('allocation', spill+3), ('input', body-1),
                             ('deallocation', stop+3), ('restore', stop+7)]:
            pair = flip(file('u0.bin'), offset)
            fault('both-images-' + role, {'u0.bin': pair, 'r0.bin': pair}, 'image_mismatch')
        r, _ = invoke(directory, *cmd)
        assert not r.returncode and cert.read_bytes() == signed
        self.note('fault-restoration-' + target, sha256=digest(cert))
        print('artifact fault injection', target, flush=True)

    def policy_rejections(self):
        directory = self.output / 'policy-refusals'
        directory.mkdir()
        tests = [
            ('profile', ['profile'], 'unknown', 'unsupported_profile'),
            ('revision', ['revision'], 0, 'unsupported_profile'),
            ('missing-holdouts', ['nmh', 'holdoutFamilies'], 0, 'nmh_required'),
            ('nmh-not-data', ['functions', 0, 'nmh'], 'skip', 'unsupported_profile'),
            ('wrong-proof', ['functions', 0, 'proof'], 'portable', 'unsupported_profile'),
            ('one-value', ['functions', 0, 'ranges', 0], [4, 4], 'invalid_range'),
            ('domain-budget', ['functions', 0, 'ranges', 0], [0, 65536], 'spec_budget'),
            ('partial-domain', ['functions', 1, 'ranges', 0], [0, 3], 'coverage_mismatch'),
            ('target', ['targets'], [], 'target_not_approved'),
            ('coverage', ['functions', 1, 'name'], 'dummy', 'coverage_mismatch'),
            ('floating-reference', ['functions', 0, 'result'], 'f64add(x0,x1)', 'unsupported_profile'),
            ('dynamic-call', ['functions', 1, 'calls'], ['callback'], 'unsupported_call'),
            ('bytes', ['functions', 1, 'budget', 'maxBytes'], 2147483647, 'budget_unacceptable'),
            ('literals', ['functions', 1, 'budget', 'maxLiterals'], 1000, 'budget_unacceptable'),
            ('instructions', ['functions', 1, 'budget', 'maxInstructions'], 1000, 'budget_unacceptable'),
            ('branches', ['functions', 1, 'budget', 'maxBranches'], 1, 'budget_unacceptable'),
            ('rodata', ['functions', 1, 'budget', 'maxRodataBytes'], 4096, 'budget_unacceptable'),
            ('branchless', ['functions', 1, 'budget', 'branchless'], False, 'budget_unacceptable'),
        ]
        for i, (label, path, value, error) in enumerate(tests, 1):
            policy = json.loads(self.approved)
            node = policy
            for k in path[:-1]:
                node = node[k]
            node[path[-1]] = value
            data = json.dumps(policy).encode()
            stage, args = self.prepare(directory, HOST, data, self.source.encode(), i)
            p, _ = invoke(directory, self.verifier, '--project-plan', *args)
            assert p.returncode and not (stage / 'u0.gy').exists(), (label, p)
            message = json.loads(p.stdout)
            project_refusal(message, 'plan')
            assert message['reason'] == error, (label, message)
            if error == 'budget_unacceptable':
                assert message['field'] == path[-1] and message['symbol'] == policy['functions'][path[1]]['name']
                assert message['actual'] == value
                if type(value) is bool:
                    assert message['expected'] is True
                else:
                    assert not (message['minimum'] <= value <= message['maximum'])
            self.note('admission-' + label, exit=p.returncode, decision=message)

    def development(self):
        app = self.output / 'development'
        app.mkdir()
        if os.name == 'nt':
            declaration = '@extern("KERNEL32.dll","GetCurrentProcessId") fn pid()->u32;'
        else:
            declaration = '@extern("libc.so.6","getpid") fn pid()->i32;'
        program = declaration + '\n@unsafe fn main()->i64 {if pid()>0 {return 1;} return 0;}\n'
        (app / 'foreign.gy').write_bytes(program.encode())
        self.call('foreign-refusal', 'build', 'foreign.gy', '-o', 'unsafe', cwd=app, reject='policy_missing')
        self.call('foreign-check', 'dev', 'check', 'foreign.gy', '--json', cwd=app)
        image = 'foreign' + SUFFIX
        self.call('foreign-build', 'dev', 'build', 'foreign.gy', '-o', image, cwd=app)
        p, _ = invoke(app, app / image)
        assert not p.returncode and p.stdout.strip() == b'1' and not list(app.glob('*.gyeol.json')), p
        self.note('foreign-development-execution', exit=p.returncode, output=1)
        (app / 'one.gy').write_bytes(b'fn cost(x:i64)->i64 {return x*5;}\n')
        (app / 'two.gy').write_bytes(b'fn main(x:i64)->i64 {return cost(x)+3;}\n')
        self.call('many-dev', 'dev', 'build-many', '-o', 'multi' + SUFFIX, 'one.gy', 'two.gy', cwd=app)
        result, _ = invoke(app, app / ('multi' + SUFFIX), 7)
        assert not result.returncode and int(result.stdout) == 38 and not list(app.glob('*.gyeol.json'))

    def install_fixture(self, folder, policy, label):
        # These are independent test authority decisions, never enrollment
        # of an application supplied by a user or by the production compiler.
        path = folder / 'gyeol.policy.json'
        dump(path, policy)
        box = self.output / (label + '-installation')
        info = issue(self.cc, HOST, box, path, digest(path))
        self.note('issue-' + label, installation=info)
        return box / COMPILER

    def exercise_rejected_policy(self, folder, policy, label):
        # The reviewer cannot issue this policy anymore. Require the actual
        # issuer to reject it, then reproduce the old authority input in this
        # test directory only. Build against the exact candidate tools so the
        # original CLI check still exercises the whole broker and verifier.
        path = folder / 'gyeol.policy.json'
        dump(path, policy)
        rejected = self.output / (label + '-installation')
        before = digest(path)
        p, _ = invoke(folder, sys.executable, '-I', '-B', '-S',
                      ROOT / 'bootstrap/certify.py', '--compiler', self.cc,
                      '--policy', path, '--approve-sha256', before, '--out', rejected)
        assert p.returncode == 2 and not p.stderr and not rejected.exists(), p
        rejection = json.loads(p.stdout)
        assert rejection['ok'] is False and rejection['certified'] is False
        assert rejection['reason'] == 'policy_rejected' and digest(path) == before
        assert rejection['cause']['reason'] == 'budget_unacceptable'
        self.note('issue-' + label, decision=rejection, exit=p.returncode)
        box = self.output / (label + '-authority-fixture')
        return refusal_fixture(self.tools, self.info, before, box, rejection)

    def maintenance(self):
        folder = self.output / 'changed-contract'
        folder.mkdir()
        fixture = folder / 'bill.gy'
        fixture.write_bytes(self.source.encode())
        old = self.app / 'app.gic'
        cache = folder / 'app.gic'
        shutil.copy2(old, cache)
        # A reviewer changes the approved tier and separately updates the rate
        # table index in the implementation. The two edits are tested apart.
        decision = json.loads(self.approved)
        decision['revision'] = 2
        decision['functions'][0]['result'] = 'sub(mul(x0,23),x1)'
        decision['functions'][1]['result'] = 'add(sub(mul(x0,23),x1),500)'
        decision['functions'][0]['budget']['maxBytes'] = 48
        cc = self.install_fixture(folder, decision, 'revised')
        cmd = ['build', 'bill.gy', '-o', 'revised' + SUFFIX]
        self.call('old-installation-rejects-revision', *cmd, cwd=folder, reject='policy_unapproved')
        self.call('old-source-vs-new-policy', *cmd, '--incremental', cache.name,
                  cc=cc, cwd=folder, reject='spec_mismatch')
        new = self.source.replace('mul(x0,17)', 'mul(x0,23)').replace('max_bytes:64', 'max_bytes:48')
        fixture.write_bytes(new.encode())
        self.call('new-intent-with-old-implementation', *cmd, '--incremental', cache.name,
                  cc=cc, cwd=folder, reject='spec_mismatch')
        fixture.write_bytes(new.replace('UNIT_PRICES[1]', 'UNIT_PRICES[2]').encode())
        self.call('new-policy-previous-cache', *cmd, '--incremental', cache.name, cc=cc, cwd=folder)
        self.call('new-policy-clean', 'build', 'bill.gy', '-o', 'clean' + SUFFIX, cc=cc, cwd=folder)
        for suffix in ('', '.gyeol.json'):
            assert (folder / (cmd[-1] + suffix)).read_bytes() == (folder / ('clean' + SUFFIX + suffix)).read_bytes()
        for units, rebate in [(27, 4), (0, 0), (50, 7), (18, 2)]:
            r, _ = invoke(folder, folder / cmd[-1], units, rebate)
            assert not r.returncode and int(r.stdout) == 500 + 23 * units - rebate
        self.note('new-tier', runs=4, expectedFor27And4=1117, digest=digest(folder / cmd[-1]))
        self.call('new-policy-recheck', 'verify', 'bill.gy', '-o', cmd[-1], cc=cc, cwd=folder)
        bad = self.output / 'too-tight'
        bad.mkdir()
        strict = json.loads(self.approved)
        strict['revision'] = 3
        strict['functions'][0]['budget']['maxBytes'] = 8
        strict_cc = self.install_fixture(bad, strict, 'too-tight')
        (bad / 'bill.gy').write_bytes(self.source.replace('max_bytes:64', 'max_bytes:8').encode())
        self.call('actual-code-over-budget', *cmd, cc=strict_cc, cwd=bad, reject='S324')
        policy = self.output / 'too-loose'
        policy.mkdir()
        loose = json.loads(self.approved)
        loose['revision'] = 4
        loose['functions'][1]['budget']['maxInstructions'] = 100000
        loose_cc = self.exercise_rejected_policy(policy, loose, 'too-loose')
        (policy / 'bill.gy').write_bytes(self.source.replace('max_instructions:20', 'max_instructions:100000').encode())
        self.call('admitted-hash-still-insufficient', *cmd, cc=loose_cc, cwd=policy, reject='budget_unacceptable')
        print('revised requirements and budget boundaries', flush=True)

    def parcel(self):
        src = ROOT / 'examples/certified-parcel'
        app = self.output / 'parcel'
        box = self.output / 'parcel-installation'
        shutil.copytree(src, app)
        pin = '25c2d9c1db73bc4b5e4486eca3b17f761e268fd25e8b16f2ecbdce53f07bfc7c'
        info = issue(self.cc, HOST, box, app / 'gyeol.policy.json', pin)
        cc = box / COMPILER
        name = 'quote' + SUFFIX
        self.call('parcel-cross-project', 'build', 'quote.gy', '-o', name, cwd=app, reject='policy_unapproved')
        self.call('parcel-real', 'build', 'quote.gy', '-o', name, cc=cc, cwd=app)
        self.call('parcel-recheck', 'verify', 'quote.gy', '-o', name, cc=cc, cwd=app)
        price = [1200 - 80, 1200, 1200 + 80, 1200 + 160]
        rows = []
        for weight in (1, 3, 6):
            for km in (0, 8, 9):
                for zone in range(-1, 3):
                    for voucher in (0, 3, 5):
                        p, _ = invoke(app, app / name, weight, km, zone, voucher)
                        expected = price[zone + 1] + sum([19] * weight) + sum([3] * km) - voucher
                        assert not p.returncode and int(p.stdout) == expected, (p, expected)
                        rows.append([weight, km, zone, voucher, int(p.stdout)])
        doc = json.loads((app / (name + '.gyeol.json')).read_bytes())
        for entry in doc['cases']:
            assert entry['replay']['exports'][0]['cases'] == 1440
            assert entry['entry']['guardedInputs'] == 4
        dump(self.output / 'parcel-results.json', rows)
        self.note('parcel-domain', installed=info, exhaustivePerVariant=1440, runs=len(rows),
                  sha256=digest(self.output / 'parcel-results.json'))

    def geometry(self):
        # Boundary grammars independent from the two practical applications.
        for size in (1, 3):
            folder = self.output / ('arity-' + str(size))
            folder.mkdir()
            policy = json.loads(self.approved)
            policy['project'] = 'geometry' + str(size)
            policy['constants'] = []
            declarations = []
            if size == 1:
                specs = [('main', [], 'add(mul(x0,4),3)', 'a*4+3')]
                ranges, params = [[-315, 454]], 'a:i64'
                vectors = [(-315,), (-12,), (0,), (454,)]
                def expected(a):
                    return 3 + sum([a] * 4)
            else:
                specs = [('basic', [], 'add(add(x0,x1),x2)', 'a+b+c'),
                         ('extra', [], 'add(add(mul(x0,2),mul(x1,4)),mul(x2,9))', 'a*2+b*4+c*9'),
                         ('main', ['basic', 'extra'], 'add(add(mul(x0,3),mul(x1,5)),mul(x2,10))',
                          'basic(a,b,c)+extra(a,b,c)')]
                ranges, params = [[-2, 4], [1, 5], [0, 2]], 'a:i64,b:i64,c:i64'
                vectors = [(-2, 5, 0), (4, 5, 2), (0, 1, 0)]
                def expected(a, b, c):
                    return 3*a + 5*b + 10*c
            axes = ' '.join(f'range{i}:{lo} {hi}' for i, (lo, hi) in enumerate(ranges))
            policy['functions'] = []
            for name, calls, result, expr in specs:
                small = name == 'basic' or size == 1
                limits = dict(maxBytes=80 if small else 160, maxInstructions=24 if small else 40,
                              maxBranches=0, maxLiterals=4 if small else 7, maxRodataBytes=0, branchless=True)
                policy['functions'].append(dict(name=name, calls=calls, ranges=ranges, result=result,
                                                budget=limits, proof='exhaustive', nmh='data'))
                declarations.extend([
                    '@spec { ' + axes + ' proof:exhaustive nmh:data result:' + result + ' }',
                    '@machine_contract { target:x86_64 max_bytes:%d max_instructions:%d max_branches:0 '
                    'max_literals:%d max_rodata_bytes:0 branchless:true }' %
                    (limits['maxBytes'], limits['maxInstructions'], limits['maxLiterals']),
                    f'fn {name}({params})->i64 {{return {expr};}}',
                ])
            (folder / 'test.gy').write_bytes(('\n'.join(declarations) + '\n').encode())
            cc = self.install_fixture(folder, policy, 'arity-' + str(size))
            name = 'probe' + SUFFIX
            self.call('arity-' + str(size), 'build', 'test.gy', '-o', name, cc=cc, cwd=folder)
            for args in vectors:
                p, _ = invoke(folder, folder / name, *args)
                assert not p.returncode and int(p.stdout) == expected(*args), (p, args)
            self.note('arity-runtime-' + str(size), runs=len(vectors))

    def performance(self):
        # Keep process startup in all three groups. The byte-for-byte baseline
        # separates the certification audit from the cost of range guards.
        stage = self.output / ('audit-' + HOST) / 'gyeol-stage-1'
        filename = 'same' + SUFFIX
        self.call('raw-guarded-build', 'dev', 'build', 'u0.gy', '-o', filename, cwd=stage)
        checked = self.app / ('bill' + SUFFIX)
        guarded = stage / filename
        assert checked.read_bytes() == guarded.read_bytes()
        plain = self.app / ('unguarded' + SUFFIX)
        (self.app / 'plain.gy').write_bytes(b'fn main(x:i64,y:i64)->i64{return x*17-y+500;}\n')
        self.call('plain-development', 'dev', 'build', 'plain.gy', '-o', plain.name)
        times = {'certified': [], 'identicalGuardedDevelopment': [], 'unguardedDevelopment': []}
        pairs = list(zip(times, [checked, guarded, plain]))
        for i in range(24):
            a, b = (i*7) % 51, i % 8
            k = i % len(pairs)
            for label, exe in pairs[k:] + pairs[:k]:
                p, ns = invoke(self.app, exe, a, b)
                assert not p.returncode and int(p.stdout) == total(a, b), p
                times[label].append(ns)
        report = self.report['timing']
        report.update(runtimeIncludesProcessStartup=True, compilerAddsRuntimeInstrumentation=False,
                      guardedImagesIdentical=True, ns=times,
                      medianNs={k: statistics.median(v) for k, v in times.items()})
        report['singleInvocationBuildNs'] = {t['name']: t['ns'] for t in self.report['tests']
                                            if t['name'] in ['cold', 'warm', 'raw-guarded-build', 'plain-development']}
        self.note('runtime-comparison', runs=72, sha256=digest(checked))

    def run(self):
        self.run_app()
        self.refusals()
        self.policy_rejections()
        self.tamper()
        self.development()
        for target in PLATFORMS:
            self.audit(target)
        self.maintenance()
        self.parcel()
        self.geometry()
        self.performance()
        self.report['ok'] = True


def main():
    if not __debug__:
        raise RuntimeError('Assertions are required.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tools', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    output = args.out.resolve()
    output.mkdir(parents=True, exist_ok=False)
    suite = Qualification(args.tools.resolve(strict=True), output)
    try:
        suite.run()
    finally:
        dump(output / 'report.json', suite.report)
    print(json.dumps(dict(host=HOST, ok=True, checks=len(suite.names), reportSha256=digest(output / 'report.json'))))


if __name__ == '__main__':
    main()
