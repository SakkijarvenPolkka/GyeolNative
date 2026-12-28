"""Observe only descendants of our test invocation, without altering worker policy."""
from pathlib import Path
from time import monotonic
import subprocess
import sys


def windows_counter():
    # A new unnamed job with no configured limits. Count launches, not worker
    # completions. No process list, inherited console or system-wide changes.
    import ctypes as c
    api = c.WinDLL('kernel32', use_last_error=True)
    handle = c.c_void_p
    number = c.c_uint32

    class Accounting(c.Structure):
        _fields_ = [('times', c.c_int64 * 4), ('faults', number), ('launched', number),
                    ('active', number), ('terminated', number)]

    def fn(name, result, *args):
        function = getattr(api, name)
        function.argtypes, function.restype = args, result
        return function

    def checked(value):
        if not value:
            raise c.WinError(c.get_last_error())
        return value

    create = fn('CreateJobObjectW', handle, handle, c.c_wchar_p)
    assign = fn('AssignProcessToJobObject', number, handle, handle)
    query = fn('QueryInformationJobObject', number, handle, number, handle, number, handle)
    close = fn('CloseHandle', number, handle)
    job = checked(create(None, None))

    def count(process):
        # Popen owns this handle. Attach only this freshly launched compiler.
        # A child created before assignment could be missed, never invented.
        checked(assign(job, int(process._handle)))
        return tally

    def tally():
        result = Accounting()
        checked(query(job, 1, c.byref(result), c.sizeof(result), None))
        if not result.launched or result.active:
            raise ValueError('incomplete compiler process tree')
        return result.launched - 1

    return count, lambda: checked(close(job))


def observe(command, tree, env, timeout):
    """Return native output and a lower bound on observed descendants."""
    windows = sys.platform == 'win32'
    flags = subprocess.DETACHED_PROCESS if windows else 0
    if windows:
        attach, close = windows_counter()
    try:
        with subprocess.Popen(command, cwd=tree, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=flags) as proc:
            try:
                if windows:
                    tally = attach(proc)
                    stdout, stderr = proc.communicate(timeout=timeout)
                    children = tally()
                else:
                    path = Path(f'/proc/{proc.pid}/task/{proc.pid}/children')
                    seen = set()
                    end = monotonic() + timeout
                    while True:
                        try:
                            seen.update(path.read_text('ascii').split())
                        except (FileNotFoundError, ProcessLookupError):
                            pass  # A short-lived process can exit between polls.
                        try:
                            stdout, stderr = proc.communicate(timeout=0.002)
                            break
                        except subprocess.TimeoutExpired:
                            if monotonic() >= end:
                                raise
                    children = len(seen)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise
            return subprocess.CompletedProcess(command, proc.returncode, stdout, stderr), children
    finally:
        if windows:
            close()
