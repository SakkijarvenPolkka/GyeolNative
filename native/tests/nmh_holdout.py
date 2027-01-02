"""Exercise independent generated NMH projects via the installed public CLI.

Only generated test policies are issued. The frozen compiler and verifier
must already exist in --tools. No submitted policy, source or saved program
is accepted. Keep the output private until the candidate has been judged.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
from itertools import count
import json
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tests'), str(ROOT / 'bootstrap')]
from certify import HOST, PLATFORMS, digest, issue
from nmh_grammar import LANES, generate

CC, VERIFIER, BROKER, BINDING = PLATFORMS[HOST]
SUFFIX = '.exe' if HOST == 'windows-x64' else ''
FAMILIES = ['original', 'alpha', 'result-binding',
            'holdout-commutation-identity', 'holdout-input-aliases']
SCHEMA = 'gyeol.nmh-holdout/2'


def require(value, detail):
    if not value:
        raise ValueError(detail)


def sha(data):
    return sha256(data).hexdigest()


def save(path, doc):
    scratch = path.with_suffix('.tmp')
    scratch.write_bytes((json.dumps(doc, sort_keys=True, indent=2) + '\n').encode())
    scratch.replace(path)


def freeze(tools):
    paths = ['tests/nmh_grammar.py', 'tests/nmh_holdout.py', 'bootstrap/certify.py',
             'verify_scalar.gy', 'cert/driver.gy', 'cert/paths.gy', 'cert/sha256.gy', 'cert/' + BINDING]
    return dict(host=HOST, compiler=digest(tools / CC), verifier=digest(tools / VERIFIER),
                inputs={path: digest(ROOT / path) for path in paths})


def run(cwd, *args):
    return subprocess.run(list(map(str, args)), stdin=subprocess.DEVNULL, capture_output=True,
                          cwd=cwd, timeout=180)


def inspect_receipt(raw, project, source, info, image):
    doc = json.loads(raw)
    expected = dict(schema='gyeol.project-receipt', version=1, scope='closed-scalar-v1',
                    policyProfile='closed-i64-v2', dependencyModel='named-policy',
                    requiresTrustedReplay=True, dependencyProof='independent-words-v1',
                    policy=json.loads(project.policy()), policySha256=info['policySha256'],
                    compilerSha256=info['sha256'][CC], verifierSha256=info['sha256'][VERIFIER],
                    target=HOST, challenge=info['challenge'], sourceSha256=sha(source),
                    imageSha256=image)
    require(doc['requiresTrustedReplay'] is True, 'receipt omits trusted replay')
    for field, value in expected.items():
        require(doc[field] == value, ('receipt', field))
    transcript = ''.join([info['policySha256'], info['sha256'][CC], info['sha256'][VERIFIER],
                           info['challenge'], sha(source)])
    require(doc['challengeDigest'] == sha(('gyeol.project/1 ' + transcript + HOST).encode('ascii')),
            'incorrect challenge binding')
    rows = doc['cases']
    require([r['family'] for r in rows] == FAMILIES, 'missing or reordered challenge family')
    require([r['purpose'] for r in rows] == ['shipment'] + ['equivalence'] * (len(rows) - 1),
            'incorrect trial accounting')
    require(len({r['loweredSha256'] for r in rows}) == len(rows), 'duplicate lowering')
    require(rows[0]['replay']['imageSha256'] == image, 'unbound original')
    require(rows[0]['loweredSha256'] == sha(source), 'changed submitted source')
    volume = len(list(project.points()))
    functions = expected['policy']['functions']
    for row in rows:
        replay, entry = row['replay'], row['entry']
        require(replay['scope'] == 'scalar-image' and replay['target'] == HOST and
                replay['referenceSha256'] == replay['imageSha256'] and
                replay['relocations']['leafCount'] == 0, 'incomplete image replay')
        for field in ('ok', 'referenceCompared', 'imageCompared', 'symbolsCompared',
                      'objectCompared', 'leafOnly'):
            require(replay[field] is True, ('replay', field))
        require(entry['runtimeCalls'] == 2 and entry['guardedInputs'] == len(project.ranges) and
                entry['functions'] == len(functions) and entry['policyEdges'] == len(functions) - 1,
                'missing input guard or edge')
        for item, leaf, fn in zip(replay['exports'], replay['linked'], functions, strict=True):
            symbol = 'certified_entry' if fn['name'] == 'main' else fn['name']
            require(item['symbol'] == leaf['symbol'] == symbol and
                    item['arithmetic'] == 'exhaustive' and item['cases'] == volume, 'partial export')
            res, cap = item['resources'], fn['budget']
            require(leaf['end'] - leaf['start'] == res['bytes'] and
                    leaf['instructions'] == res['instructions'] and
                    leaf['immediateLoads'] == res['immediateLoads'], 'inconsistent linked leaf')
            for actual, limit in [('bytes', 'maxBytes'), ('instructions', 'maxInstructions'),
                                  ('immediateLoads', 'maxLiterals'), ('rodataBytes', 'maxRodataBytes')]:
                require(0 <= res[actual] <= res[limit] == cap[limit], (symbol, actual))
            require(res['branchless'] is res['requireBranchless'] is True and res['maxBranches'] == 0,
                    'unenforced branch bound')
        for key, field in [('leafBytes', 'bytes'), ('leafInstructions', 'instructions')]:
            require(row['staticCost'][key] == sum(r['resources'][field] for r in replay['exports']),
                    ('static cost', key))
    return rows


def execute_image(folder, image, project):
    rows = []
    for point in project.points():
        expected = project.values(point)['main']
        result = run(folder, image, *point)
        require(result.returncode == 0 and not result.stderr and
                result.stdout.strip() == str(expected).encode('ascii'),
                ('runtime', point, expected, result.returncode, result.stdout[:200], result.stderr[:200]))
        rows.append([*point, expected])
    for axis, (lo, hi) in enumerate(project.ranges):
        for bad in (lo - 1, hi + 1):
            args = [low for low, _ in project.ranges]
            args[axis] = bad
            result = run(folder, image, *args)
            require(result.returncode == 2 and b'R008' in result.stdout + result.stderr,
                    ('missing domain guard', args, result.returncode))
    return rows


class Trial:
    def __init__(self, folder, box, info, project, log):
        self.folder, self.box, self.info = folder, box, info
        self.project, self.log = project, log
        folder.mkdir()
        self.rules = folder / 'gyeol.policy.json'
        self.rules.write_bytes(project.policy())
        self.source = folder / (project.name + '.gy')

    def invoke(self, *args, reject=None):
        before = {p: digest(p) for p in self.folder.iterdir()}
        started = time.perf_counter_ns()
        proc = run(self.folder, self.box / CC, *args)
        self.log['commands'].append(dict(argv=list(args), ns=time.perf_counter_ns() - started,
                                        exit=proc.returncode, sourceSha256=digest(self.source)))
        require(not proc.stderr, ('stderr', args, proc.stderr[:500]))
        result = json.loads(proc.stdout)
        self.log['commands'][-1]['decision'] = result
        require(not list(self.folder.glob('gyeol-stage-*')), 'stage left behind')
        require(all(digest(p) == pin for p, pin in before.items()), 'an existing file changed')
        require(digest(self.rules) == self.info['policySha256'], 'policy changed')
        if reject:
            cause = result.get('cause', result)
            require(proc.returncode in (1, 2) and result['ok'] is result['certified'] is False and
                    cause.get('reason', cause.get('code')) == reject,
                    ('expected refusal', reject, proc.returncode, result))
            require(set(self.folder.iterdir()) == set(before), 'refusal published an artifact or receipt')
            if reject == 'S324':
                require(result['purpose'] == 'shipment' and result['trial'] == 0,
                        'incorrectly attributed cost')
                failure = cause['contractFailure']
                require(failure['reason'] == 'max_bytes' and failure['actual'] > failure['limit'] == 1,
                        ('wrong resource failure', cause))
            if reject == 'spec_mismatch':
                point = tuple(cause['inputs'])
                require(point in self.project.points(), ('invalid counterexample', point))
                expected = self.project.values(point)['main']
                require(cause['symbol'] == 'main' and cause['expected'] == expected and
                        cause['actual'] == expected + 1, ('incorrect witness', cause))
        else:
            require(proc.returncode == 0 and result['ok'] is result['certified'] is True and
                    result['scope'] == 'closed-scalar-v1' and result['command'] == args[0] and
                    result['policySha256'] == self.info['policySha256'],
                    ('expected certification', args, proc.returncode, result))
            if '-o' in args:
                path = self.folder / args[args.index('-o') + 1]
                require(digest(path) == result['artifactSha256'], 'wrong artifact')
            else:
                require(set(self.folder.iterdir()) == set(before), 'check published output')
        return result

    def accept(self, style, exports):
        source = self.project.source(style)
        self.source.write_bytes(source)
        image = self.folder / (style + self.project.name[-6:] + SUFFIX)
        receipt = self.folder / (image.name + '.gyeol.json')
        checked = self.invoke('check', self.source.name, '--json')
        built = self.invoke('build', self.source.name, '-o', image.name)
        raw = receipt.read_bytes()
        verified = self.invoke('verify', self.source.name, '-o', image.name)
        actual = digest(image)
        require(all(reply['imageSha256'] == actual for reply in (checked, built, verified)),
                'check/build/verify disagree')
        require(receipt.read_bytes() == raw and self.source.read_bytes() == source, 'input rewritten')
        rows = inspect_receipt(raw, self.project, source, self.info, actual)
        if exports:
            first = rows[0]
            for verb, name, pin in [('proof', 'claims.json', first['replay']['proofSha256']),
                                    ('object', 'code.obj', first['replay']['objectSha256']),
                                    ('header', 'code.h', first['headerSha256'])]:
                reply = self.invoke(verb, self.source.name, '-o', name)
                rechecked = self.invoke('verify', self.source.name, '-o', name, '--artifact', verb)
                require(rechecked['artifactSha256'] == pin and rechecked['imageSha256'] == actual,
                        ('artifact replay', verb))
                require(reply['artifactSha256'] == pin and reply['imageSha256'] == actual and
                        (self.folder / (name + '.gyeol.json')).read_bytes() == raw, ('export', verb))
            proof = run(self.folder, self.box / VERIFIER, 'claims.json', '--object', 'code.obj')
            require(proof.returncode == 0 and not proof.stderr and
                    json.loads(proof.stdout)['objectCompared'] is True, 'object proof failed')
        values = execute_image(self.folder, image, self.project)
        self.log['runs'].append(dict(style=style, sourceSha256=sha(source), imageSha256=actual,
                                     receiptSha256=sha(raw), values=values,
                                     staticCost=[r['staticCost'] for r in rows]))
        return values

    def refuse(self, label, body, reason):
        self.source.write_bytes(body)
        self.invoke('build', self.source.name, '-o', label + self.project.name[-6:] + SUFFIX, reject=reason)
        require(self.source.read_bytes() == body, 'rejected input changed')


def exercise(tools, report, path, previous):
    projects = generate(bytes.fromhex(report['seed']), report['index'], report['lane'])
    pins = report['frozen']
    with tempfile.TemporaryDirectory(prefix='trial-', dir=path.parent) as tmp:
        home = Path(tmp)
        original = None
        for i, project in enumerate(projects):
            # Issue only the in-memory intent. No project path is used as an
            # approval source, and there is no external fixture input.
            approval = project.policy()
            intent = home / f'intent{i}.json'
            intent.write_bytes(approval)
            box = home / f'install{i}'
            if previous:
                require(i < len(previous['revisions']), 'no prior issuance to replay, use --regression')
            nonce = previous['revisions'][i]['installation']['challenge'] if previous else None
            info = issue(tools / CC, HOST, box, intent, sha(approval), nonce)
            require(info['sha256'][CC] == pins['compiler'] and info['sha256'][VERIFIER] == pins['verifier']
                    and info['policySha256'] == sha(approval), 'installation drift')
            if previous:
                require(info == previous['revisions'][i]['installation'], 'replay drift')
            log = dict(installation=info, policy=json.loads(approval), commands=[], runs=[])
            report['revisions'].append(log)
            save(path, report)
            trial = Trial(home / f'work{i}', box, info, project, log)
            if project.lane == 'byte-budget':
                trial.refuse('over', project.source(), 'S324')
            elif not i:
                original = trial.accept('direct', exports=True)
                require(trial.accept('alternate', exports=False) == original, 'metamorphic mismatch')
                for label, reason in project.controls().items():
                    trial.refuse(label, project.source(label), reason)
            else:
                trial.refuse('stale', projects[0].source(), 'constant_mismatch')
                revised = trial.accept('alternate', exports=False)
                require(revised != original, 'changed requirement has no observable effect')
            for binary in (CC, VERIFIER, BROKER):
                require(digest(box / binary) == info['sha256'][binary], 'installed tool changed')
    require(freeze(tools) == pins, 'candidate changed during trial')
    if previous:
        for replayed, prior in zip(report['revisions'], previous['revisions'], strict=True):
            require(replayed['runs'] == prior['runs'], 'replay changed images, receipts or results')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--tools', type=Path, required=True, help=f'Frozen directory with {CC} and {VERIFIER}')
    cli.add_argument('--out', type=Path, required=True, help='New, private evidence directory')
    cli.add_argument('--lane', choices=LANES)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument('--cases', type=int)
    mode.add_argument('--continuous', action='store_true', help='Stop on first failure or interruption')
    mode.add_argument('--replay', type=Path, help='Single saved case, same candidate only')
    mode.add_argument('--regression', type=Path, help='Same generated inputs on a new candidate')
    args = cli.parse_args()
    if args.cases is not None and args.cases < 1:
        cli.error('--cases must be positive')
    record = args.replay or args.regression
    if record and args.lane:
        cli.error('the saved case already binds the lane')
    tools = args.tools.resolve(strict=True)
    frozen = freeze(tools)
    previous = None
    lane = args.lane or 'grammar'
    indexes = count() if args.continuous else range(args.cases or 4)
    mode_name = 'fresh'
    if record:
        saved = json.loads(record.read_bytes())
        grammar = 'tests/nmh_grammar.py'
        require(saved['schema'] == SCHEMA and
                saved['frozen']['inputs'][grammar] == frozen['inputs'][grammar], 'different grammar')
        indexes, lane = [saved['index']], saved['lane']
        projects = generate(bytes.fromhex(saved['seed']), saved['index'], lane)
        require(0 < len(saved['revisions']) <= len(projects), 'invalid revision count')
        for i, revision in enumerate(saved['revisions']):
            require(revision['installation']['policySha256'] == sha(projects[i].policy()),
                    'changed generated policy')
        mode_name = 'regression'
        if args.replay:
            require(saved['frozen'] == frozen, 'different candidate or harness')
            previous = saved
            mode_name = 'replay'
    stopping = False

    def request_stop(signum, frame):
        nonlocal stopping
        stopping = True

    if args.continuous:
        # Finish the in-flight CLI and record its outcome before stopping.
        signal.signal(signal.SIGINT, request_stop)
        signal.signal(signal.SIGTERM, request_stop)
    out = args.out.resolve()
    out.mkdir(parents=True, mode=0o700)
    status = dict(schema=SCHEMA, mode=mode_name, lane=lane,
                  frozen=frozen, continuous=args.continuous, completed=0, programs=0,
                  runtimePoints=0, rejectedBuilds=0, guardChecks=0, ok=False)
    save(out / 'summary.json', status)
    for index in indexes:
        require(freeze(tools) == frozen, 'candidate changed before draw')
        seed = saved['seed'] if record else secrets.token_hex(32)
        report = dict(schema=SCHEMA, mode=status['mode'], seed=seed, frozen=frozen, index=index,
                      lane=lane, revisions=[], ok=False)
        path = out / ('current.json' if args.continuous else f'case-{index}.json')
        save(path, report)
        try:
            exercise(tools, report, path, previous)
            report['ok'] = True
        except (Exception, KeyboardInterrupt) as error:
            report['error'] = repr(error)
            # Preserve textual inputs only. Replay always regenerates them.
            for project in generate(bytes.fromhex(seed), index, lane):
                folder = out / f'failed-{index}-r{project.revision}'
                folder.mkdir()
                (folder / 'gyeol.policy.json').write_bytes(project.policy())
                for label in ('direct', 'alternate', *project.controls()):
                    (folder / (label + '.gy')).write_bytes(project.source(label))
            raise
        finally:
            save(path, report)
        if args.continuous:
            path.replace(out / 'last.json')
        status['completed'] += 1
        for entry in report['revisions']:
            status['rejectedBuilds'] += sum(c['exit'] != 0 for c in entry['commands'])
            for result in entry['runs']:
                status['programs'] += 1
                status['runtimePoints'] += len(result['values'])
                status['guardChecks'] += 2 * (len(result['values'][0]) - 1)
        save(out / 'summary.json', status)
        print(HOST, status['mode'], lane, index, 'passed', flush=True)
        if stopping:
            status['interrupted'] = True
            save(out / 'summary.json', status)
            return 130
    status['ok'] = True
    save(out / 'summary.json', status)


if __name__ == '__main__':
    sys.exit(main())
