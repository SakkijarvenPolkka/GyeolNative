"""Exercise literal-only reduction via the installed closed-project CLI."""
import argparse
from itertools import product
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'bootstrap'))
from certify import HOST, PLATFORMS, digest, issue
sys.path.insert(0, str(ROOT / 'tests'))
from certification import refusal_fixture


def invoke(cwd, *argv):
    p = subprocess.run(argv, cwd=cwd, capture_output=True, input=b'', timeout=120)
    assert not p.stderr, (argv, p.stderr[:400])
    return p.returncode, json.loads(p.stdout)


class Project:
    """Issue tools only for the synthetic policies below, outside the input folder."""

    def __init__(self, args, name, axes, formula, params, rate=None, loads=3, intent=None, retired=None):
        self.folder = args.out / name
        self.folder.mkdir()
        self.axes = axes
        constants = [] if rate is None else [dict(name='RATE', kind='scalar', values=[rate])]
        budget = dict(maxBytes=64, maxInstructions=16, maxLiterals=loads,
                      maxBranches=0, maxRodataBytes=0, branchless=True)
        function = dict(name='main', ranges=axes, result=formula, calls=[],
                        proof='exhaustive', nmh='data', budget=budget)
        policy = dict(schema='gyeol.project', version=1, revision=1, project=name,
                      profile='closed-i64-v1', targets=[HOST], constants=constants,
                      nmh=dict(mode='data', suite='grammar-v1', holdoutFamilies=2),
                      functions=[function])
        if intent is not None:
            function["result"] = intent
            policy.update(version=2, profile="closed-i64-v2")
        path = self.folder / 'gyeol.policy.json'
        path.write_bytes((json.dumps(policy, sort_keys=True) + '\n').encode())
        tools = args.out / ('tools-' + name)
        if retired is None:
            self.install = issue(args.compiler, HOST, tools, path, digest(path))
            self.cc = tools / PLATFORMS[HOST][0]
        else:
            before = digest(path)
            status, rejection = invoke(self.folder, sys.executable, '-I', '-B', '-S',
                                       ROOT/'bootstrap/certify.py', '--compiler', args.compiler.resolve(),
                                       '--policy', path, '--approve-sha256', before, '--out', tools)
            assert status == 2 and not tools.exists() and digest(path) == before
            assert rejection['ok'] is rejection['certified'] is False
            assert rejection['cause']['reason'] == 'dependency_ambiguous', rejection
            self.cc = refusal_fixture(retired.cc.parent, retired.install, before,
                                      args.out/('retired-'+name), rejection)
            self.install = None
        ranges = ' '.join(f'range{i}:{lo} {hi}' for i, (lo, hi) in enumerate(axes))
        self.head = '' if rate is None else f'const RATE={rate};\n'
        self.head += (
            f'@spec {{ {ranges} proof:exhaustive nmh:data result:{formula} }}\n'
            '@machine_contract { target:x86_64 max_bytes:64 max_instructions:16 '
            f'max_branches:0 max_literals:{loads} max_rodata_bytes:0 branchless:true }}\n'
            'fn main(' + ','.join(x + ':i64' for x in params) + ')->i64 {\n'
        )

    def case(self, label, body, oracle=None, rejection=None):
        assert (oracle is None) != (rejection is None)
        src = self.folder / (label + '.gy')
        src.write_bytes((self.head + body + '\n}\n').encode())
        app = self.folder / (label + ('.exe' if HOST == 'windows-x64' else '.bin'))
        receipt = self.folder / (app.name + '.gyeol.json')
        rc, reply = invoke(self.folder, self.cc, 'build', src.name, '-o', app.name)
        (self.folder / (label + '.json')).write_text(json.dumps(reply) + '\n')
        if rejection:
            cause = reply.get('cause', {})
            assert rc in (1, 2) and reply['ok'] is False and reply['certified'] is False, reply
            assert cause.get('reason', cause.get('code')) == rejection, reply
            assert not app.exists() and not receipt.exists()
            return dict(case=label, rejected=rejection)
        assert rc == 0 and reply['ok'] and reply['certified'], reply
        assert reply['policySha256'] == self.install['policySha256']
        assert reply['artifactSha256'] == digest(app)
        report = json.loads(receipt.read_bytes())
        assert report['dependencyProof'] == 'independent-words-v1'
        assert report['sourceSha256'] == digest(src)
        assert {c['family'] for c in report['cases']} == {
            'original', 'alpha', 'result-binding', 'holdout-commutation-identity',
            'holdout-input-aliases'}
        assert all(c['replay']['ok'] for c in report['cases'])
        rc, replay = invoke(self.folder, self.cc, 'verify', src.name, '-o', app.name)
        assert rc == 0 and replay['ok'] and replay['certified'], replay
        count = 0
        for row in product(*(range(lo, hi + 1) for lo, hi in self.axes)):
            got = subprocess.run([app, *map(str, row)], cwd=self.folder,
                                 capture_output=True, input=b'', timeout=10)
            assert got.returncode == 0 and not got.stderr
            assert got.stdout.splitlines() == [str(oracle(*row)).encode()], (row, got.stdout)
            count += 1
        return dict(case=label, verified=True, rows=count)


def run(args):
    # Data is a free word in the source obligation. It becomes a literal only
    # for the linked calculation. The mask mutant agrees at the installed RATE.
    data = Project(args, 'projection', [(-3, 4)], 'bxor(x0,add(17,17))', 'x', rate=17,
                   intent='bxor(x0,add(const(RATE),const(RATE)))')
    legacy = Project(args, 'legacy_projection', [(-3, 4)], 'bxor(x0,add(17,17))', 'x', rate=17, retired=data)
    yield legacy.case('repeated-role', 'let y=RATE+RATE; return x^y;', rejection='dependency_ambiguous')
    yield data.case('derived', 'let y=RATE+RATE; return x^y;', lambda x: x ^ 34)
    yield data.case('masked', 'return x^((RATE & 31)+RATE);', rejection='dependency_mismatch')
    yield data.case('bypassed', 'return x^34;', rejection='inactive_constant')
    yield data.case('wrong', 'return x^(RATE+16);', rejection='spec_mismatch')
    yield data.case('overflow', 'return x^((RATE+RATE)|((9223372036854775807+1)&0));',
                    rejection='spec_domain')
    yield data.case('unsupported', 'return x^(RATE/2);', rejection='unsupported_profile')

    # This time the source contains a mixed tree and the policy is already
    # folded. Both immediate encodings, negative results and four inputs occur.
    axes = [(-1, 1), (0, 1), (-1, 0), (2, 3)]
    mix = Project(args, 'mixture', axes, 'bxor(add(x0,x2),add(x1,bxor(x3,65772)))', 'abcd')
    def oracle(a, b, c, d):
        return (a + c) ^ (b + (d ^ 0x100ec))
    yield mix.case('literal', 'return (a+c)^(b+(d^65772));', oracle)
    yield mix.case('mixed', 'let high=65535+1; let low=((8-11)*(5|2))&255; '
                   'let mask=(high|low)^7; return (a+c)^(b+(d^mask));', oracle)
    # Masking the fourth input does not change this finite domain.
    yield mix.case('truncated', 'return (a+c)^(b+((d&3)^65772));', rejection='dependency_mismatch')

    wide = Project(args, 'wide', [(-1, 2)], 'bxor(x0,-9223372036854775808)', 'x')
    yield wide.case('signed', 'let n=4294967296*2147483647; return x^((0-n)-4294967296);',
                    lambda x: x ^ -(1 << 63))
    tight = Project(args, 'tight', [(-1, 2)], 'bxor(x0,add(17,17))', 'x', loads=0)
    yield tight.case('budget', 'return x^(17+17);', rejection='S324')
    detail = json.loads((tight.folder / 'budget.json').read_bytes())['cause']['contractFailure']
    assert detail['reason'] == 'max_literals' and detail['actual'] > detail['limit'] == 0


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run without -O')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=False)
    cases = list(run(args))
    print(json.dumps(dict(host=HOST, passed=len(cases), rows=sum(c.get('rows', 0) for c in cases),
                          cases=cases)))
