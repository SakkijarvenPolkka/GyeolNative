"""Windows worker CLI and image oracle. Run on an idle Windows x64 host."""
from contextlib import ExitStack
from pathlib import Path
import _winapi
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import argparse
import json
import shutil
import struct
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from parallel_linux import inputs
from parallel_tree import DETACHED, affinity_bits, measure, wait_handles
from parallel_win_faults import NAMES, build
from variants import invoke, root


def result(argv, work, ok=True, code=None):
    p = invoke(argv, work, code=0 if ok else 1)
    parsed = json.loads(p.stdout)
    assert parsed['ok'] is ok, (argv, p.stdout)
    if code is not None:
        assert parsed['code'] == code, (argv, p.stdout)
    return p.stdout


def command(compiler, jobs, output, src='test.gy', target='windows-x64'):
    options = [] if jobs is None else ['--jobs', str(jobs)]
    return [compiler, 'dev', 'build', *options, src, '-o', output, '--target', target]


def serial_comparisons(cc, ref, work):
    help_text = invoke([cc, '--help'], work).stdout
    for verb in ('build', 'build-many'):
        assert (verb + ' [--jobs N]').encode() in help_text and b'\0' not in help_text
    rejected = work / 'absent.exe'
    for n in ('', '0', '-1', '+1', '4x', '2.0', '\uff14', '9223372036854775808',
              '18446744073709551617'):
        result(command(cc, n, rejected), work, False, 'S500')
        assert not rejected.exists()
    result([cc, 'dev', 'build', '--jobs', '2', '--jobs', '3', 'test.gy', '-o', rejected],
           work, False, 'S500')
    assert not rejected.exists()
    runs = {
        'test': (['5'], 42), 'single': ([], 41), 'arith': (['3'], 41),
        'array': (['3'], 15), 'rec': (['3'], 12), 'affine': ([], 41),
        'contract': (['3'], 7), 'retry': (['3'], int((work/'retry.expected').read_bytes()))
    }
    # The internal entry cannot compile anything from arguments alone.
    for rank in ('0', '1', '9223372036854775808'):
        assert not invoke([cc, '--gyeol-worker', rank, '0', '0'], work, 1).stdout
    count = dict(invalidWorkerRequests=3, invalidOptions=10, wholeImages=0, programs=0, artifacts=0, diagnostics=0)
    for target in ('windows-x64', 'linux-x64'):
        for label, (args, expected) in runs.items():
            source = label + '.gy'
            base = work / f'{target}.{label}.ref.exe'
            log = result(command(ref, None, base, source, target), work)
            for jobs in (None, 1, 2, 4):
                out = work / f'{target}.{label}.{jobs}.exe'
                assert result(command(cc, jobs, out, source, target), work) == log
                assert out.read_bytes() == base.read_bytes(), out
                count['wholeImages'] += 1
                if target == 'windows-x64':
                    assert int(invoke([out, *args], work).stdout) == expected
                    count['programs'] += 1
        for timed in (False, True):
            multi = ['--timed'] if timed else []
            tail = ['first.gy', 'last.gy', '--target', target]
            base = work / f'{target}.multi.{timed}.base.exe'
            log = result([ref, 'dev', 'build-many', *multi, '-o', base, *tail], work)
            for jobs in (1, 2, 4):
                out = work / f'{target}.multi.{timed}.{jobs}.exe'
                assert result([cc, 'dev', 'build-many', '--jobs', str(jobs), *multi,
                               '-o', out, *tail], work) == log
                assert out.read_bytes() == base.read_bytes()
                count['wholeImages'] += 1
                if target == 'windows-x64' and not timed:
                    assert int(invoke([out, '5'], work).stdout) == 42
                    count['programs'] += 1
        for op in ('object', 'header', 'proof'):
            a = work / f'{target}.{op}.ref'
            b = work / f'{target}.{op}.new'
            log = result([ref, 'dev', op, 'contract.gy', '-o', a, '--target', target], work)
            assert result([cc, 'dev', op, 'contract.gy', '-o', b, '--target', target], work) == log
            assert a.read_bytes() == b.read_bytes()
            count['artifacts'] += 1
    for unit in ('bad.gy', 'wrong.gy'):
        error = result(command(ref, None, rejected, unit), work, False)
        assert not rejected.exists()
        for jobs in (1, 2, 4):
            assert result(command(cc, jobs, rejected, unit), work, False) == error
            assert not rejected.exists()
            count['diagnostics'] += 1
    tail = ['-o', rejected, 'first.gy', 'bad.gy']
    error = result([ref, 'dev', 'build-many', *tail], work, False)
    for n in ('1', '2', '4'):
        assert result([cc, 'dev', 'build-many', '--jobs', n, *tail], work, False) == error
        assert not rejected.exists()
        count['diagnostics'] += 1
    for op, unit, opts, valid in (('check', 'contract.gy', ['--json'], True),
                                  ('proof', 'wrong.gy', ['-o', rejected], False)):
        expect = result([ref, 'dev', op, unit, *opts], work, valid)
        assert result([cc, 'dev', op, unit, *opts], work, valid) == expect
        assert not rejected.exists()
        count['diagnostics'] += 1
    return count


def check_job(row, outputs, base):
    assert row['roots'] == len(outputs) and row['totalProcesses'] >= row['roots']
    assert row['activeProcesses'] == 0
    assert row['peakTreeCommit'] >= row['peakProcessCommit'] > 0
    for status, out in zip(row['results'], outputs, strict=True):
        assert status['exit'] == 0 and json.loads(status['stdout'])['ok'], row
        assert out.read_bytes() == base.read_bytes()
        assert status['peakWorkingSet'] > 0


def publication(cc, work, base):
    directory = work / 'wide \ud55c\uae00'
    directory.mkdir()
    outputs = [directory / f'program {i}.exe' for i in (1, 2)]
    pair = measure([command(cc, 2, f) for f in outputs], work, residents=True)
    check_job(pair, outputs, base)
    assert all(not p['stderr'] for p in pair['results'])
    assert pair['peakTreeCommit'] > pair['peakProcessCommit']
    assert pair['totalProcesses'] == 10 and pair['workingSets']['maxLive'] > 2
    target = directory / 'shared.exe'
    race = measure([command(cc, 2, target)]*2, work)
    assert race['roots'] == 2 and race['totalProcesses'] == 10
    assert sorted(p['exit'] for p in race['results']) == [0, 1]
    for p in race['results']:
        assert not p['stderr']
        msg = json.loads(p['stdout'])
        assert msg['ok'] if p['exit'] == 0 else msg['code'] == 'S503'
    assert target.read_bytes() == base.read_bytes()
    old = directory / 'preserve.exe'
    old.write_bytes(b'prior bytes')
    result(command(cc, 4, old), work, False, 'S503')
    assert old.read_bytes() == b'prior bytes'
    assert set(directory.iterdir()) == {*outputs, target, old}
    # The current compiler may itself be installed beneath a Unicode
    # path with spaces. Children must still use that precise module.
    relocated = directory / 'compiler copy.exe'
    rebuilt = directory / 'relocated.exe'
    shutil.copyfile(cc, relocated)
    moved = measure([command(relocated, 2, rebuilt)], work)
    check_job(moved, [rebuilt], base)
    assert moved['workerProcesses'] == 4 and not moved['results'][0]['stderr']
    assert set(directory.iterdir()) == {*outputs, target, old, relocated, rebuilt}
    return dict(simultaneous=pair, sameName=race, movedCompiler=moved)


def interrupt(probe, work, old=False, options=()):
    # The variant stops after a partial launch, with all workers live,
    # or after half a private write. Only the test PID is terminated.
    directory = work / (probe.stem + ('-preserve' if old else '-empty'))
    directory.mkdir()
    target = directory / 'image.exe'
    if old:
        target.write_bytes(b'prior bytes')
    report = work / (directory.name+'.signal')
    count = {'cancel': 4, 'earlycancel': 1, 'partial': 0}[probe.stem]
    needed = 8*count if count else 1
    with ExitStack() as stack:
        marker = stack.enter_context(report.open('xb'))
        child = stack.enter_context(subprocess.Popen(
            command(probe, 4, target)+list(options), cwd=work, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=marker, creationflags=DETACHED))
        try:
            deadline = monotonic()+15
            while len(report.read_bytes()) < needed and child.poll() is None and monotonic() < deadline:
                sleep(.005)
            mark = report.read_bytes()
            assert child.poll() is None and len(mark) == needed, (probe, mark)
            if count:
                pids = struct.unpack('<'+'Q'*count, mark)
                assert len(set(pids)) == count and child.pid not in pids and min(pids)>0
            else:
                assert mark == b'P'
                pids = ()
            handles = wait_handles(stack, pids)
            assert target.exists() == old
            if old:
                assert target.read_bytes() == b'prior bytes'
        finally:
            if child.poll() is None:
                child.kill()
            stdout, _ = child.communicate(timeout=10)
        assert child.returncode != 0 and not stdout
        # The private job must terminate all children. No test code
        # terminates the children, and each probe would sleep for 30 s.
        for handle in handles:
            assert _winapi.WaitForSingleObject(handle, 5000) == 0
    assert set(directory.iterdir()) == ({target} if old else set())
    if old:
        assert target.read_bytes() == b'prior bytes'
    return dict(case=probe.stem, prior=old, coordinator=child.pid,
                exit=child.returncode, confirmedChildExits=list(pids))


def kill_completed(probe, folder, old, options=()):
    directory = folder / ('completed-prior' if old else 'completed-absent')
    directory.mkdir()
    image = directory / 'program.exe'
    if old:
        image.write_bytes(b'prior')
    row = measure([command(probe, 4, image)+list(options)], folder, completed=True)
    p, = row['results']
    assert row['activeProcesses'] == 0 and row['workerProcesses'] == 4
    assert p['exit'] == 1 and json.loads(p['stdout'])['code'] == 'S501'
    assert 'parallel worker failed before linking' in p['stdout']
    assert set(directory.iterdir()) == ({image} if old else set())
    if old:
        assert image.read_bytes() == b'prior'
    return dict(prior=old, coordinator=p['pid'], worker=row['terminatedWorker'],
                reply=json.loads(p['stdout']))


def decode(row, requested, expected=None, phases=(0, 1)):
    p, = row['results']
    records = list(struct.iter_unpack('<QQQQQ', bytes.fromhex(p['stderrHex'])))
    assert row['roots'] == 1 and row['totalProcesses'] == 1+len(records), row
    if not records:
        assert expected in (None, 1)
        return 1
    assert len(records) % len(phases) == 0
    n = len(records)//len(phases)
    assert 2 <= n <= requested
    if expected is not None:
        assert n == expected, (records, n, expected)
    for start, phase in enumerate(phases):
        entries = records[start*n:(start+1)*n]
        assert all(x[2] == phase and x[4] == n and x[3] > 1 for x in entries)
        assert [x[1] for x in entries] == list(range(1, n+1))
        pids = {x[0] for x in entries}
        assert len(pids) == n and p['pid'] not in pids and min(pids)>0
        # Collection in rank order differs from actual completion order.
        assert entries[0][3] > max(x[3] for x in entries[1:])
    return n


def fault_checks(cc, probes, work, base):
    allowed = affinity_bits()
    assert len(allowed) >= 4, 'worker checks require four permitted CPUs'
    rejected = work / 'fault.exe'
    for name in NAMES:
        if name in ('reorder', 'cancel', 'earlycancel', 'partial', 'completed'):
            continue
        exe = probes / (name + '.exe')
        out = work / (name + '-control.exe')
        result(command(exe, 1, out), work)
        assert out.read_bytes() == base.read_bytes()
        error = result(command(exe, 4, rejected), work, False, 'S501')
        assert not rejected.exists()
        detail = {'nomem': b'cannot allocate parallel build storage',
                  'launch': b'cannot start all parallel workers'}.get(
                      name, b'parallel worker failed before linking')
        assert detail in error, (name, error)
    rows = {}
    # This source really exceeds the inline budget. The typed
    # rejection leads back to ordinary checked compact instructions.
    # No second parallel pass can participate in that compact retry.
    retry = work / 'retry-observed.exe'
    row = measure([command(cc, 2, retry, 'retry.gy')], work)
    check_job(row, [retry], work / 'windows-x64.retry.ref.exe')
    assert row['workerProcesses'] == 2 and not row['results'][0]['stderr']
    rows['compactRetry'] = dict(workers=2, **row)
    exe = probes / 'reorder.exe'
    mask = allowed[0] | allowed[-1]
    system = len(affinity_bits(system_mask=True))
    rate = (20000+system-1)//system
    assert rate*system//10000 == 2
    cases = [
        ('two', 2, 2, {}), ('four', 4, 4, {}), ('five', 5, min(5, len(allowed)), {}),
        ('max', (1 << 63)-1, min(5, len(allowed)), {}),
        ('sparse', 4, 2, dict(mask=mask)), ('single', 4, 1, dict(mask=allowed[0])),
        ('quota', 4, 2, dict(rate=rate)),
        ('rootOnly', 4, 1, dict(process_count=1)),
        ('twoChildren', 4, 2, dict(process_count=3)),
        ('job', 4, None, dict(job_bytes=64 << 20)),
        ('process', 4, None, dict(process_bytes=64 << 20)),
    ]
    for name, jobs, expected, kwargs in cases:
        out = work / (name + '-trace.exe')
        row = measure([command(exe, jobs, out)], work, **kwargs)
        check_job(row, [out], base)
        n = decode(row, jobs, expected)
        if 'job_bytes' in kwargs or 'process_bytes' in kwargs:
            assert row['peakTreeCommit'] <= 64 << 20
            assert n < jobs
        rows[name] = dict(workers=n, **row)
    # This PE commits its stack, image and records before the entry
    # point. Distinguish a loader rejection from a reported compiler
    # failure. Job peaks can include the charge for a denied allocation.
    # Keep the actual observed peaks, including values above the limit.
    loader = measure([command(cc, 1, rejected)], work, job_bytes=24 << 20)
    p, = loader['results']
    # Both NT loader errors were seen on the same immutable image.
    # Verify that a job allocation actually reached the cap before
    # attributing the empty streams to a resource refusal.
    loader_errors = {0xc000012d: 'STATUS_COMMITMENT_LIMIT',
                     0xc000009a: 'STATUS_INSUFFICIENT_RESOURCES'}
    assert p['exit'] in loader_errors and not p['stdout'] and not p['stderr'], loader
    assert loader['peakTreeCommit'] >= loader['jobLimit'] == 24 << 20
    assert loader['workerProcesses'] == 0
    loader['loaderStatus'] = loader_errors[p['exit']]
    assert not rejected.exists() and loader['activeProcesses'] == 0
    rows['loaderFailure'] = loader
    # The loader can run at 48 MiB. The 35 MB context cannot fit.
    for jobs in (1, 4):
        exhausted = measure([command(cc, jobs, rejected)], work, job_bytes=48 << 20)
        p, = exhausted['results']
        assert p['exit'] == 1 and json.loads(p['stdout'])['code'] == 'S501', exhausted
        assert not rejected.exists() and exhausted['activeProcesses'] == 0
        rows['hardFailure'+str(jobs)] = exhausted
    stops = []
    for case in ('cancel', 'earlycancel', 'partial'):
        for prior in (False, True):
            stops.append(interrupt(probes / (case + '.exe'), work, prior))
    forced = [kill_completed(probes / 'completed.exe', work, old) for old in (False, True)]
    return rows, stops, forced


def run(cc, ref, folder, probes=None, faults=False, cache=False):
    folder.mkdir()
    for name, data in inputs().items():
        (folder/name).write_bytes(data)
    totals = serial_comparisons(cc, ref, folder)
    base = folder / 'windows-x64.test.ref.exe'
    info = dict(comparisons=totals, publication=publication(cc, folder, base))
    if probes or faults:
        if not probes:
            probes = folder / 'probes'
            probes.mkdir()
            build(cc, probes)
        rows, stops, forced = fault_checks(cc, probes, folder, base)
        info.update(admission=rows, stops=stops, forcedWorkers=forced,
                    variants=list(NAMES), interruptions=len(stops))
    if cache:
        from parallel_windows_cache import verify
        info['cache'] = verify(cc, ref, folder/'cache', probes)
    return info


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--reference', type=Path, required=True)
    launch = parser.add_mutually_exclusive_group()
    launch.add_argument('--faults', action='store_true')
    launch.add_argument('--probes', type=Path)
    parser.add_argument('--cache', action='store_true', help='test after integrating incremental support')
    parser.add_argument('--out', type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error('assertions must be enabled')
    if args.out:
        data = run(args.compiler.resolve(), args.reference.resolve(), args.out.resolve(),
                   args.probes.resolve() if args.probes else None, args.faults, args.cache)
        (args.out/'results.json').write_text(json.dumps(data, indent=2)+'\n', 'utf8')
    else:
        with TemporaryDirectory(prefix='win-worker-', dir=root/'build') as temp:
            data = run(args.compiler.resolve(), args.reference.resolve(), Path(temp)/'work',
                       args.probes.resolve() if args.probes else None, args.faults, args.cache)
    print(json.dumps(data))
