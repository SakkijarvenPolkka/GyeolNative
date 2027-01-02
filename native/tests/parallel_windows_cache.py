"""Optional G03 integration oracle. Run via parallel_windows.py --cache."""
import json
from parallel_linux import inputs
from parallel_tree import measure
from parallel_windows import check_job, command, decode, interrupt, kill_completed, result
from variants import invoke


def cached(cc, n, output, state, src='test.gy', target='windows-x64'):
    return command(cc, n, output, src, target)+['--incremental', state]


def sequence(cc, ref, folder, target, proof=False, many=False):
    folder.mkdir()
    data = inputs()
    live = folder/'live.gy'
    (folder/'last.gy').write_bytes(data['last.gy'])
    counts = (1, 2, 4)
    states = [folder/f'state-{n}' for n in counts]
    if many:
        names = ('first.gy', 'first-edit.gy', 'bad.gy')
    elif proof:
        names = ('contract.gy', 'proof-edit.gy', 'proof-wrong.gy')
    else:
        names = ('test.gy', 'edited.gy', 'wrong.gy')

    def call(compiler, n, output, state=None):
        if many:
            args = [] if n is None else ['--jobs', str(n)]
            args = [compiler, 'dev', 'build-many', *args, '--timed', '-o', output, 'live.gy',
                    'last.gy', '--target', target]
        else:
            args = command(compiler, n, output, 'live.gy', target)
        if state:
            args += ['--incremental', state]
        return args

    reports = {}
    for phase, name in zip(('cold', 'edit'), names):
        live.write_bytes(data[name])
        base = folder/(phase+'-reference.exe')
        result(call(ref, None, base), folder)
        trace = []
        for n, path in zip(counts, states, strict=True):
            image = folder/f'{phase}{n}.exe'
            response = result(call(cc, n, image, path), folder)
            trace.append(response)
            assert image.read_bytes() == base.read_bytes()
            if target == 'windows-x64' and not many:
                args = ('2', 7 if phase == 'edit' else 5) if proof else ('5', 41 if phase == 'edit' else 42)
                assert int(invoke([image, args[0]], folder).stdout) == args[1]
        assert len(set(trace)) == 1 and len({p.read_bytes() for p in states}) == 1
        stats = json.loads(trace[0])['incremental']
        assert stats['cache'] == 'written', stats
        if phase == 'edit':
            if proof:
                assert stats['reusedProofs'] == 1, stats
            elif not many:
                assert stats['reusedBodies'] == 2, stats
        reports[phase] = stats
        original = states[0].read_bytes()
        assert original
        for n, path in zip(counts, states[1:]+states[:1], strict=True):
            image = folder/f'{phase}{n}-hit.exe'
            response = result(call(cc, n, image, path), folder)
            assert json.loads(response)['incremental']['cache'] == 'hit'
            assert image.read_bytes() == base.read_bytes() and path.read_bytes() == original
    live.write_bytes(data[names[-1]])
    target_path = folder/'rejected.exe'
    err = result(call(ref, None, target_path), folder, False)
    assert not target_path.exists()
    for n, path in zip(counts, states, strict=True):
        response = result(call(cc, n, target_path, path), folder, False)
        assert response == err and not target_path.exists()
        assert path.read_bytes() == original
    if proof:
        assert json.loads(err)['code'] == 'S324'
    reports['rejection'] = json.loads(err)
    return reports


def concurrent(cc, work, base):
    folder = work/'shared'
    folder.mkdir()
    outputs, state = [folder/f'p{n}.exe' for n in (1, 2)], folder/'shared.gic'
    row = measure([cached(cc, jobs, path, state)
                   for jobs, path in zip((2, 4), outputs, strict=True)], work, residents=True)
    check_job(row, outputs, base)
    assert row['roots'] == 2 and row['workerProcesses'] in (2, 4, 6)
    assert all(not p['stderr'] for p in row['results'])
    before = state.read_bytes()
    assert before and set(folder.iterdir()) == {*outputs, state}
    hit = folder/'hit.exe'
    message = result(cached(cc, 1, hit, state), work)
    assert json.loads(message)['incremental']['cache'] == 'hit'
    result(cached(cc, 4, hit, state), work, False, 'S503')
    assert hit.read_bytes() == base.read_bytes() and state.read_bytes() == before
    assert set(folder.iterdir()) == {*outputs, state, hit}
    return row


def negative(probes, work, base):
    folder = work/'faults'
    folder.mkdir()
    data = inputs()
    live = work/'live.gy'
    names = ('empty', 'short', 'status', 'launch', 'late', 'nomem', 'page',
             'mapping', 'identity', 'spurious')
    for name in names:
        directory = folder/name
        directory.mkdir()
        probe = probes/(name+'.exe')
        state, target = directory/'state', directory/'image.exe'
        live.write_bytes(data['test.gy'])
        ok = folder/(name+'-base.exe')
        message = result(cached(probe, 1, ok, state, 'live.gy'), work)
        assert json.loads(message)['incremental']['cache'] == 'written'
        assert ok.read_bytes() == base.read_bytes()
        prior = state.read_bytes()
        live.write_bytes(data['edited.gy'])
        result(cached(probe, 4, target, state, 'live.gy'), work, False, 'S501')
        assert set(directory.iterdir()) == {state} and state.read_bytes() == prior
        live.write_bytes(data['test.gy'])
        message = result(cached(probe, 4, target, state, 'live.gy'), work)
        assert json.loads(message)['incremental']['cache'] == 'hit'
        assert target.read_bytes() == base.read_bytes() and state.read_bytes() == prior
    order = folder/'ordered.exe'
    row = measure([cached(probes/'reorder.exe', 4, order, folder/'ordered.gic')], work)
    check_job(row, [order], base)
    assert decode(row, 4, 4, (1,)) == 4
    # The cache owner deliberately measures the tracked ranges serially.
    # The row and extent controls run in the untracked CLI fixture.
    for name in ('cancel', 'earlycancel', 'partial'):
        probe = probes/(name+'.exe')
        state = folder/(name+'.gic')
        control = folder/(name+'-first.exe')
        result(cached(probe, 1, control, state), work)
        assert control.read_bytes() == base.read_bytes()
        prior = state.read_bytes()
        # A changed build must reach the worker. An unchanged one must
        # exercise the shared publication protocol on the cache hit.
        src = work/'test.gy'
        if name in ('cancel', 'earlycancel'):
            src.write_bytes(data['edited.gy'])
        for old in (False, True):
            interrupt(probe, work, old, ['--incremental', state])
            assert state.read_bytes() == prior
        src.write_bytes(data['test.gy'])
    probe = probes/'completed.exe'
    snapshot = folder/'completed.gic'
    src = work/'test.gy'
    result(cached(probe, 1, folder/'completed-first.exe', snapshot), work)
    prior = snapshot.read_bytes()
    src.write_bytes(data['edited.gy'])
    forced = []
    for old in (False, True):
        forced.append(kill_completed(probe, work, old, ['--incremental', snapshot]))
        assert snapshot.read_bytes() == prior
    src.write_bytes(data['test.gy'])
    return dict(oldSnapshotPreserved=len(names), interrupted=6, forcedWorkers=forced, resolving=row)


def verify(cc, ref, work, probes):
    work.mkdir()
    for name, data in inputs().items():
        (work/name).write_bytes(data)
    info = {}
    for target in ('windows-x64', 'linux-x64'):
        for variant in ('body', 'proof', 'many'):
            label = target+'-'+variant
            info[label] = sequence(cc, ref, work/label, target,
                                   proof=variant == 'proof', many=variant == 'many')
    base = work/'windows-x64-body'/'cold-reference.exe'
    info['concurrent'] = concurrent(cc, work, base)
    if probes:
        info['faults'] = negative(probes, work, base)
    return info
