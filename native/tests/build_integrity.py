"""Exercise isolated build products in the declared integration profile.

From native/ run python -I -B -S tests/build_integrity.py --profile combined.
Use cache or worker on their individual branches. Parallel validation requires
G09's test-only parallel_tree on Windows or an installed strace on Linux.
Neither oracle is placed on the compiler's PATH. Missing worker evidence is
an error even when the compiler legitimately fell back to a serial build.
"""
from contextlib import ExitStack
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import argparse
import json
import os
import re
import shutil
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from native_integrity import audit, foreign_controls, image_check, require
from variants import cc, invoke, root, suffix, win


def worker_identity(compiler, image):
    require(Path(image).samefile(compiler), compiler, f'non-compiler worker {image!r}')


def windows_run(argv, work):
    """Query only members of a fresh test job. Account for unsampled exits."""
    import _winapi
    import ctypes as ct
    import parallel_tree as jobs

    image_path = jobs.api('QueryFullProcessImageNameW', jobs.DWORD, jobs.PTR, jobs.DWORD,
                          ct.c_wchar_p, ct.POINTER(jobs.DWORD))
    with ExitStack() as stack:
        job = jobs.checked(jobs.create_job(None, None))
        stack.callback(_winapi.CloseHandle, job)
        limits = ct.create_string_buffer(144)
        struct.pack_into('<I', limits, 16, jobs.KILL_ON_CLOSE)
        jobs.checked(jobs.configure(job, jobs.EXTENDED, limits, len(limits)))
        proc, thread, parent, streams = jobs._suspended(stack, job, argv, work, None)
        require(jobs.resume(thread) == 1, argv, 'could not start test compiler')
        seen = {parent}
        accounting = ct.create_string_buffer(48)
        until = monotonic() + 45
        while True:
            for pid in set(jobs.job_processes(job)) - seen:
                handle = jobs.open_observer(pid)
                if not handle and ct.get_last_error() in (87, 1168):
                    continue  # A missed PID still fails the kernel count check below.
                stack.callback(_winapi.CloseHandle, jobs.checked(handle))
                ours = jobs.DWORD()
                jobs.checked(jobs.member(handle, job, ct.byref(ours)))
                require(ours.value, pid, 'test PID reused')
                name = ct.create_unicode_buffer(32768)
                size = jobs.DWORD(len(name))
                jobs.checked(image_path(handle, 0, name, ct.byref(size)))
                worker_identity(argv[0], name.value)
                seen.add(pid)
            jobs.checked(jobs.query(job, jobs.ACCOUNTING, accounting, len(accounting), None))
            total, active, limited = struct.unpack_from('<III', accounting, 36)
            if not active:
                break
            if monotonic() >= until:
                raise TimeoutError('compiler job did not drain')
            sleep(0)
        require(not limited and total == len(seen), argv, f'observed {len(seen)} of {total} processes')
        for stream in streams:
            stream.seek(0)
        stdout, stderr = streams[1].read(), streams[2].read()
        status = _winapi.GetExitCodeProcess(proc)
        require(status == 0 and not stderr, argv, (status, stdout[:400], stderr[:400]))
        return stdout, total-1


def linux_children(logs, compiler):
    # With -ff each process has a separate file. Only the root may exec,
    # only once, and its children must be the successful fork return IDs.
    executable = ''.join(f'\\x{b:02x}' for b in os.fsencode(compiler))
    roots = [pid for pid, rows in logs.items() if rows]
    require(len(roots) == 1, compiler, 'missing root or extra process operation')
    parent, = roots
    first, *rows = logs[parent]
    require(first.startswith(f'execve("{executable}", ') and re.search(r'\)\s+= 0$', first),
            compiler, 'unexpected initial executable')
    children = set()
    for row in rows:
        child = re.fullmatch(r'fork\(\)\s+= ([1-9][0-9]*)', row)
        require(child, compiler, f'unexpected process operation {row}')
        children.add(int(child[1]))
    require(len(rows) == len(children) and children == logs.keys() - {parent},
            compiler, 'unaccounted process')
    return len(children)


def linux_run(argv, work):
    tool = shutil.which('strace')
    require(tool, 'parallel observation', 'strace unavailable on test runner')
    with TemporaryDirectory(dir=work.parent, prefix='process-log-') as folder:
        log = Path(folder)/'process'
        # Resolve strace on the runner first. invoke clears PATH for both
        # the observer and the actual compiler. Traces stay outside work.
        result = invoke([Path(tool).resolve(), '-ff', '-qq', '-xx', '-s', '4096', '-e', 'signal=none',
                         '-e', 'trace=execve,execveat,fork,vfork,clone,clone3', '-o', log, '--', *argv], work)
        logs = {int(p.suffix[1:]): p.read_text('ascii').splitlines() for p in log.parent.glob('process.*')}
        return result.stdout, linux_children(logs, argv[0])


def observe(argv, work, parallel, expected):
    if parallel:
        stdout, count = (windows_run if win else linux_run)(argv, work)
        require(count == expected, argv, f'expected {expected} workers, observed {count}')
    else:
        require(expected == 0, argv, 'worker observer unavailable')
        stdout, count = invoke(argv, work).stdout, None
    return json.loads(stdout), count


def program(delta):
    return (f'fn mix(x:i64)->i64 {{ return x*7+{delta}; }}\n'
            'fn other(x:i64)->i64 { return x*3-4; }\n'
            'fn join_value(x:i64)->i64 { return mix(x)+other(x); }\n'
            'fn twice(x:i64)->i64 { return x+x; }\n'
            'fn main(x:i64)->i64 { return join_value(x)+twice(x); }\n').encode()


def cache_record(reply, state):
    require(set(reply) == {'ok', 'incremental'} and reply['ok'] is True, state, reply)
    record = reply['incremental']
    fields = ('invalidated', 'reusedBodies', 'reusedProofs')
    require(set(record) == {'cache', *fields} and all(type(record[k]) is int and record[k] >= 0 for k in fields),
            state, 'unrecognized counters')
    expected = 'hit' if state == 'hit' else 'written'
    require(record['cache'] == expected, state, record)
    invalid, bodies, proofs = (record[k] for k in fields)
    if state == 'hit':
        require(not (invalid or bodies or proofs), state, record)
    else:
        require(invalid > 0 and not proofs and (bodies > 0) == (state == 'edit'), state, record)
    return record


def run(profile, work):
    cached = profile in ('cache', 'combined')
    parallel = profile in ('worker', 'combined')
    features = audit(root)
    if parallel:
        require(features['workerImage' if win else 'workerFork'], profile, 'missing audited worker path')
    require(cc.is_file() and cc.resolve() == cc, cc, 'indirect or missing compiler')
    # Only this newly named compiler and a text input are present at start.
    host = work/('private compiler'+suffix)
    shutil.copy(cc, host)
    image_check(host.read_bytes(), 'compiler', win)
    src = work/'input.gy'
    inputs = (0, 17, (1 << 32) + 4097)
    reports, allowed = [], {host, src}

    def build(label, delta, jobs=None, state=None, phase=None):
        out = work/(label+suffix)
        require(not out.exists(), out, 'expected a fresh destination')
        options = [] if jobs is None else ['--jobs', str(jobs)]
        cache = [] if state is None else ['--incremental', state]
        # A plain optimized build measures and resolves in two rounds.
        # The cache owns measurement. A whole-image hit runs neither round.
        rounds = 0 if phase == 'hit' else (1 if state else 2)
        workers = jobs*rounds if jobs and jobs > 1 else 0
        response, count = observe([host, 'build', *options, src, '-o', out, *cache], work, parallel, workers)
        if state:
            info = cache_record(response, phase)
            require(state.is_file() and state.stat().st_size, state, 'no snapshot published')
            allowed.add(state)
        else:
            require(set(response) == {'ok'} and response['ok'] is True, label, response)
            info = None
        raw = out.read_bytes()
        image_check(raw, 'program', win)
        allowed.add(out)
        for x in inputs:
            got = invoke([out, str(x)], work).stdout.splitlines()
            require(got == [str(12*x + delta - 4).encode()], label, f'wrong output for {x}: {got}')
        require(set(work.iterdir()) == allowed, label, 'unexpected or missing build product')
        reports.append(dict(build=label, workers=count, stats=info, image=sha256(raw).hexdigest(),
                            snapshot=sha256(state.read_bytes()).hexdigest() if state else None))
        return raw

    lanes = (1, 2) if parallel else (None,)
    previous = None
    for phase, delta in (('cold', 5), ('edit', 9)):
        src.write_bytes(program(delta))
        expected = build('plain-'+phase, delta)
        require(previous != expected, phase, 'changed semantics produced stale bytes')
        previous = expected
        snapshot = None
        for n in lanes:
            stem = str(n or 'default')
            lane = phase+'-'+stem
            repeat = build(lane, delta, n)
            require(repeat == expected, lane, 'ordinary build mismatch')
            if cached:
                path = work/(stem+'.gic')
                actual = build(lane+'-cache', delta, n, path, phase)
                require(actual == expected, lane, 'incremental output differs from clean build')
                current = path.read_bytes()
                if snapshot is not None:
                    require(current == snapshot, lane, 'snapshot depends on the job count')
                snapshot = current
                hit = build(lane+'-hit', delta, n, path, 'hit')
                require(hit == expected and path.read_bytes() == current, lane, 'hit changed image or snapshot')
        require(src.read_bytes() == program(delta), src, 'source was modified')
    def imported(dep, target):
        # Real foreign tables use the serial path, also with a worker request.
        # Reinspect the actual cold and cached files. A hit cannot turn an
        # imported image into an acceptable native-only product.
        options = ['--jobs', '2'] if parallel else []
        state = work/(target+'.gic')
        cache = ['--incremental', state] if cached else []
        images = []
        allowed.add(dep)
        for phase in (('cold', 'hit') if cached else ('plain',)):
            out = work/(target+'-'+phase+('.exe' if target == 'windows-x64' else '.elf'))
            argv = [host, 'build', *options, dep, '-o', out, '--target', target, *cache]
            reply, count = observe(argv, work, parallel, 0)
            if cached:
                info = cache_record(reply, phase)
                if phase == 'cold':
                    before = state.read_bytes()
                    require(before, state, 'no snapshot')
                    allowed.add(state)
                else:
                    require(before == state.read_bytes(), state, 'hit changed snapshot')
            else:
                require(reply == {'ok': True}, target, reply)
                info = None
            images.append(out.read_bytes())
            allowed.add(out)
            require(images[0] == images[-1] and set(work.iterdir()) == allowed, target, 'foreign replay')
            reports.append(dict(build='foreign-'+target+'-'+phase, workers=count, stats=info,
                                image=sha256(images[-1]).hexdigest()))
        return images

    negative = foreign_controls(work, imported) if cached or parallel else 0
    require(host.read_bytes() == cc.read_bytes(), host, 'compiler changed')
    return dict(host=sys.platform, profile=profile, compiler=sha256(host.read_bytes()).hexdigest(),
                emptyPath=True, observer=('Job Object' if win else 'strace') if parallel else None,
                inputs=inputs, importedImagesRejected=negative, results=reports)


def controls():
    # Exercise the trace parser separately from actual worker observations.
    path = Path('cc')
    ok = r'execve("\x63\x63", [], 0) = 0'
    fork = 'fork() = 17'
    require(linux_children({1: [ok, fork], 17: []}, path) == 1, path, 'trace control')
    worker_identity(__file__, Path(__file__).resolve())
    tests = [(worker_identity, __file__, root/'tests'/'variants.py'),
             (linux_children, {1: [ok, fork], 17: [ok]}, path),
             (linux_children, {1: [ok, fork]}, path),
             (linux_children, {1: [ok, 'execveat(0, ...) = 0']}, path),
             (linux_children, {1: [ok]}, Path('other'))]
    counters = dict(invalidated=0, reusedBodies=0, reusedProofs=0)
    for change in (dict(cache='bypass'), dict(cache='hit', reusedBodies=1), dict(cache='hit', invalidated=-1)):
        tests.append((cache_record, dict(ok=True, incremental=counters | change), 'hit'))
    for fn, sample, parameter in tests:
        try:
            fn(sample, parameter)
        except ValueError:
            continue
        raise ValueError(f'{fn.__name__} accepted a negative control')
    return len(tests)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', choices=('plain', 'cache', 'worker', 'combined'), required=True)
    args = parser.parse_args()
    if not __debug__ or sys.platform not in ('win32', 'linux'):
        raise RuntimeError('requires assertions and native Windows or Linux x64')
    rejected = controls()
    with TemporaryDirectory(prefix='build-integrity-', dir=root/'build') as folder:
        print(json.dumps(dict(controls=rejected, **run(args.profile, Path(folder)))))
