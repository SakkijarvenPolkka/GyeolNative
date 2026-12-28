"""Black-box snapshot durability checks for a native Gyeol compiler.

Run from native with python -I -B -S tests/cache_durability_g06.py
--compiler PATH --out NEW_DIRECTORY --suite storage|unlocked|race|interrupt|quota.
The quota suite requires Linux.
The strict storage probe requires a successful replacement while an old file
handle remains open. Some Windows volumes refuse the rename even if the reader
shares delete. Run unlocked separately to exercise the rest of the checks.
Files are private to a fresh directory and remain available for inspection.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import time
import traceback


WINDOWS = sys.platform == 'win32'
FLAGS = sp.CREATE_NO_WINDOW | sp.BELOW_NORMAL_PRIORITY_CLASS if WINDOWS else 0
TIMEOUT = 45


def require(condition, reason):
    if not condition:
        raise AssertionError(reason)


def digest(raw):
    return None if raw is None else hashlib.sha256(raw).hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, ('duplicate field', key))
        result[key] = value
    return result


def reply(row, states):
    require(row['exit'] == 0 and not row['stderr'], row)
    value = json.loads(row['stdout'], object_pairs_hook=unique)
    require(value.get('ok') is True, row)
    info = value.get('incremental')
    if not states:
        require('incremental' not in value, row)
        return None
    require(isinstance(info, dict) and info.get('cache') in states, row)
    for key in ('invalidated', 'reusedBodies', 'reusedProofs'):
        count = info.get(key)
        require(type(count) is int and count >= 0, row)
        if info['cache'] == 'hit':
            require(count == 0, row)
    return info['cache']


def rejection(row):
    require(row['exit'] == 1 and not row['stderr'], row)
    value = json.loads(row['stdout'], object_pairs_hook=unique)
    require(value.get('ok') is False and value.get('code'), row)
    return value


def pinned(path, sharing=7):
    # Request read, write and delete sharing for an ordinary observer.
    # Win32 may still reject MoveFileExW over the open file. The strict
    # retained-reader experiment is separate from the unlocked checks.
    if not WINDOWS:
        return path.open('rb')
    import ctypes as c
    from ctypes import wintypes as w
    import msvcrt
    kernel = c.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE)
    create.restype = w.HANDLE
    h = create(str(path), 0x80000000, sharing, None, 3, 0x80, None)
    if h == c.c_void_p(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(h, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        kernel.CloseHandle(w.HANDLE(h))
        raise
    return os.fdopen(fd, 'rb')


def read(path):
    try:
        with pinned(path) as stream:
            return stream.read()
    except FileNotFoundError:
        return None


class Timeline:
    """Every observable committed file must be a complete allowed generation."""
    def __init__(self, initial, finals):
        require(initial is None or initial, 'empty prior generation')
        require(finals and all(finals), 'missing reference bytes')
        self.initial = initial
        self.finals = tuple(finals)
        self.last = initial
        self.changes = [digest(initial)]
        self.samples = 0

    def observe(self, data):
        self.samples += 1
        if self.last == data:
            return
        require(data in self.finals, ('partial, missing or stale publication', digest(data)))
        self.last = data
        self.changes.append(digest(data))

    def finish(self, data):
        self.observe(data)
        require(data in self.finals, ('unpublished result', digest(data)))
        return dict(samples=self.samples, transitions=self.changes)


def output_first(view, previous, eligible):
    # Observe the cache first and the immutable outputs afterwards. A new
    # cache that is already public must have a matching artifact by now.
    if view != previous:
        require(any(view == generation and data == wanted
                    for generation, data, wanted in eligible),
                'cache visible before its artifact')


def attest_changes(changes, reported):
    # Each observed generation after the initial state needs its own
    # successful publisher. Polling can miss short-lived generations.
    pending = list(reported)
    for generation in changes[1:]:
        require(generation in pending, ('generation without a publisher', generation))
        pending.remove(generation)


def negative_controls():
    # No compiler output is patched or executed here. These byte strings
    # must never pass even if their sizes or their prefixes coincide.
    originals = (b'old-record', b'new-record')
    old, new = originals
    controls = [
        (None, [new[:-1], new]),
        (None, [b'bad-record']),
        (old, [None, new]),
        (old, [new, old]),
        (old, [old]),
        (None, [new, None]),
        (None, [new + b'\0']),
    ]
    for start, sequence in controls:
        trace = Timeline(start, [new])
        try:
            for entry in sequence:
                trace.observe(entry)
            trace.finish(sequence[-1])
        except AssertionError:
            continue
        raise AssertionError(('observer missed a bad publication', sequence))
    trace = Timeline(old, [new])
    trace.observe(old)
    trace.observe(new)
    require(trace.finish(new)['transitions'] == [digest(old), digest(new)], 'good publication')
    invalid = [
        '{"ok":true}',
        '{"ok":true,"incremental":{"cache":"unknown"}}',
        '{"ok":true,"incremental":{"cache":"hit","invalidated":1,"reusedBodies":0,"reusedProofs":0}}',
        '{"ok":false,"ok":true,"incremental":{"cache":"hit","invalidated":0,"reusedBodies":0,"reusedProofs":0}}',
    ]
    for raw in invalid:
        try:
            reply(dict(exit=0, stderr='', stdout=raw), ('hit',))
        except AssertionError:
            continue
        raise AssertionError(('observer accepted a false hit', raw))
    output_first(new, old, [(new, b'complete', b'complete')])
    for available in (None, b'stale'):
        try:
            output_first(new, old, [(new, available, b'complete')])
        except AssertionError:
            continue
        raise AssertionError('observer missed premature snapshot publication')
    attest_changes([None, 'b'], ['a', 'b'])
    phantom = [[None, 'b'], [None, 'a', 'a']]
    for keys in phantom:
        try:
            attest_changes(keys, ['a'])
        except AssertionError:
            continue
        raise AssertionError('observer admitted a publication without a writer')
    return len(controls) + len(invalid) + 2 + len(phantom)


class Audit:
    def __init__(self, compiler, out, baseline):
        self.cc = compiler
        self.out = out
        self.baseline = baseline
        self.counter = 0
        self.events = out / 'events.jsonl'
        self.checks = []
        self.builds = 0
        self.executions = 0

    def log(self, **fields):
        with self.events.open('a', encoding='utf8') as f:
            print(json.dumps(dict(ns=time.monotonic_ns(), **fields)), file=f)

    def path(self, name):
        self.counter += 1
        return self.out / ('%03d-%s.exe' % (self.counter, name))

    def args(self, sources, output, cache=None, issuer=None):
        inputs = [p.name for p in sources]
        if len(inputs) > 1:
            args = ['build-many', '-o', output.name, *inputs]
        else:
            args = ['build', inputs[0], '-o', output.name]
        if cache is not None:
            args.extend(['--incremental', str(cache.relative_to(self.out))])
        return [str(issuer or self.cc), *args]

    def start(self, args, *, file_cap=None):
        before_exec = child_file_limit(file_cap) if file_cap is not None else None
        proc = sp.Popen(args, cwd=self.out, stdin=sp.DEVNULL, stdout=sp.PIPE,
                        stderr=sp.PIPE, creationflags=FLAGS, preexec_fn=before_exec)
        self.log(start=proc.pid, argv=args, fileCap=file_cap)
        return proc

    def collect(self, proc):
        try:
            stdout, stderr = proc.communicate(timeout=TIMEOUT)
        except sp.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        row = dict(pid=proc.pid, exit=proc.returncode, argv=proc.args,
                   stdout=stdout.decode('utf8'), stderr=stderr.decode('utf8'))
        self.log(result=row)
        if proc.args[0] in (str(self.cc), str(self.baseline)):
            self.builds += 1
        else:
            self.executions += 1
        return row

    def run(self, args):
        return self.collect(self.start(args))

    def execute(self, exe, reference, expected):
        # Never run a damaged file or an output before full comparison.
        require(exe.read_bytes() == reference, ('executable mismatch', exe.name))
        for argument in (7, 19):
            row = self.run([str(exe), str(argument)])
            want = str(expected(argument)) + '\n'
            require(not row['stderr'] and row['exit'] == 0 and
                    row['stdout'].replace('\r\n', '\n') == want, (want, row))

    def clean(self, sources, expected, crosscheck=False):
        output = self.path('full')
        row = self.run(self.args(sources, output))
        reply(row, ())
        image = output.read_bytes()
        require(image, 'empty clean output')
        self.execute(output, image, expected)
        if crosscheck and self.baseline:
            original = self.path('baseline')
            reply(self.run(self.args(sources, original, issuer=self.baseline)), ())
            require(image == original.read_bytes(), 'baseline image differs')
            self.log(baselineMatch=original.name, full=output.name, sha=digest(image))
        return image

    def passed(self, case, **fields):
        self.log(verified=case, **fields)
        self.checks.append(case)

    def pair(self, label, sources, expected, cache, state, crosscheck=False):
        image = self.clean(sources, expected, crosscheck)
        before = read(cache) if not cache.is_dir() else None
        output = self.path('incremental')
        row = self.run(self.args(sources, output, cache))
        actual = read(output)
        self.log(compared=label, expected=digest(image), actual=digest(actual))
        require(actual == image, ('full and incremental artifacts differ', label))
        reply(row, (state,))
        self.execute(output, image, expected)
        after = read(cache) if not cache.is_dir() else None
        if state in ('hit', 'bypass'):
            require(before == after, ('cache was replaced', label))
        if state in ('written', 'hit'):
            require(after and after.endswith(image), ('snapshot lacks full artifact', label))
            if state == 'written':
                require(after != before, ('reported an absent update', label))
        self.passed(label, full=digest(image), output=output.name, cache=state,
                    prior=digest(before), snapshot=digest(after))
        return after


def storage(a, retain_reader=True):
    cache = a.out / 'state.gic'
    path = a.out / 'model.gy'
    sources = [path]
    def program(k):
        path.write_text('fn scale(x:i64)->i64{return x*3+' + str(k) + ';}\n'
                        'fn main(v:i64)->i64{return scale(v)+4;}\n', encoding='ascii', newline='\n')
        return lambda v: v*3+k+4
    old_fn = program(17)
    old = a.pair('missing', sources, old_fn, cache, 'written', crosscheck=True)
    a.pair('same inputs', sources, old_fn, cache, 'hit')
    new_fn = program(29)
    def replace():
        return a.pair('replace stale generation', sources, new_fn, cache, 'written', crosscheck=True)
    if retain_reader:
        with pinned(cache) as handle:
            current = replace()
            require(handle.read() == old, 'reader changed generation during replacement')
    else:
        current = replace()
    require(old != current, 'unchanged cache after a real edit')
    a.pair('hit after edit', sources, new_fn, cache, 'hit')
    source = path.read_bytes()
    offset = current.find(source)
    require(offset > 0, 'cannot locate original input in cold snapshot')
    require(int.from_bytes(current[8:16], 'little') == len(current),
            'unexpected snapshot envelope')
    sample = bytearray(current)
    def flipped(i):
        sample[i] ^= 0x08
        raw = bytes(sample)
        sample[i] ^= 0x08
        return raw

    cases = [('empty', b''), ('unrelated', b'unowned contents\n'),
             ('prefix', current[:7]), ('envelope', current[:16]),
             ('half', current[:len(current)//2]), ('short input', current[:offset+1]),
             ('last byte missing', current[:-1]), ('trailing garbage', current+b'\x00')]
    # Corrupt the declared length without constructing a large file.
    # Include a shortened payload whose envelope agrees with its size.
    for n in (2**31, 2**32, 2**63, 2**64-1):
        cases.append(('length ' + str(n), current[:8] + n.to_bytes(8, 'little') + current[16:]))
    n = len(current)-1
    cases.append(('short payload, consistent length', current[:8] + n.to_bytes(8, 'little') +
                  current[16:n]))
    for title, i in [('magic', 0), ('declared size', 8), ('first checksum', 16),
                     ('second checksum', 24), ('middle of payload', len(current)//2),
                     ('saved source', offset), ('artifact tail', -1)]:
        cases.append((title, flipped(i)))
    for i, (label, damaged) in enumerate(cases):
        replica = a.out / ('damaged-%02d.gic' % i)
        replica.write_bytes(damaged)
        a.pair('discard ' + label, sources, new_fn, replica, 'bypass')
        require(replica.read_bytes() == damaged, ('unknown bytes lost', label))

    if WINDOWS:
        # With share=0 the old entry cannot be opened. With share=1 it can be
        # read but a rename over it is disallowed. Neither can break a build.
        for share in (0, 1):
            folder = a.out / ('busy-%d' % share)
            folder.mkdir()
            busy = folder / 'cache.gic'
            busy.write_bytes(old)
            ref = a.clean(sources, new_fn)
            result = a.path('busy')
            with pinned(busy, share) as locked:
                reply(a.run(a.args(sources, result, busy)), ('bypass',))
                require(locked.read() == old, 'held file contents changed')
            require(busy.read_bytes() == old and list(folder.iterdir()) == [busy],
                    ('failed publish damaged the cache or leaked a sibling', share))
            a.execute(result, ref, new_fn)
            a.passed('busy cache %d' % share, old=digest(old), image=digest(ref))
            a.pair('unlock %d' % share, sources, new_fn, busy, 'written')
            a.pair('hit after unlock %d' % share, sources, new_fn, busy, 'hit')

    unavailable = a.out / 'unavailable'
    unavailable.mkdir()
    a.pair('directory in place of a file', sources, new_fn, unavailable, 'bypass')
    require(unavailable.is_dir() and not list(unavailable.iterdir()), 'directory changed')
    absent = a.out / 'no-parent' / 'cold.gic'
    a.pair('missing parent', sources, new_fn, absent, 'bypass')
    require(not absent.parent.exists(), 'implicit parent creation')
    replacement = a.out / 'usable.gic'
    clean = a.pair('fresh location after damage', sources, new_fn, replacement, 'written')
    require(clean == current, 'cold and refreshed snapshots disagree')
    a.pair('warm after damage', sources, new_fn, replacement, 'hit')

    path.write_text('fn main(v:i64)->i64{return undefined_name+v;}\n', encoding='ascii')
    errors = []
    for destination in (None, cache):
        out = a.path('invalid')
        errors.append(rejection(a.run(a.args(sources, out, destination))))
        require(not out.exists() and cache.read_bytes() == current, 'failure published files')
    require(errors[0] == errors[1], ('diagnostic mismatch', errors))
    a.passed('invalid edit preserves last generation', diagnostic=errors[0])
    new_fn = program(29)
    a.pair('restore input after rejection', sources, new_fn, cache, 'hit')

    # This is a valid hit but the user-owned destination already exists.
    existing = a.out / 'owned.exe'
    sentinel = b'keep this existing destination\n'
    existing.write_bytes(sentinel)
    for dest in (None, cache):
        value = rejection(a.run(a.args(sources, existing, dest)))
        require(value['code'] == 'S503' and existing.read_bytes() == sentinel and
                cache.read_bytes() == current, 'destination protection failed')
    a.passed('refuse to replace an existing artifact')
    a.pair('warm after destination conflict', sources, new_fn, cache, 'hit')


def workload(a, length, terms=(13, 29, 47)):
    # Every table entry contributes to the answer. This gives both writers
    # work to do after startup, without a synthetic delay in the compiler.
    values = [(i*37+23) % 251 for i in range(length)]
    total = sum(values)
    main = a.out / 'main.gy'
    main.write_bytes(('const T=[' + ','.join(map(str, values)) + '];\n'
                      'fn main(x:i64)->i64{return array_sum(T)+term(x);}\n').encode())
    projects = []
    for i, k in enumerate(terms):
        lib = a.out / ('part%d.gy' % i)
        lib.write_bytes(('fn term(x:i64)->i64{return x*5+' + str(k) + ';}\n').encode())
        sources = [lib, main]
        expected = lambda x, k=k: total + x*5 + k
        state = a.pair('generation %d' % i, sources, expected,
                       a.out / ('template%d.gic' % i), 'written', crosscheck=True)
        a.pair('validate generation %d' % i, sources, expected,
               a.out / ('template%d.gic' % i), 'hit')
        projects.append((sources, expected, state))
    require(len({p[2] for p in projects}) == len(projects), 'duplicate generation')
    return projects


def race(a):
    projects = workload(a, 32768)
    seed = projects[0][2]
    for label, writers, start, contested in [
        ('cold shared cache', (1, 1), None, False),
        ('replace shared cache', (1, 2), seed, False),
        ('exclusive artifact', (1, 2), seed, True),
    ]:
        cache = a.path('shared').with_suffix('.gic')
        if start:
            cache.write_bytes(start)
        refs = [a.clean(*projects[j][:2]) for j in writers]
        if writers[0] != writers[1]:
            require(refs[0] != refs[1], 'race references must differ')
        outputs = [a.path('output')]
        outputs.append(outputs[0] if contested else a.path('output'))
        views = {cache: Timeline(start, [projects[j][2] for j in writers])}
        for i, dest in enumerate(outputs):
            views[dest] = Timeline(None, refs if contested else [refs[i]])
        for path, view in views.items():
            require(read(path) == view.initial, ('unexpected initial state', path))
        prior_entries = set(a.out.iterdir())
        children = []
        try:
            for j, dest in zip(writers, outputs):
                children.append(a.start(a.args(projects[j][0], dest, cache)))
            require(all(c.poll() is None for c in children), 'no overlapping writers')
            deadline = time.monotonic() + TIMEOUT
            overlap = 0
            while True:
                alive = sum(c.poll() is None for c in children)
                if not alive:
                    break
                overlap += int(alive == 2)
                require(time.monotonic() < deadline, 'overlapping writers timed out')
                for path, view in views.items():
                    view.observe(read(path))
                output_first(views[cache].last, start,
                             [(projects[j][2], views[outputs[i]].last, refs[i])
                              for i, j in enumerate(writers)])
                time.sleep(.001)
            results = [a.collect(c) for c in children]
        finally:
            for proc in children:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()
        traces = {p.name: v.finish(read(p)) for p, v in views.items()}
        require(overlap, 'no observation during overlap')
        require(set(a.out.iterdir()) == prior_entries | set(views),
                'unexpected path created or lost during publication')
        ok = [i for i,r in enumerate(results) if r['exit'] == 0]
        require(len(ok) == (1 if contested else 2), ('writer exits', results))
        publishers = []
        states = []
        for i, row in enumerate(results):
            if i in ok:
                allowed = ('written',) if contested else ('written', 'bypass')
                if writers[0] == writers[1]:
                    allowed += ('hit',)
                states.append(reply(row, allowed))
                if states[-1] == 'written':
                    publishers.append(writers[i])
                a.execute(outputs[i], refs[i], projects[writers[i]][1])
            else:
                require(rejection(row)['code'] == 'S503', row)
        require(publishers, ('no cache publication', states))
        state = cache.read_bytes()
        owners = [j for j in publishers if state == projects[j][2]]
        require(owners, 'snapshot did not belong to a successful publishing writer')
        require(len(views[cache].changes) <= 1 + states.count('written'), 'snapshot oscillated')
        attest_changes(views[cache].changes, [digest(projects[j][2]) for j in publishers])
        if contested:
            require(len(views[outputs[0]].changes) == 2, 'artifact replaced twice')
        a.passed(label, observers=traces, overlappingSamples=overlap,
                 snapshots=states, generation=owners[0])
        a.pair(label + ' recovery', *projects[owners[0]][:2], cache, 'hit')


class Creation:
    """Observe the creation of a private sibling without opening it for writing."""
    def __init__(self, folder):
        self.folder = folder

    def __enter__(self):
        if WINDOWS:
            import ctypes as c
            from ctypes import wintypes as w
            self.kernel = k = c.WinDLL('kernel32', use_last_error=True)
            k.FindFirstChangeNotificationW.argtypes = (w.LPCWSTR, w.BOOL, w.DWORD)
            k.FindFirstChangeNotificationW.restype = w.HANDLE
            k.WaitForSingleObject.argtypes = (w.HANDLE, w.DWORD)
            k.FindCloseChangeNotification.argtypes = (w.HANDLE,)
            self.handle = k.FindFirstChangeNotificationW(str(self.folder), False, 1)
            if self.handle == c.c_void_p(-1).value:
                raise c.WinError(c.get_last_error())
        return self

    def wait(self, proc, existing):
        deadline = time.monotonic() + TIMEOUT
        while proc.poll() is None and time.monotonic() < deadline:
            if WINDOWS:
                result = self.kernel.WaitForSingleObject(self.handle, 25)
                if result == 0:
                    return True
                require(result == 258, ('directory watch failed', result))
            else:
                with os.scandir(self.folder) as entries:
                    if any(e.name != existing.name for e in entries):
                        return True
                time.sleep(.0002)
        return False

    def __exit__(self, *exc):
        if WINDOWS:
            require(self.kernel.FindCloseChangeNotification(self.handle), 'watch close failed')


def interrupt(a):
    original, replacement = workload(a, 65536, (13, 29))
    sources, expected, desired = replacement
    for label in ('before-artifact', 'during-snapshot'):
        folder = a.out / label
        folder.mkdir()
        cache = folder / 'state.gic'
        cache.write_bytes(original[2])
        clean = a.clean(sources, expected)
        output = a.path('interrupted')
        during = label == 'during-snapshot'
        with Creation(folder) as observer:
            child = a.start(a.args(sources, output, cache))
            try:
                if during:
                    observed = observer.wait(child, cache)
                else:
                    time.sleep(.01)
                    observed = child.poll() is None and not output.exists()
                # Only this Popen handle, for the compiler child that we just
                # created for our fresh fixture. Never signal an external PID.
                sent = observed and child.poll() is None
                if sent:
                    child.kill()
                result = a.collect(child)
            finally:
                if child.poll() is None:
                    child.kill()
                    child.communicate()
        state = read(cache)
        artifact = read(output)
        siblings = [p for p in folder.iterdir() if p != cache]
        prior = {p.name:digest(p.read_bytes()) for p in siblings}
        a.log(cut=label, signalRequested=sent, fileChange=observed, exit=result['exit'],
              cache=digest(state), output=digest(artifact), siblings=prior)
        require(artifact in (None, clean) and state in (original[2], desired),
                'torn artifact or cache after interruption')
        require(artifact is not None or state == original[2], 'cache published before artifact')
        if artifact is not None:
            a.execute(output, clean, expected)
        a.pair(label+' restart', sources, expected, cache, 'hit' if state == desired else 'written')
        require(cache.read_bytes() == desired, 'incorrect generation after restart')
        a.pair(label+' following hit', sources, expected, cache, 'hit')
        require({p.name:digest(p.read_bytes()) for p in folder.iterdir() if p != cache} == prior,
                'recovery touched an unrelated sibling')
        require(sent and result['exit'] == (1 if WINDOWS else -9),
                ('inconclusive interruption', label, result))
        require(state == original[2], 'missed the pre-commit window')
        if during:
            require(artifact == clean and len(siblings) == 1, 'missed the snapshot sibling')
        else:
            require(artifact is None and not siblings, 'missed the early interruption')
        a.passed(label, observedSiblings=prior)


def child_file_limit(cap):
    """Restrict this compiler child only. Do not raise inherited limits."""
    import resource
    soft, _ = resource.getrlimit(resource.RLIMIT_FSIZE)
    require(0 < cap and (soft == resource.RLIM_INFINITY or cap <= soft),
            ('inherited file-size limit too small', soft, cap))

    def bound():
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        resource.setrlimit(resource.RLIMIT_FSIZE, (cap, cap))
        if resource.getrlimit(resource.RLIMIT_FSIZE) != (cap, cap):
            raise RuntimeError('could not set child file-size limit')
    return bound


def quota_result(row, cap, prior, desired, current, leftovers):
    fits = len(desired) <= cap
    reply(row, ('written',) if fits else ('bypass',))
    require(current == (desired if fits else prior), 'incorrect generation at file-size limit')
    require(not leftovers, ('unexpected unpublished sibling', leftovers))


def quota(a):
    """Reproduce the two Linux SIGXFSZ cases, then check exact byte boundaries."""
    lib = a.out / 'math.gy'
    entry = a.out / 'run.gy'
    entry.write_bytes(b'fn main(n:i64)->i64{return transform(n)+2;}\n')
    sources = [lib, entry]
    lib.write_bytes(b'fn transform(x:i64)->i64{return x*5+11;}\n')
    old = a.pair('previous generation', sources, lambda n: n*5+13,
                 a.out/'old.gic', 'written', crosscheck=True)
    lib.write_bytes(b'fn transform(x:i64)->i64{return x*5-23;}\n')

    def expected(n):
        return n*5-21

    desired = a.pair('edited generation', sources, expected, a.out/'new.gic',
                     'written', crosscheck=True)
    require(old != desired and len(desired) > 131072, 'quota fixture does not exercise a short write')
    failures = []
    for name, prior, cap in [
        ('first', None, 131072), ('replace', old, 131072),
        ('one short', old, len(desired)-1), ('exact', old, len(desired)),
        ('one spare', old, len(desired)+1),
    ]:
        folder = a.out / name.replace(' ', '-')
        folder.mkdir()
        cache = folder / 'state.gic'
        if prior is not None:
            cache.write_bytes(prior)
        full = a.clean(sources, expected)
        require(len(full) < cap, ('control artifact exceeds file-size limit', name))
        output = a.path('limited')
        row = a.collect(a.start(a.args(sources, output, cache), file_cap=cap))
        state, artifact = read(cache), read(output)
        siblings = {p.name: digest(p.read_bytes()) for p in folder.iterdir() if p != cache}
        a.log(limitCase=name, cap=cap, wanted=len(desired), exit=row['exit'],
              prior=digest(prior), visible=digest(state), siblings=siblings,
              full=digest(full), output=digest(artifact))
        require(state in (prior, desired) and artifact == full, ('torn publication', name))
        a.execute(output, full, expected)
        # Record recoverability even for the old compiler killed by SIGXFSZ.
        resumed = a.pair(name + ' restart', sources, expected, cache,
                         'hit' if state == desired else 'written')
        require(resumed == desired, ('wrong snapshot after restart', name))
        a.pair(name + ' following hit', sources, expected, cache, 'hit')
        require({p.name: digest(p.read_bytes()) for p in folder.iterdir() if p != cache} == siblings,
                'restart touched an unpublished sibling')
        try:
            quota_result(row, cap, prior, desired, state, siblings)
        except AssertionError as exc:
            failures.append((name, str(exc)))
            a.log(failed=name, reason=str(exc))
        else:
            a.passed(name, cap=cap, snapshotSize=len(desired))
    require(not failures, ('file-size failures', failures))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--compiler', type=Path, required=True)
    cli.add_argument('--baseline', type=Path)
    cli.add_argument('--out', type=Path, required=True)
    suites = {'storage': storage, 'unlocked': lambda a: storage(a, retain_reader=False),
              'race': race, 'interrupt': interrupt, 'quota': quota}
    cli.add_argument('--suite', choices=suites, required=True)
    options = cli.parse_args()
    if options.suite == 'quota' and sys.platform != 'linux':
        cli.error('the quota suite requires Linux RLIMIT_FSIZE')
    cc = options.compiler.resolve(strict=True)
    baseline = options.baseline.resolve(strict=True) if options.baseline else None
    out = options.out.resolve()
    out.mkdir()
    audit = Audit(cc, out, baseline)
    summary = dict(suite=options.suite, host=sys.platform, ok=False, fixture=digest(Path(__file__).read_bytes()),
                   compiler=digest(cc.read_bytes()),
                   baseline=digest(baseline.read_bytes()) if baseline else None, verified=audit.checks)
    start = time.monotonic()
    try:
        summary['negativeControls'] = negative_controls()
        suites[options.suite](audit)
        require(digest(cc.read_bytes()) == summary['compiler'], 'compiler changed during trial')
        if baseline:
            require(digest(baseline.read_bytes()) == summary['baseline'], 'baseline changed')
        summary['ok'] = True
    except Exception:
        summary['failure'] = traceback.format_exc()
    finally:
        summary.update(buildInvocations=audit.builds, executions=audit.executions,
                       seconds=time.monotonic()-start)
        (out/'result.json').write_text(json.dumps(summary, indent=2)+'\n', encoding='utf8')
        print(json.dumps(summary))
    return int(not summary['ok'])


if __name__ == '__main__':
    sys.exit(main())
