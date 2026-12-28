"""Check destination rename events independently of file-content polling.

On Windows run from native with python -I -B -S tests/cache_renames_g06.py
--out NEW_DIRECTORY (--compiler PATH [--baseline PATH] | --controls-only).
The second form exercises the filesystem and observer controls. A notification queue overflow
or a missing end marker fails the check. This test never opens a published
file while the compiler is still running.
"""
import argparse
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import runpy
import struct
import sys
import time
import traceback


base = runpy.run_path(str(Path(__file__).with_name('cache_durability_g06.py')))
require = base['require']
ADDED, REMOVED, RENAMED_FROM, RENAMED_TO = 1, 2, 4, 5


class Overlapped(c.Structure):
    _fields_ = [('internal', c.c_size_t), ('high', c.c_size_t),
                ('offset', w.DWORD), ('offset_high', w.DWORD), ('event', w.HANDLE)]


def entries(raw):
    pos = 0
    while True:
        require(pos+12 <= len(raw), 'missing notification header')
        step, action, length = struct.unpack_from('<III', raw, pos)
        end = pos + 12 + length
        require(length > 0 and not length % 2 and end <= len(raw), 'invalid filename')
        yield action, raw[pos+12:end].decode('utf-16le')
        if not step:
            return
        require(step % 4 == 0 and pos+step >= end, 'invalid notification size')
        pos += step


class Names:
    """Subscribe to one private directory before either writer starts."""
    def __init__(self, folder, label="control"):
        self.folder = folder
        self.marker = folder / ("observer-end-" + label)
        self.pending = False
        self.buffer = c.create_string_buffer(32768)
        self.info = Overlapped()
        self.kernel = k = c.WinDLL('kernel32', use_last_error=True)
        k.CreateFileW.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE)
        k.CreateFileW.restype = w.HANDLE
        k.CreateEventW.argtypes = (w.LPVOID, w.BOOL, w.BOOL, w.LPCWSTR)
        k.CreateEventW.restype = w.HANDLE
        k.WaitForSingleObject.argtypes = (w.HANDLE, w.DWORD)
        k.WaitForSingleObject.restype = w.DWORD
        k.CloseHandle.argtypes = k.ResetEvent.argtypes = (w.HANDLE,)
        overlap = c.POINTER(Overlapped)
        k.CancelIoEx.argtypes = (w.HANDLE, overlap)
        k.GetOverlappedResult.argtypes = (w.HANDLE, overlap, c.POINTER(w.DWORD), w.BOOL)
        k.ReadDirectoryChangesW.argtypes = (w.HANDLE, w.LPVOID, w.DWORD, w.BOOL,
                                           w.DWORD, w.LPVOID, overlap, w.LPVOID)

    def __enter__(self):
        # LIST_DIRECTORY, share read/write/delete, OPEN_EXISTING,
        # BACKUP_SEMANTICS and OVERLAPPED for this directory only.
        self.handle = self.kernel.CreateFileW(str(self.folder), 1, 7, None, 3, 0x42000000, None)
        if self.handle == c.c_void_p(-1).value:
            raise c.WinError(c.get_last_error())
        try:
            self.event = self.kernel.CreateEventW(None, True, False, None)
            if not self.event:
                raise c.WinError(c.get_last_error())
            self.arm()
            return self
        except BaseException:
            self.close()
            raise

    def arm(self):
        require(self.kernel.ResetEvent(self.event), 'cannot reset observer')
        self.info = Overlapped(event=self.event)
        # FILE_NOTIFY_CHANGE_FILE_NAME only. No data handles on the observed files.
        if not self.kernel.ReadDirectoryChangesW(self.handle, self.buffer, len(self.buffer),
                                                 False, 1, None, c.byref(self.info), None):
            raise c.WinError(c.get_last_error())
        self.pending = True

    def finish(self):
        events = []
        marker = self.marker
        with marker.open('xb'):
            pass
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            status = self.kernel.WaitForSingleObject(self.event, 1000)
            if status == 258:
                continue
            require(status == 0, ('notification wait failed', status))
            length = w.DWORD()
            if not self.kernel.GetOverlappedResult(self.handle, c.byref(self.info),
                                                   c.byref(length), False):
                raise c.WinError(c.get_last_error())
            self.pending = False
            require(0 < length.value <= len(self.buffer), 'notification stream overflow')
            for event in entries(self.buffer.raw[:length.value]):
                if event == (ADDED, marker.name):
                    return events
                events.append(event)
            self.arm()
        raise AssertionError('missing final directory notification')

    def close(self):
        if self.pending:
            # Cancel only this observer's outstanding asynchronous directory read.
            self.kernel.CancelIoEx(self.handle, c.byref(self.info))
            self.kernel.GetOverlappedResult(self.handle, c.byref(self.info), c.byref(w.DWORD()), True)
            self.pending = False
        if self.event:
            self.kernel.CloseHandle(self.event)
        self.kernel.CloseHandle(self.handle)

    def __exit__(self, *exc):
        self.close()


def publications(events, artifacts, cache, count, existing):
    """Accept only renames of previously observed siblings in this folder."""
    staged = set()
    outputs = set()
    pending = None
    replacement = False
    written = 0
    for action, name in events:
        if pending is not None:
            require(action == RENAMED_TO, 'unfinished rename')
        if replacement:
            require(action in (RENAMED_FROM, RENAMED_TO), 'independent cache removal')
        if action == ADDED:
            require(name not in artifacts and name != cache, ('direct write to final name', name))
            require(name not in staged, ('duplicate create', name))
            staged.add(name)
        elif action == REMOVED:
            if name == cache:
                # A Win32 rename over an existing name may report REMOVED
                # immediately before the old/new pair in the same stream.
                require(existing or written, 'removal of an absent snapshot')
                replacement = True
            else:
                require(name in staged, ('unexpected removal', name))
                staged.remove(name)
        elif action == RENAMED_FROM:
            require(name in staged, ('rename source was never staged', name))
            staged.remove(name)
            pending = name
        elif action == RENAMED_TO:
            require(pending is not None, 'missing rename source')
            pending = None
            if name == cache:
                require(len(outputs) > written, 'snapshot appeared before its output')
                written += 1
                replacement = False
            else:
                require(not replacement, 'old cache disappeared before an unrelated rename')
                require(name in artifacts and name not in outputs, ('unexpected publication', name))
                outputs.add(name)
        else:
            raise AssertionError(('unexpected file name event', action, name))
    require(not staged and not replacement and pending is None, 'incomplete publication')
    require(outputs == set(artifacts) and written == count, 'wrong publication count')


def controls(out):
    traces = {}
    for kind in ('fresh', 'replace', 'direct', 'early-cache', 'missing', 'duplicate'):
        folder = out / kind
        folder.mkdir()
        temp = folder / 'output-staging'
        staged = folder / 'cache-staging'
        final = folder / 'app.exe'
        cache = folder / 'state.gic'
        if kind == 'replace':
            cache.write_bytes(b'old')
        with Names(folder) as notice:
            if kind == 'early-cache':
                staged.write_bytes(b'new')
                os.replace(staged, cache)
            if kind == 'direct':
                final.write_bytes(b'direct')
            elif kind != 'missing':
                temp.write_bytes(b'output')
                temp.rename(final)
            if kind not in ('early-cache', 'missing'):
                staged.write_bytes(b'new')
                os.replace(staged, cache)
            if kind == 'duplicate':
                temp.write_bytes(b'unexpected replacement')
                os.replace(temp, final)
            trace = traces[kind] = notice.finish()
        try:
            publications(trace, [final.name], cache.name, 1, kind == 'replace')
        except AssertionError:
            if kind in ('fresh', 'replace'):
                raise
        else:
            require(kind in ('fresh', 'replace'), ('observer accepted invalid publication', kind))

    # An expected failure may discard a private sibling. No rename is allowed.
    publications([(ADDED, 'x'), (REMOVED, 'x')], [], 'cache', 0, True)
    for raw in (b'', struct.pack('<III', 0, 1, 10)+b'x', struct.pack('<III', 4, 1, 2)+b'x\0'):
        try:
            list(entries(raw))
        except AssertionError:
            continue
        raise AssertionError('malformed notification passed')
    return traces


def observe(a):
    lib = a.out / 'scale.gy'
    entry = a.out / 'program.gy'
    sources = [lib, entry]
    cache = a.out / 'state.gic'
    entry.write_bytes(b'fn main(n:i64)->i64{return scale(n)-9;}\n')
    for title, k, state in [('first', 12, 'written'), ('warm', 12, 'hit'),
                            ('edit', 43, 'written'), ('replay', 43, 'hit')]:
        lib.write_bytes(('fn scale(x:i64)->i64{return x*6+'+str(k)+';}\n').encode())
        def expected(x):
            return x*6+k-9
        full = a.clean(sources, expected, crosscheck=True)
        prior = base['read'](cache)
        output = a.path('visible')
        with Names(a.out, title) as notice:
            reply = a.run(a.args(sources, output, cache))
            events = notice.finish()
        a.log(experiment=title, events=events, public=output.name)
        require(output.read_bytes() == full, 'full artifact mismatch')
        base['reply'](reply, (state,))
        publications(events, [output.name], cache.name, int(state == 'written'), prior is not None)
        current = cache.read_bytes()
        require(current.endswith(full) and (current != prior) == (state == 'written'),
                ('generation contents', title))
        a.execute(output, full, expected)
        a.passed(title, full=base['digest'](full), snapshot=base['digest'](current))

    # A failed build must not publish even momentarily.
    old = cache.read_bytes()
    lib.write_bytes(b'fn scale(x:i64)->i64{return bad_local;}\n')
    reference = a.path('invalid')
    clean = base['rejection'](a.run(a.args(sources, reference)))
    require(not reference.exists(), 'clean failure emitted an output')
    emitted = a.path('rejected')
    with Names(a.out, 'error') as notice:
        row = a.run(a.args(sources, emitted, cache))
        events = notice.finish()
    a.log(experiment='rejected', events=events, public=emitted.name)
    require(clean == base['rejection'](row), 'cache altered rejection')
    publications(events, [], cache.name, 0, True)
    require(not emitted.exists() and cache.read_bytes() == old, 'failed edit published files')
    a.passed('rejected', diagnostic=clean)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--compiler', type=Path)
    modes.add_argument('--controls-only', action='store_true')
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != 'win32':
        parser.error('ReadDirectoryChangesW is Windows only')
    if args.controls_only and args.baseline:
        parser.error('--baseline requires --compiler')
    out = args.out.resolve()
    out.mkdir()
    audit = None
    summary = dict(suite='renames', fixture=base['digest'](Path(__file__).read_bytes()),
                   host=sys.platform, controlsOnly=args.controls_only, ok=False)
    try:
        summary['controls'] = controls(out)
        if args.compiler:
            compiler = args.compiler.resolve(strict=True)
            baseline = args.baseline.resolve(strict=True) if args.baseline else None
            summary['compiler'] = base['digest'](compiler.read_bytes())
            summary['baseline'] = base['digest'](baseline.read_bytes()) if baseline else None
            audit = base['Audit'](compiler, out, baseline)
            observe(audit)
            require(summary['compiler'] == base['digest'](compiler.read_bytes()), 'compiler changed')
            if baseline:
                require(summary['baseline'] == base['digest'](baseline.read_bytes()), 'baseline changed')
        summary['ok'] = True
    except Exception:
        summary['failure'] = traceback.format_exc()
    if audit:
        summary.update(verified=audit.checks, buildInvocations=audit.builds, executions=audit.executions)
    (out/'result.json').write_text(json.dumps(summary, indent=2)+'\n', encoding='utf8')
    print(json.dumps(summary))
    return int(not summary['ok'])


if __name__ == '__main__':
    sys.exit(main())
