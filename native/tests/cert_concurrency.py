"""End-to-end cooperative writers. Only paths under a fresh fixture are used."""
import argparse
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

WIN = os.name == 'nt'
SOURCE = Path(__file__).resolve().parents[1] / 'examples' / 'certified-bill'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def run(tools, root):
    manifest = json.loads((tools / 'installation.json').read_bytes())
    assert manifest['target'] == ('windows-x64' if WIN else 'linux-x64')
    assert all(digest(tools / k) == v for k, v in manifest['sha256'].items())
    cc = tools / ('gyeol.exe' if WIN else 'gyeol-linux-x64')
    root.mkdir(parents=True)
    results = []
    for shared in (False, True):
        work = root / ('shared' if shared else 'separate')
        work.mkdir()
        for f in ('bill.gy', 'gyeol.policy.json'):
            shutil.copyfile(SOURCE / f, work / f)
        assert digest(work / 'gyeol.policy.json') == manifest['policySha256']
        (work / '기록').mkdir()
        names = ['기록/Å 계산.gic', '기록/다른 계산.gic']
        if shared:
            names[1] = '.\\기록\\å 계산.gic' if WIN else './' + names[0]
        products = [s + ('.exe' if WIN else '') for s in ('first', 'second')]

        def argv(i):
            return [cc, 'build', 'bill.gy', '-o', products[i], '--incremental', names[i]]

        for round_id in range(2):
            before = {p.name: digest(p) for p in (work / '기록').iterdir()}
            decisions = []
            peak = 0
            active = set()
            with ExitStack() as scope:
                jobs = []
                start = time.monotonic()
                for i in range(2):
                    jobs.append(scope.enter_context(subprocess.Popen(
                        argv(i), cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE)))
                while any(p.poll() is None for p in jobs):
                    assert time.monotonic() - start < 120, 'writer timeout'
                    observed = {p.parent.name for p in work.glob('gyeol-stage-*/original.gy')}
                    peak = max(peak, len(observed))
                    active.update(observed)
                    time.sleep(.002)
                elapsed = time.monotonic() - start
                for p in jobs:
                    out, err = p.communicate()
                    assert not p.returncode and not err, (p.args, p.returncode, out, err)
                    answer = json.loads(out)
                    assert answer['ok'] and answer['certified'] and answer['cacheSnapshotPresent']
                    assert answer['policySha256'] == manifest['policySha256']
                    assert 'recoveredStage' not in answer
                    decisions.append(answer['cacheStatus'])
            assert not list(work.glob('gyeol-stage-*')) and not list(work.glob('gyeol-recovered-*'))
            assert len(active) == (1 if shared else 2), (shared, peak, active)
            # Simultaneous active directories are counted separately from
            # processes. Scheduling is not a correctness assumption.
            if shared:
                assert peak == 1
            states = ['hit', 'hit'] if round_id else ['created', 'hit' if shared else 'created']
            assert sorted(decisions) == states, decisions
            after = {p.name: digest(p) for p in (work / '기록').iterdir()}
            assert len(after) == (1 if shared else 2)
            if round_id:
                assert after == before
            for extra in ('', '.gyeol.json'):
                assert len({digest(work / (s + extra)) for s in products}) == 1
            for dest in products:
                reply = subprocess.run([cc, 'verify', 'bill.gy', '-o', dest], cwd=work,
                                       capture_output=True, check=True, timeout=120)
                record = json.loads(reply.stdout)
                assert not reply.stderr and record['certified'] and record['ok']
                assert record['imageSha256'] == digest(work / dest)
                for units, discount in ((0, 0), (27, 4), (50, 7)):
                    raw = subprocess.check_output([work / dest, str(units), str(discount)],
                                                  cwd=work, timeout=15)
                    assert int(raw) == units * 17 + 500 - discount
            results.append(dict(shared=shared, warm=bool(round_id), decisions=decisions,
                                observedStages=sorted(active), maxLiveStages=peak,
                                elapsed=round(elapsed, 5), digests=after))
            products = ['next-' + name for name in products]
    report = dict(ok=True, host=manifest['target'], builds=8, independentReplay=8,
                  executed=24, observations=results)
    (root / 'result.json').write_bytes((json.dumps(report, indent=2) + '\n').encode())
    print(json.dumps(report))


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Assertions required')
    cli = argparse.ArgumentParser()
    cli.add_argument('--tools', required=True, type=Path)
    cli.add_argument('--out', required=True, type=Path)
    args = cli.parse_args()
    run(args.tools.resolve(), args.out.resolve())
