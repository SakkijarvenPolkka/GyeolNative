"""Measure matched no-cache, empty-cache and cache-hit certified CLI builds.

Run from native with a trusted, previously issued installation. The benchmark
never issues a policy, executes the submitted program or evicts OS caches.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bootstrap'))
from certify import HOST, PLATFORMS, digest

COMPILER, VERIFIER, BROKER, _ = PLATFORMS[HOST]
MODES = ('off', 'cold', 'warm')
CACHE = 'snapshot.gic'
IMAGE = 'output.exe' if os.name == 'nt' else 'output'
POLICY = 'gyeol.policy.json'


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def order(index):
    # Rotate first position, then reverse. Each full cycle covers all orders.
    cycle, start = divmod(index, len(MODES))
    sequence = MODES[::-1] if cycle % 2 else MODES
    return sequence[start:] + sequence[:start]


def summarize(rounds):
    require(rounds, 'no measurements')
    series = {mode: [] for mode in MODES}
    for i, rows in enumerate(rounds):
        require(tuple(r['mode'] for r in rows) == order(i), 'missing or misordered samples')
        for row in rows:
            value = row['wallNs']
            require(row['validated'] is True and type(value) is int and value > 0, 'invalid sample')
            series[row['mode']].append(value)

    def spread(values):
        middle = statistics.median(values)
        return dict(median=middle, min=min(values), max=max(values),
                    mad=statistics.median(abs(v-middle) for v in values))

    paired = {}
    for test, base in [('warm', 'cold'), ('warm', 'off'), ('cold', 'off')]:
        times = list(zip(series[test], series[base]))
        deltas = [a-b for a, b in times]
        paired[test + '/' + base] = dict(
            ratio=spread([a/b for a, b in times]), deltaNs=spread(deltas),
            slower=sum(d > 0 for d in deltas), faster=sum(d < 0 for d in deltas),
            ties=deltas.count(0))
    return dict(rounds=len(rounds), wallNs={k: spread(v) for k, v in series.items()}, paired=paired)


def snapshot(path):
    if not path.exists():
        return None
    return dict(sha256=digest(path), bytes=path.stat().st_size)


def check_cache(mode, reply, before, after):
    engine = reply['developmentEngine']
    present = reply['cacheSnapshotPresent']
    if mode == 'off':
        require(engine is None and present is None and before is None and after is None,
                'unexpected cache activity in off mode')
        return
    require(mode in ('cold', 'warm') and present is True and after and after['bytes'] > 0,
            'missing cache publication')
    require(engine['ok'] is True and engine['certified'] is False and engine['mode'] == 'development',
            'unexpected incremental engine')
    state = engine['incremental']['cache']
    if mode == 'cold':
        require(before is None and state == 'written', 'expected a fresh snapshot')
    else:
        require(before == after and state == 'hit', 'expected an unchanged snapshot and an actual hit')


def benchmark(tools, source, out, count, report):
    install = tools / 'installation.json'
    info = json.loads(install.read_bytes())
    require(info['schema'] == 'gyeol.installation' and info['version'] == 1 and info['target'] == HOST,
            'expected a host installation')
    for name in (COMPILER, VERIFIER, BROKER):
        require(digest(tools / name) == info['sha256'][name], 'installation hash mismatch')
    original = source.read_bytes()
    policy = source.with_name(POLICY).read_bytes()
    require(sha256(policy).hexdigest() == info['policySha256'], 'policy differs from installation')
    report.update(sourceSha256=sha256(original).hexdigest(), policySha256=info['policySha256'],
                  installationSha256=digest(install), tools=info['sha256'], runnerSha256=digest(Path(__file__)),
                  host=HOST, platform=platform.platform(), cpu=platform.machine(), python=platform.python_version(),
                  requestedRounds=count, timer='perf_counter_ns: fresh certified CLI process through exit',
                  osCache='retained', setup=[], rounds=[])

    def invoke(work, argv, row):
        cmd = [tools / COMPILER, *argv]
        row['args'] = argv
        start = perf_counter_ns()
        proc = subprocess.run(cmd, cwd=work, input=b'', capture_output=True, timeout=180)
        row.update(wallNs=perf_counter_ns()-start, exit=proc.returncode)
        if proc.stderr:
            row['stderr'] = proc.stderr.decode('utf-8', errors='replace')
        reply = row['reply'] = json.loads(proc.stdout)
        require(not proc.stderr and proc.returncode == 0, 'CLI refused ' + argv[0])
        require(reply['ok'] is True and reply['certified'] is True and reply['command'] == argv[0]
                and reply['scope'] == 'closed-scalar-v1' and reply['policySha256'] == info['policySha256'],
                'missing or mismatched certification')
        require(reply['artifactSha256'] == reply['imageSha256'] == digest(work / IMAGE),
                'reported image differs from build output')
        return reply

    def trial(mode, rows, reference=None):
        row = dict(mode=mode, validated=False)
        rows.append(row)
        with TemporaryDirectory(dir=out) as directory:
            work = Path(directory)
            (work / source.name).write_bytes(original)
            (work / POLICY).write_bytes(policy)
            cache = work / CACHE
            if mode == 'warm':
                cache.write_bytes(reference[2])
            argv = ['build', source.name, '-o', IMAGE]
            if mode != 'off':
                argv += ['--incremental', CACHE]
            row['before'] = snapshot(cache)
            reply = invoke(work, argv, row)
            row['after'] = snapshot(cache)
            check_cache(mode, reply, row['before'], row['after'])
            receipt = work / (IMAGE + '.gyeol.json')
            image, evidence = (work / IMAGE).read_bytes(), receipt.read_bytes()
            row.update(imageSha256=sha256(image).hexdigest(), receiptSha256=sha256(evidence).hexdigest())
            if reference is None:
                # One independent replay outside all timed rounds. Require exact
                # identity with this verified image AND receipt for every sample.
                record = json.loads(evidence)
                expected = dict(schema='gyeol.project-receipt', version=1, target=HOST,
                                scope=reply['scope'], imageSha256=row['imageSha256'],
                                policySha256=info['policySha256'], challenge=info['challenge'],
                                compilerSha256=info['sha256'][COMPILER], verifierSha256=info['sha256'][VERIFIER],
                                sourceSha256=report['sourceSha256'])
                require(record['requiresTrustedReplay'] is True and
                        all(record[k] == v for k, v in expected.items()), 'receipt identity mismatch')
                replay = dict(mode='verify', validated=False)
                rows.append(replay)
                verdict = invoke(work, ['verify', source.name, '-o', IMAGE], replay)
                require(verdict['imageSha256'] == row['imageSha256'] and receipt.read_bytes() == evidence,
                        'independent replay mismatch')
                replay['validated'] = True
                row['validated'] = True
                return image, evidence, cache.read_bytes()
            require((image, evidence) == reference[:2], 'image or receipt differs from verified reference')
            row['validated'] = True

    reference = trial('cold', report['setup'])
    for i in range(count):
        rows = []
        report['rounds'].append(rows)
        for mode in order(i):
            trial(mode, rows, reference)
    require(source.read_bytes() == original and source.with_name(POLICY).read_bytes() == policy
            and digest(install) == report['installationSha256'], 'inputs changed during benchmark')
    report.update(summary=summarize(report['rounds']), ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tools', type=Path, required=True, help='trusted installation directory')
    parser.add_argument('--source', type=Path, required=True, help='one .gy with adjacent gyeol.policy.json')
    parser.add_argument('--rounds', type=int, default=6, help='matched triples, six balances all positions')
    parser.add_argument('--out', type=Path, required=True, help='new directory for report.json')
    args = parser.parse_args()
    if args.rounds <= 0 or args.source.suffix != '.gy':
        parser.error('expected positive rounds and a .gy source')
    out = args.out.resolve()
    out.mkdir()
    report = dict(schema='gyeol.certified-cache-benchmark', version=1, ok=False)
    try:
        benchmark(args.tools.resolve(strict=True), args.source.resolve(strict=True), out, args.rounds, report)
    except (ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as exc:
        report['error'] = str(exc)
    finally:
        with (out / 'report.json').open('x', encoding='utf-8') as stream:
            json.dump(report, stream, sort_keys=True, indent=2)
            stream.write('\n')
    print(json.dumps(dict(ok=report['ok'], report=str(out / 'report.json'),
                          summary=report.get('summary'), error=report.get('error'))))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
