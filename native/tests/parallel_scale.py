"""Matched Windows CLI builds with exact Windows job peak commit.

The output directory must be new. Every filename is unique except the
edited input and the optional private snapshot. OS caches stay warm.
"""
from hashlib import sha256
from pathlib import Path
import argparse
import json
import statistics
import sys

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root/'bench'), str(root/'tests')]
from full_builds import make, execute, system
from parallel_tree import measure


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def shape(result):
    entries = {}
    for row in result:
        key = row['mode']+'.'+row['phase']
        entries.setdefault(key, []).append(row)
    summary = {}
    for key, group in entries.items():
        times = [x['wallNs']/1e6 for x in group]
        summary[key] = dict(n=len(group), medianMs=statistics.median(times),
                            rangeMs=[min(times), max(times)],
                            maxTreeCommitBytes=max(x['peakTreeCommit'] for x in group),
                            workerProcesses=sorted({x['workerProcesses'] for x in group}),
                            maxRootWorkingSetBytes=max(y['peakWorkingSet']
                                                       for x in group for y in x['results']))
    return summary


def sample(path, src, args, out, tag, step, phase, ops, out_hashes, log):
    idle0, total0 = system()
    row = measure([[path, 'build', *args[0], src.name, '-o', out.name, *args[1]]], out.parent)
    idle1, total1 = system()
    result, = row['results']
    row.update(mode=tag, phase=phase, sample=step, image=out.name,
               busyPct=100*(1-(idle1-idle0)/(total1-total0)) if total1 > total0 else None,
               source=digest(src), argv=[*args[0], *args[1]])
    row['sha256'] = digest(out) if out.is_file() else None
    log.write(json.dumps(row)+'\n')
    log.flush()
    assert result['exit'] == 0 and not result['stderr'] and json.loads(result['stdout'])['ok'], row
    assert row['roots'] == 1 and not row['activeProcesses'] and row['peakTreeCommit'] > 0
    children = row['workerProcesses']
    limit = int(args[0][-1]) if args[0] else 1
    if limit == 1 or (phase == 'noop' and args[1]):
        assert children == 0
    else:
        # Admission may differ between phases. A tracked build sizes
        # serially to keep the coordinator's recorded start positions.
        assert children != 1 and children <= limit*(1 if args[1] else 2)
    change = 1 if phase == 'cold' else 2
    assert out_hashes.setdefault(change, row['sha256']) == row['sha256'], out
    execute(out, ops, change)
    return row


def compare(folder, compilers, lines, cycles, jobs, cache):
    folder.mkdir()
    src = folder/'input.gy'
    before, after, ops = make(lines)
    assert before != after
    configs = [('baseline', 'baseline', None, False), ('default', 'compiler', None, False)]
    configs += [('jobs'+str(n), 'compiler', n, False) for n in jobs]
    if cache:
        configs += [('cache'+str(n), 'cache', n, True) for n in jobs]
    if 'released' in compilers:
        configs.append(('released', 'released', None, False))
    metadata = dict(lines=lines, operations=ops, inputs=[sha256(x).hexdigest() for x in (before, after)],
                    compilers={k:digest(v) for k,v in compilers.items()}, cycles=cycles,
                    modes=configs, fixture=digest(root/'bench/full_builds.py'))
    (folder/'inputs.json').write_text(json.dumps(metadata, indent=2)+'\n','utf8')
    hashes, rows = {}, []
    with (folder/'observations.jsonl').open('x', encoding='utf8') as log:
        for step in range(cycles):
            k = step % len(configs)
            order = configs[k:]+configs[:k]
            if (step//len(configs)) % 2:
                order.reverse()
            for tag, program, n, use_cache in order:
                opts = ['--jobs', str(n)] if n is not None else []
                snapshot = folder/f'{step}.{tag}.state'
                assert not snapshot.exists()
                tail = ['--incremental', snapshot.name] if use_cache else []
                for phase in ('cold', 'edit', 'noop'):
                    if phase != 'noop':
                        src.write_bytes(before if phase == 'cold' else after)
                    out = folder/f'{step}.{tag}.{phase}.exe'
                    assert not out.exists()
                    row = sample(compilers[program], src, (opts, tail), out, tag, step,
                                 phase, ops, hashes, log)
                    if use_cache:
                        report = json.loads(row['results'][0]['stdout'])['incremental']
                        assert report['cache'] == ('hit' if phase == 'noop' else 'written'), report
                        if phase == 'edit':
                            saved = digest(snapshot)
                        elif phase == 'noop':
                            assert digest(snapshot) == saved
                    rows.append(row)
    assert len(rows) == cycles*len(configs)*3 and len(set(hashes.values())) == 2
    # One fresh kernel job covers both *concurrent* builds. The aggregate
    # peak must be read from this job, never by summing separate maxima.
    names = [folder/'parallel-a.exe', folder/'parallel-b.exe']
    combined = measure([[compilers['compiler'], 'build', '--jobs', str(max(jobs)),
                         src.name, '-o', name.name] for name in names], folder, residents=True)
    assert combined['roots'] == 2 and combined['activeProcesses'] == 0
    assert combined['workerProcesses'] <= 4*max(jobs)
    assert combined['peakTreeCommit'] >= combined['peakProcessCommit'] > 0
    for name, outcome in zip(names, combined['results'], strict=True):
        assert outcome['exit'] == 0 and not outcome['stderr'] and json.loads(outcome['stdout'])['ok']
        assert digest(name) == hashes[2]
        execute(name, ops, 2)
    summary = dict(**metadata, hashes=hashes, summary=shape(rows), simultaneous=combined,
                   builds=len(rows)+2, executions=2*(len(rows)+2))
    (folder/'summary.json').write_text(json.dumps(summary, indent=2)+'\n', 'utf8')
    return summary


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for opt in ('baseline', 'compiler', 'out', 'cache', 'released'):
        cli.add_argument('--'+opt, type=Path, required=opt in ('baseline', 'compiler', 'out'))
    cli.add_argument('--lines', type=int, required=True)
    cli.add_argument('--cycles', type=int, required=True)
    cli.add_argument('--jobs', nargs='+', type=int, default=[1,2,4])
    args = cli.parse_args()
    if not __debug__ or args.cycles < 1 or len(set(args.jobs)) != len(args.jobs) or min(args.jobs) < 1:
        cli.error('enable assertions and supply positive cycles and unique positive jobs')
    binaries = {k:getattr(args, k).resolve(strict=True) for k in
                ('baseline','compiler','cache','released') if getattr(args,k)}
    print(json.dumps(compare(args.out.resolve(), binaries, args.lines, args.cycles,
                             args.jobs, args.cache is not None)))
