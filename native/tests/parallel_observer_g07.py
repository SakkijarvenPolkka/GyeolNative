"""Observe a test compiler's children independently of its own progress reports.

Windows uses a private job and process times. Linux uses strace for this
one command. No system-wide monitor, worker source edits or debug builds.
Worker numbers here denote launch order within a round, never PID order.
"""
from contextlib import ExitStack
from pathlib import Path
import re
import subprocess
import sys
import time


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def orders(children, jobs, rounds):
    """Reject serial fallback, missing/failed workers and incomplete schedules."""
    expected = 0 if jobs == 1 else jobs*rounds
    require(len(children) == expected, ('worker count', jobs, rounds, children))
    require(len({p['pid'] for p in children}) == expected, ('reused PID', children))
    for p in children:
        require(p['exit'] == 0 and 0 < p['start'] < p['end'], p)
    result = []
    for first in range(0, expected, jobs):
        group = children[first:first+jobs]
        require(max(p['start'] for p in group) < min(p['end'] for p in group),
                ('no common live interval', group))
        if first:
            require(max(p['end'] for p in children[:first]) <= min(p['start'] for p in group),
                    ('overlapping rounds', children))
        # Simultaneous timestamps cannot establish a permutation.
        unique = all(len({p[key] for p in group}) == jobs for key in ('start', 'end'))
        if not unique:
            result.append(None)
            continue
        require(group == sorted(group, key=lambda p: p['start']), ('launch order', group))
        result.append(sorted(range(jobs), key=lambda i: group[i]['end']))
    return result


def windows(argv, cwd):
    """Attach a waiting launcher before starting the CLI. Track only this job."""
    import ctypes as c
    import _winapi
    k = c.WinDLL('kernel32', use_last_error=True)
    ptr, word, tick = c.c_void_p, c.c_uint32, c.c_uint64

    def api(name, restype, *args):
        fn = getattr(k, name)
        fn.restype, fn.argtypes = restype, args
        return fn

    def ok(value):
        if not value:
            raise c.WinError(c.get_last_error())
        return value

    create = api('CreateJobObjectW', ptr, ptr, ptr)
    port_new = api('CreateIoCompletionPort', ptr, ptr, ptr, ptr, word)
    configure = api('SetInformationJobObject', word, ptr, word, ptr, word)
    assign = api('AssignProcessToJobObject', word, ptr, ptr)
    message = api('GetQueuedCompletionStatus', word, ptr, ptr, ptr, ptr, word)
    observe = api('OpenProcess', ptr, word, word, word)
    own = api('IsProcessInJob', word, ptr, ptr, ptr)
    times = api('GetProcessTimes', word, ptr, ptr, ptr, ptr, ptr)
    status = api('GetExitCodeProcess', word, ptr, ptr)
    launch = ("import subprocess,sys\n"
              "if sys.stdin.buffer.read(1) != b'1': sys.exit(2)\n"
              "sys.exit(subprocess.run(sys.argv[1:],stdin=subprocess.DEVNULL,timeout=60).returncode)")
    with ExitStack() as stack:
        def keep(handle):
            stack.callback(_winapi.CloseHandle, ok(handle))
            return handle

        job = keep(create(None, None))
        port = keep(port_new(-1, None, None, 1))
        binding = (ptr*2)(1, port)
        ok(configure(job, 7, binding, c.sizeof(binding)))  # AssociateCompletionPortInformation
        runner = stack.enter_context(subprocess.Popen(
            [sys.executable, '-I', '-B', '-S', '-c', launch, *argv], cwd=cwd,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE))
        ok(assign(job, int(runner._handle)))
        runner.stdin.write(b'1')
        runner.stdin.flush()
        born, finished = [], []
        deadline = time.monotonic()+70
        while time.monotonic() < deadline:
            code, key, pid = word(), ptr(), ptr()
            if not message(port, c.byref(code), c.byref(key), c.byref(pid), 500):
                if c.get_last_error() == 258:  # WAIT_TIMEOUT
                    continue
                raise c.WinError(c.get_last_error())
            require(key.value == 1, 'foreign job notification')
            if code.value == 4:  # ACTIVE_PROCESS_ZERO
                break
            if code.value == 6:  # NEW_PROCESS
                handle = keep(observe(0x1000, False, pid.value))  # query limited information
                inside = word()
                ok(own(handle, job, c.byref(inside)))
                require(inside.value, 'process no longer in test job')
                born.append((pid.value, handle))
            elif code.value in (7, 8):
                finished.append(pid.value)
        else:
            raise TimeoutError('incomplete test job notifications')
        stdout, stderr = runner.communicate(timeout=5)
        require(len(born) >= 2 and born[0][0] == runner.pid, ('missing coordinator', born))
        require(sorted(p for p, _ in born) == sorted(finished), ('lost events', born, finished))
        children = []
        for pid, handle in born[2:]:  # launcher and coordinator precede every worker
            start, end, kernel, user, exit_code = tick(), tick(), tick(), tick(), word()
            ok(times(handle, c.byref(start), c.byref(end), c.byref(kernel), c.byref(user)))
            ok(status(handle, c.byref(exit_code)))
            children.append(dict(pid=pid, start=start.value, end=end.value, exit=exit_code.value))
        return subprocess.CompletedProcess(argv, runner.returncode, stdout, stderr), children


def linux_events(lines):
    """Use completed clone/fork and exit events. A partial trace fails closed."""
    root, ended = None, False
    children = {}
    for line in lines:
        match = re.fullmatch(r'\s*(\d+)\s+(\d+)\.(\d{6})\s+(.*)', line)
        require(match is not None, ('malformed strace line', line))
        pid, seconds, micros, event = match.groups()
        pid, stamp = int(pid), int(seconds)*1_000_000+int(micros)
        if root is None:
            root = pid
        if pid == root:
            require(not ended, 'trace after coordinator exit')
            ended = bool(re.fullmatch(r'\+\+\+ exited with [01] \+\+\+', event))
            creation = re.search(r'^(?:<\.\.\. )?(?:fork|clone3?|vfork)(?:\(| resumed>).*=\s*(\d+)$', event)
            if creation:
                child = int(creation[1])
                require(child > 0 and child not in children, event)
                children[child] = dict(pid=child, start=stamp)
        elif event.startswith('+++'):
            end = re.fullmatch(r'\+\+\+ exited with (\d+) \+\+\+', event)
            require(end and pid in children and 'end' not in children[pid], event)
            children[pid].update(end=stamp, exit=int(end[1]))
    require(root and ended and all('end' in p for p in children.values()), ('partial trace', children))
    return list(children.values())


def observed(argv, cwd):
    if sys.platform == 'win32':
        return windows(argv, cwd)
    require(sys.platform == 'linux', 'requires Windows or Linux x64')
    trace = Path(cwd)/'processes.trace'
    require(not trace.exists(), trace)
    p = subprocess.run(['strace', '-f', '-q', '-ttt', '-e', 'trace=process',
                        '-o', str(trace), *argv], cwd=cwd, capture_output=True, timeout=60)
    return p, linux_events(trace.read_text(encoding='ascii').splitlines())
