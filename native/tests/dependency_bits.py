"""Exercise bitwise independent-word proofs through installed project tools.

Run under Python 3.11+ with --compiler pointing at the compiler under test
and --out pointing at a new directory. Each reviewed test policy is fixed
independently of the source expressions. Use a fresh challenge per issue.
"""
from __future__ import annotations

import argparse
from itertools import product
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bootstrap'))
from certify import HOST, PLATFORMS, digest, issue

CC, VERIFIER, _, _ = PLATFORMS[HOST]
EXE = '.exe' if os.name == 'nt' else ''
FAMILIES = ['original', 'alpha', 'result-binding', 'holdout-commutation-identity', 'holdout-input-aliases']
CONTRACT = ('@machine_contract { target:x86_64 max_bytes:64 max_instructions:20 '
            'max_branches:0 max_literals:4 max_rodata_bytes:0 branchless:true }')


def policy(name, axes, result, constants):
    budget = dict(maxBytes=64, maxInstructions=20, maxLiterals=4, maxBranches=0,
                  maxRodataBytes=0, branchless=True)
    fn = dict(name='main', ranges=axes, result=result, calls=[], proof='exhaustive',
              nmh='data', budget=budget)
    doc = dict(schema='gyeol.project', version=1, revision=1, project=name,
               profile='closed-i64-v1', targets=['windows-x64', 'linux-x64'],
               nmh=dict(mode='data', suite='grammar-v1', holdoutFamilies=2),
               constants=constants, functions=[fn])
    return (json.dumps(doc, indent=2) + '\n').encode()


def invoke(cwd, *args, rc=0):
    p = subprocess.run(args, cwd=cwd, input=b'', capture_output=True, timeout=90)
    assert p.returncode == rc, (args, p.returncode, p.stdout, p.stderr)
    return p.stdout


class Project:
    def __init__(self, output, compiler, name, approval, axes, equation, constants=(), prefix=''):
        self.root = output / name
        self.root.mkdir()
        self.policy = self.root / 'gyeol.policy.json'
        self.policy.write_bytes(policy(name, axes, equation, constants))
        self.tools = output / (name + '-tools')
        self.info = issue(compiler, HOST, self.tools, self.policy, approval)
        self.cc = self.tools / CC
        self.axes = axes
        ranges = ' '.join(f'range{i}:{lo} {hi}' for i, (lo, hi) in enumerate(axes))
        params = ','.join(f'{chr(97+i)}:i64' for i in range(len(axes)))
        self.head = (prefix + f'@spec {{ {ranges} proof:exhaustive nmh:data result:{equation} }}\n'
                     + CONTRACT + f'\nfn main({params})->i64 {{ return ')
        self.results = []

    def run(self, key, expression, *, reject=None, oracle=None, exports=False):
        src = self.root / (key + '.gy')
        src.write_bytes((self.head + expression + '; }\n').encode())
        row = dict(test=key, source=digest(src))
        image = self.root / (key + EXE)
        if reject:
            before = set(self.root.iterdir())
            rc = 2 if reject == 'spec_budget' else 1
            result = json.loads(invoke(self.root, self.cc, 'build', src.name, '-o', image.name, rc=rc))
            assert result['ok'] is False and result['certified'] is False, result
            assert result['reason'] == 'policy_rejected' and result['cause']['reason'] == reject, result
            assert set(self.root.iterdir()) == before, 'A rejected build published files'
            row.update(rejected=result['cause'])
            self.results.append(row)
            return result['cause']

        def command(verb, *args):
            r = json.loads(invoke(self.root, self.cc, verb, src.name, *args))
            assert r['ok'] is True and r['certified'] is True and r['command'] == verb, r
            assert r['policySha256'] == self.info['policySha256'], r
            return r

        checked = command('check', '--json')
        row.update(image=checked['imageSha256'])
        if oracle:
            built = command('build', '-o', image.name)
            verified = command('verify', '-o', image.name)
            assert digest(image) == built['artifactSha256'] == verified['imageSha256'] == row['image']
            receipt = json.loads(Path(str(image) + '.gyeol.json').read_bytes())
            assert receipt['sourceSha256'] == digest(src) and receipt['policySha256'] == digest(self.policy)
            assert receipt['verifierSha256'] == digest(self.tools / VERIFIER)
            assert [v['family'] for v in receipt['cases']] == FAMILIES
            assert all(v['replay']['ok'] is True for v in receipt['cases'])
            row.update(runtime=0, families=len(receipt['cases']))
            for inputs in product(*(range(lo, hi + 1) for lo, hi in self.axes)):
                actual = int(invoke(self.root, image, *map(str, inputs)))
                assert actual == oracle(*inputs), (key, inputs, actual, oracle(*inputs))
                row['runtime'] += 1
            if exports:
                obj, proof, hdr = [self.root / (key + suffix) for suffix in ('.o', '.json', '.h')]
                for verb, path in [('object', obj), ('proof', proof), ('header', hdr)]:
                    reply = command(verb, '-o', path.name)
                    assert reply['imageSha256'] == row['image'] and reply['artifactSha256'] == digest(path)
                replay = json.loads(invoke(self.root, self.tools / VERIFIER, proof.name, '--object', obj.name))
                assert replay['ok'] is True and replay['objectCompared'] is True
                assert replay['exports'][0]['cases'] == row['runtime']
                leaf, = receipt['cases'][0]['replay']['linked']
                start, end, offset = leaf['start'], leaf['end'], leaf['objectOffset']
                code = image.read_bytes()[start:end]
                assert 0 < len(code) == end - start and code == obj.read_bytes()[offset:offset + len(code)]
                row.update(object=digest(obj), proof=digest(proof), header=digest(hdr), bytesCompared=len(code))
        self.results.append(row)


def parity(*words):
    # Count set bits independently in each lane, including the sign bit.
    unsigned = sum((sum((x >> b) & 1 for x in words) % 2) << b for b in range(64))
    return unsigned - (1 << 64) if unsigned >= (1 << 63) else unsigned


def run(compiler, out):
    out.mkdir(parents=True, exist_ok=False)
    a = Project(out, compiler, 'bit_assoc', 'aacbe9a02078eed4665e4f352f27c545f01730ae15123e6dc392fd10ba2b3150',
                [(0, 7)] * 3, 'bxor(x0,bxor(x1,x2))')
    a.run('congruent', 'a ^ (b ^ c)')
    a.run('reassociate', '(a ^ b) ^ c', oracle=parity, exports=True)
    a.run('cancel', '(a ^ (c ^ a)) ^ (a ^ b)')
    a.run('complement', '((a ^ -1) ^ (b ^ c)) ^ -1')
    a.run('expand', '((a | b) ^ (a & b)) ^ c')
    failure = a.run('wrong_operator', '(a | b) ^ c', reject='spec_mismatch')
    x, y, z = failure['inputs']
    assert parity(x, y, z) == failure['expected'] != failure['actual'] == ((x | y) ^ z)
    # Both masks agree on every approved tuple. They fail on free words.
    a.run('narrow', '((a ^ b) ^ c) & 7', reject='dependency_mismatch')
    a.run('lose_sign', '((a ^ b) ^ c) & 9223372036854775807', reject='dependency_mismatch')
    a.run('mixed_mutant', '((a ^ b) ^ c) + (a & 8)', reject='dependency_mismatch')
    a.run('depth_limit', '(' * 60 + 'a ^ b ^ c' + ')' * 60, reject='spec_budget')

    b = Project(out, compiler, 'selection', 'f802d10dbebd7c3bcc99985844f84a8828fbf7df37f8619209b2140745d54bed',
                [(-3, 1), (-1, 2), (0, 2)], 'band(x0,bor(x1,x2))')
    b.run('distribute', '(a & b) | (a & c)', oracle=lambda x, y, z: x & (y | z))

    t = Project(out, compiler, 'flags', '35fe017c06e4abac6508b4130e6db42173d8ab95b36f3bf21473f0533520d4bb',
                [(-2, 2)], 'bxor(x0,bxor(9,6))', [dict(name='FLAGS', kind='table', values=[9, 6])],
                'const FLAGS = [9,6];\n')
    t.run('two_origins', '(a ^ FLAGS[0]) ^ FLAGS[1]', oracle=lambda x: parity(x, 9, 6))
    # Independent words need not have disjoint bits, even when 9 and 6 do.
    t.run('disjoint_only', 'a ^ (FLAGS[0] | FLAGS[1])', reject='dependency_mismatch')
    t.run('literal_only', 'a ^ 15', reject='inactive_constant')
    report = dict(host=HOST, tests=a.results + b.results + t.results)
    (out / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(dict(ok=True, host=HOST, tests=len(report['tests']),
                          runtime=sum(row.get('runtime', 0) for row in report['tests']))))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Tests require assertions')
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--compiler', required=True, type=Path)
    cli.add_argument('--out', required=True, type=Path)
    options = cli.parse_args()
    run(options.compiler.resolve(), options.out.resolve())
