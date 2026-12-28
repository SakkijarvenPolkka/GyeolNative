"""Test-only measurement of a Windows process tree and its peak commit.

Start every root suspended, attach the root to a fresh unnamed job, then
resume it. The runner is outside the job. Job peak commit is measured by
the kernel across simultaneous live allocations. Peak working set is a
separate per-process quantity. No process on the machine is discovered or
modified by this helper other than the explicitly launched test programs.
"""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryFile
from time import perf_counter_ns, sleep
import ctypes as ct
import os
import struct
import subprocess
import sys

if sys.platform != 'win32':
    raise RuntimeError('Windows x64 job test only')
import _winapi
import msvcrt

DWORD = ct.c_uint32
PTR = ct.c_void_p
kernel = ct.WinDLL('kernel32', use_last_error=True)


def api(name, result, *args):
    f = getattr(kernel, name)
    f.restype, f.argtypes = result, args
    return f


create_job = api('CreateJobObjectW', PTR, PTR, ct.c_wchar_p)
assign = api('AssignProcessToJobObject', DWORD, PTR, PTR)
configure = api('SetInformationJobObject', DWORD, PTR, DWORD, PTR, DWORD)
query = api('QueryInformationJobObject', DWORD, PTR, DWORD, PTR, DWORD, PTR)
resume = api('ResumeThread', DWORD, PTR)
affinity = api('SetProcessAffinityMask', DWORD, PTR, ct.c_size_t)
get_mask = api('GetProcessAffinityMask', DWORD, PTR, PTR, PTR)
memory = api('K32GetProcessMemoryInfo', DWORD, PTR, PTR, DWORD)
open_process = api('OpenProcess', PTR, DWORD, DWORD, DWORD)
member = api('IsProcessInJob', DWORD, PTR, PTR, PTR)
EXTENDED, ACCOUNTING, CPU = 9, 1, 15
KILL_ON_CLOSE, JOB_MEMORY, PROCESS_MEMORY = 0x2000, 0x200, 0x100
# Redirected streams require no new console. CREATE_NO_WINDOW allocates
# a console host in the measured job on some Windows versions.
SUSPENDED, DETACHED = 4, 8


def checked(value):
    if not value:
        raise ct.WinError(ct.get_last_error())
    return value


def affinity_bits(system_mask=False):
    allowed, system = ct.c_size_t(), ct.c_size_t()
    checked(get_mask(-1, ct.byref(allowed), ct.byref(system)))
    mask = system.value if system_mask else allowed.value
    return [1 << i for i in range(64) if (1 << i) & mask]


def _suspended(stack, job, argv, where, mask):
    # No PATH search, no inherited handles other than these three streams.
    program = str(Path(argv[0]).resolve(strict=True))
    streams = [stack.enter_context(TemporaryFile('w+b', dir=where)) for _ in range(3)]
    handles = [msvcrt.get_osfhandle(f.fileno()) for f in streams]
    info = subprocess.STARTUPINFO()
    info.dwFlags = subprocess.STARTF_USESTDHANDLES
    info.hStdInput, info.hStdOutput, info.hStdError = handles
    info.lpAttributeList = {'handle_list': handles}
    env = {k: os.environ[k] for k in ('windir', 'SystemRoot') if k in os.environ}
    env['PATH'] = ''
    command = subprocess.list2cmdline([program, *map(str, argv[1:])])
    try:
        for h in handles:
            os.set_handle_inheritable(h, True)
        process, thread, pid, _ = _winapi.CreateProcess(
            program, command, None, None, True,
            SUSPENDED | DETACHED, env, str(where), info)
    finally:
        for h in handles:
            os.set_handle_inheritable(h, False)
    stack.callback(_winapi.CloseHandle, process)
    stack.callback(_winapi.CloseHandle, thread)
    try:
        checked(assign(job, process))
    except BaseException:
        # The private, still suspended process was never assigned.
        _winapi.TerminateProcess(process, 1)
        raise
    if mask is not None:
        checked(affinity(process, mask))
    return process, thread, pid, streams


def open_observer(pid, rights=0x1000):
    # Query-only access to the test job's own processes. No VM reads.
    return open_process(rights, False, pid)


def wait_handles(stack, pids):
    # Bind wait-only handles while the children are still at the barrier.
    handles = []
    for pid in pids:
        handle = checked(open_observer(pid, 0x100000))
        stack.callback(_winapi.CloseHandle, handle)
        assert _winapi.WaitForSingleObject(handle, 0) == 258
        handles.append(handle)
    return handles


def job_processes(job):
    # JOBOBJECT_BASIC_PROCESS_ID_LIST may grow while the query runs.
    slots = 16
    while True:
        buffer = ct.create_string_buffer(8+8*slots)
        ok = query(job, 3, buffer, len(buffer), None)
        assigned, count = struct.unpack_from('<II', buffer)
        if not ok:
            if ct.get_last_error() != 234:
                raise ct.WinError(ct.get_last_error())
            slots = max(slots*2, assigned)
            continue
        assert count <= slots
        return struct.unpack_from('<'+'Q'*count, buffer, 8)


def working_sets(job, children, start, timeout):
    """Sample the joint working sets of this fresh Windows job.

    Sums include shared pages once per mapping. A short-lived process can
    exit between samples. The kernel job commit peak is measured separately
    and includes every process, also those between observations.
    """
    counters = ct.create_string_buffer(80)
    observed = tick = count = maxgap = concurrency = exited = 0
    previous = start
    seen = set()
    while True:
        total = live = 0
        pids = job_processes(job)
        if not pids:
            break
        for pid in pids:
            handle = open_observer(pid)
            if not handle:
                if ct.get_last_error() in (87, 1168):
                    exited += 1
                    continue
                raise ct.WinError(ct.get_last_error())
            try:
                belongs = DWORD()
                checked(member(handle, job, ct.byref(belongs)))
                if not belongs.value:
                    exited += 1
                    continue
                checked(memory(handle, counters, len(counters)))
                total += struct.unpack_from('<Q', counters, 16)[0]
                seen.add(pid)
                live += 1
            finally:
                _winapi.CloseHandle(handle)
        now = perf_counter_ns()
        maxgap = max(maxgap, now-previous)
        previous = now
        if now-start > timeout * 1_000_000_000:
            raise TimeoutError('simultaneous process-tree memory measurement')
        if total > observed:
            observed, tick = total, now-start
        concurrency = max(concurrency, live)
        count += 1
        sleep(.001)
    return dict(sampledBytes=observed, peakAtNs=tick, samples=count,
                maxGapNs=maxgap, maxLive=concurrency, seenPids=sorted(seen),
                roots=[pid for _, _, pid, _ in children], exitRaces=exited)


def stop_completed_worker(job, root, streams):
    # Only a private probe for this test emits the completion row.
    # The marker is read before requesting any termination rights.
    signal = streams[2]
    deadline = perf_counter_ns()+15_000_000_000
    while os.fstat(signal.fileno()).st_size < 72 and perf_counter_ns() < deadline:
        sleep(.002)
    signal.seek(0)
    first, _, pid, rejection, done, cursor, rank, _, end = struct.unpack('<9Q', signal.read())
    if not (rank == 1 and end > first and done == end-first and rejection == 0):
        raise RuntimeError('expected a complete positive first worker result')
    if not (pid > 0 and pid != root and pid in job_processes(job)):
        raise RuntimeError('expected a live child of this private test job')
    # Check membership again on the acquired process handle before use.
    handle = checked(open_process(0x1000 | 0x100000 | 1, False, pid))
    try:
        inside = DWORD()
        checked(member(handle, job, ct.byref(inside)))
        if not inside.value or _winapi.WaitForSingleObject(handle, 0) != 258:
            raise RuntimeError('worker already exited or outside this test job')
        _winapi.TerminateProcess(handle, 73)
        assert _winapi.WaitForSingleObject(handle, 5000) == 0
        assert _winapi.GetExitCodeProcess(handle) == 73
    finally:
        _winapi.CloseHandle(handle)
    return dict(pid=pid, rank=rank, begin=first, end=end, length=done, cursor=cursor, exit=73)


def measure(commands, where, *, mask=None, job_bytes=None, process_bytes=None,
            rate=None, timeout=120, residents=False, process_count=None, completed=False):
    if not commands or ct.sizeof(PTR) != 8:
        raise ValueError('provide one or more commands on Windows x64')
    if mask is not None and (mask < 1 or mask & ~sum(affinity_bits())):
        raise ValueError('affinity mask exceeds the runner allocation')
    with ExitStack() as stack:
        job = checked(create_job(None, None))
        stack.callback(_winapi.CloseHandle, job)
        # x64 JOBOBJECT_EXTENDED_LIMIT_INFORMATION. Limit flags are in the
        # basic prefix. Commit limits and the two peaks are SIZE_T fields.
        limits = ct.create_string_buffer(144)
        flags = KILL_ON_CLOSE
        for offset, limit, flag in ((112, process_bytes, PROCESS_MEMORY),
                                    (120, job_bytes, JOB_MEMORY)):
            if limit is not None:
                if limit <= 0:
                    raise ValueError('memory limit must be positive')
                flags |= flag
                struct.pack_into('<Q', limits, offset, limit)
        if process_count is not None:
            assert process_count >= len(commands)
            struct.pack_into('<I', limits, 40, process_count)
            flags |= 8
        struct.pack_into('<I', limits, 16, flags)
        checked(configure(job, EXTENDED, limits, len(limits)))
        if rate is not None:
            if not 1 <= rate <= 10000:
                raise ValueError('hard CPU rate must be in 1..10000')
            cpu = struct.pack('<II', 5, rate)
            checked(configure(job, CPU, cpu, len(cpu)))
        start = perf_counter_ns()
        children = [_suspended(stack, job, command, where, mask) for command in commands]
        ready = perf_counter_ns()
        for _, thread, _, _ in children:
            if resume(thread) != 1:
                raise RuntimeError('unexpected state of suspended test child')
        termination = None
        if completed:
            if len(children) != 1 or residents:
                raise ValueError('expected one private root and no timing study')
            termination = stop_completed_worker(job, children[0][2], children[0][3])
        sample = working_sets(job, children, ready, timeout) if residents else None
        for process, _, pid, _ in children:
            if _winapi.WaitForSingleObject(process, int(timeout*1000)) != 0:
                raise TimeoutError(pid)
        end = perf_counter_ns()
        basics = ct.create_string_buffer(48)
        # The process handle can become signalled just before the job's
        # exit accounting is updated. Keep this drain outside the timing.
        # A persistent descendant is an error. Never omit it from the peak.
        deadline = perf_counter_ns() + 1_000_000_000
        while True:
            checked(query(job, ACCOUNTING, basics, len(basics), None))
            total, active, terminated = struct.unpack_from('<III', basics, 36)
            if not active or perf_counter_ns() >= deadline:
                break
            sleep(.001)
        checked(query(job, EXTENDED, limits, len(limits), None))
        if active:
            raise RuntimeError(f'{active} unexpected surviving processes')
        proc_peak, tree_peak = struct.unpack_from('<QQ', limits, 128)
        cpu_user, cpu_kernel = struct.unpack_from('<QQ', basics, 0)
        results = []
        for process, _, pid, streams in children:
            counters = ct.create_string_buffer(80)
            checked(memory(process, counters, len(counters)))
            rss, = struct.unpack_from('<Q', counters, 8)
            for f in streams:
                f.seek(0)
            stderr = streams[2].read()
            results.append(dict(pid=pid, exit=_winapi.GetExitCodeProcess(process),
                                peakWorkingSet=rss, stdout=streams[1].read().decode(),
                                stderr=stderr.decode(errors='backslashreplace'),
                                stderrHex=stderr.hex()))
        if sample is not None:
            sample['unsampled'] = total-len(sample['seenPids'])
            assert sample['sampledBytes'] > 0 and sample['unsampled'] >= 0
            assert sample['maxLive'] >= len(children)
            assert set(sample['roots']).issubset(set(sample['seenPids']))
        if total < len(children):
            raise RuntimeError('missing roots in Windows job accounting')
        return dict(wallNs=end-start, resumedNs=end-ready, totalProcesses=total,
                    roots=len(children), workerProcesses=total-len(children),
                    workingSets=sample, processCountLimit=process_count,
                    terminatedWorker=termination,
                    activeProcesses=active, terminatedByLimit=terminated,
                    peakProcessCommit=proc_peak, peakTreeCommit=tree_peak,
                    jobLimit=job_bytes, processLimit=process_bytes, mask=mask, rate=rate,
                    cpuNs=(cpu_user+cpu_kernel)*100, results=results)
