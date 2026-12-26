"""Native MSVC x64 callback and linked-unwind regression. Run in native:
python -I -B -S tests/msvc_export_callbacks.py --out build/callbacks
"""
from hashlib import sha256
from pathlib import Path
from struct import unpack_from
import argparse
import json
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coff import end_code, validate_pe
from variants import cc, invoke, root, win


def emit(compiler, work):
    source = work/'callbacks.gy'
    files = [root/'tests/msvc_export_names.gy'] + [
        root/'examples'/(name+'.gy') for name in ('premul', 'pcm_double', 'affine')]
    source.write_bytes(b'\n'.join(p.read_bytes() for p in files))
    target = ['--target', 'windows-x64']
    invoke([compiler, 'check', '--export', source, '--json', *target], work)
    # Reuse the unmodified fast-fail observer with this same mixed header.
    for verb, name in [('object', 'callbacks.obj'), ('proof', 'callbacks.json'),
                       ('header', 'msvc_fastfail.h'), ('build', 'callbacks.exe')]:
        invoke([compiler, verb, source, '-o', work/name, *target], work)
    app = work/'callbacks.exe'
    assert int(invoke([app], work).stdout) == 41
    report = json.loads((work/'callbacks.json').read_bytes())
    obj = (work/'callbacks.obj').read_bytes()
    assert (report['format'], report['abi'], report['objectBytes']) == ('COFF', 'ms-x64', len(obj))
    exports = report['exports']
    expected = {'defined', 'v', 'j', 'data', 'byte_len', 'premul', 'pcm_double', 'affine'}
    assert len(exports) == len(expected) and {f['symbol'] for f in exports} == expected
    pairs = []
    for f in exports:
        offset, start = f['offset'], f['entryOffset']
        leaf = bytes.fromhex(f['hex'])
        assert leaf and obj[offset:offset+len(leaf)] == leaf
        if f['symbol'] == 'affine':
            assert leaf in app.read_bytes()
        pairs.append((obj[start:start+f['adapterBytes']], leaf))
    return exports, pairs


def linked_targets(exe, exports):
    """Follow the versioned public symbols, even when &affine is a local wrapper."""
    binary = exe.read_bytes()
    pe, = unpack_from('<I', binary, 60)
    preferred, = unpack_from('<Q', binary, pe+48)
    listing = exe.with_suffix('.map').read_text('ascii', errors='replace')
    rows = re.findall(r'(?mi)^\s*[0-9a-f]+:[0-9a-f]+\s+(\S+)\s+([0-9a-f]{16})\s', listing)
    addresses = {name: int(address, 16)-preferred for name, address in rows}
    assert len({addresses[f['linkSymbol']] for f in exports}) == len(exports)
    arguments = []
    for f in exports:
        start = addresses[f['linkSymbol']]
        pc = start + f['adapterBytes'] - len(end_code)
        arguments.append(f'{start:x}/{pc:x}')
    affine = next(f['linkSymbol'] for f in exports if f['symbol'] == 'affine')
    return arguments, addresses[affine]


def build(work, stem, sources, flags):
    units = []
    for source in sources:
        unit = work/(stem+'-'+source.stem+'.obj')
        cmd = ['cl.exe', '/nologo', '/O2', '/GL', '/Gy', '/Gw', '/W4', '/WX', '/I.', *flags,
               '/showIncludes', '/c', source, '/Fo'+str(unit)]
        p = subprocess.run(cmd, cwd=work, capture_output=True, timeout=120)
        log = p.stdout+p.stderr
        unit.with_suffix('.log').write_bytes(log)
        if p.returncode:
            raise AssertionError((source.name, log[-1800:].decode('utf8', 'replace')))
        if source.name == 'peer.c':
            intrin = any(s.strip().lower().endswith(b'\\intrin.h') for s in log.splitlines())
            assert intrin == ('/DGYEOL_DEBUG' in flags), (stem, 'intrin.h', intrin)
        units.append(unit)
    exe = work/(stem+'.exe')
    cmd = ['cl.exe', '/nologo', *units, 'callbacks.obj', '/Fe'+str(exe), '/link',
           '/LTCG', '/INCREMENTAL:NO', '/OPT:REF', '/OPT:ICF', '/MAP:'+str(exe.with_suffix('.map'))]
    p = subprocess.run(cmd, cwd=work, capture_output=True, timeout=120)
    exe.with_suffix('.log').write_bytes(p.stdout+p.stderr)
    assert p.returncode == 0 and exe.is_file(), (stem, (p.stdout+p.stderr)[-1600:])
    return exe


def observe_callback(exe, name, value):
    """Read the second-chance exception of this test's own x64 child.
    The exit status alone is shared by unrelated __fastfail reasons.
    """
    from ctypes import (POINTER, Structure, Union, WinDLL, WinError, byref, c_size_t, c_void_p,
                        get_last_error, sizeof)
    from ctypes.wintypes import BOOL, DWORD

    class Record(Structure):
        _fields_ = [('code', DWORD), ('flags', DWORD), ('record', c_void_p), ('address', c_void_p),
                    ('count', DWORD), ('parameters', c_size_t * 15)]

    class ExceptionInfo(Structure):
        _fields_ = [('record', Record), ('first', DWORD)]

    class Payload(Union):
        _fields_ = [('exception', ExceptionInfo), ('exit', DWORD), ('file', c_void_p)]

    class Event(Structure):
        _fields_ = [('kind', DWORD), ('pid', DWORD), ('tid', DWORD), ('u', Payload)]

    # DEBUG_EVENT from minwinbase.h. The exception is its largest member.
    assert sizeof(c_size_t) == 8 and sizeof(Event) == 176
    api = WinDLL('kernel32', use_last_error=True)

    def call(fn, types, *args):
        fn.argtypes = types
        fn.restype = BOOL
        if not fn(*args):
            raise WinError(get_last_error())

    event, errors = Event(), []
    # DEBUG_ONLY_THIS_PROCESS. Do not attach to any existing process.
    child = subprocess.Popen([exe, name, value], cwd=exe.parent, creationflags=0x2 | subprocess.CREATE_NO_WINDOW)
    while True:
        call(api.WaitForDebugEvent, [POINTER(Event), DWORD], byref(event), 30000)
        assert event.pid == child.pid
        action = 0x10002  # DBG_CONTINUE
        if event.kind in (3, 6) and event.u.file:  # process or DLL loaded
            call(api.CloseHandle, [c_void_p], event.u.file)
        if event.kind == 1:  # EXCEPTION_DEBUG_EVENT
            info = event.u.exception
            rec = info.record
            if not (info.first and rec.code == 0x80000003):  # loader breakpoint
                action = 0x80010001  # DBG_EXCEPTION_NOT_HANDLED
                errors.append((rec.code, info.first, rec.flags & 1,
                               rec.parameters[0] if rec.count else None))
        call(api.ContinueDebugEvent, [DWORD, DWORD, DWORD], event.pid, event.tid, action)
        if event.kind == 5:  # EXIT_PROCESS_DEBUG_EVENT
            break
    status = child.wait(timeout=30) & 0xffffffff
    assert status == event.u.exit == 0xc0000409, (name, status, errors)
    assert errors == [(0xc0000409, 0, 1, 5)], (name, value, errors)
    return dict(exception=hex(errors[0][0]), reason=errors[0][3], exit=hex(status))


def check_caller(work, stem, flags, exports, pairs):
    exe = build(work, stem, [work/'peer.c', root/'tests/check_msvc_export_callbacks.c'], flags)
    assert validate_pe(exe, pairs) == len(exports)
    args, address = linked_targets(exe, exports)
    result = json.loads(invoke([exe, *args], work).stdout)
    assert result['unwound'] == len(exports)
    result['affineEntryRVA'] = address
    result['samePointerAcrossUnits'] = result['affinePointerRVA'] == result['peerPointerRVA']
    debug = '/DGYEOL_DEBUG' in flags
    for name, limit, invalid in [('affine', '31', '4294967296'), ('defined', '15', '16')]:
        invoke([exe, name, limit], work)
        if debug:
            result['indirect ' + name] = observe_callback(exe, name, invalid)
    if debug:
        observer = build(work, stem+'-observe', [root/'tests/check_msvc_fastfail.c'], flags)
        for case in ('affine 4294967296 2 3', 'premul 256'):
            event = json.loads(invoke([observer, case], work).stdout)
            assert event == dict(exception='0xC0000409', reason=5, exit='0xC0000409'), (case, event)
            result[case] = event
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--out', type=Path, required=True, help='fresh evidence directory')
    opts = parser.parse_args()
    if not win or not __debug__:
        parser.error('requires Windows x64 with assertions enabled')
    compiler = opts.compiler.resolve()
    work = opts.out.resolve()
    work.mkdir(parents=True)
    digest = sha256(compiler.read_bytes()).hexdigest()
    exports, pairs = emit(compiler, work)
    (work/'peer.c').write_bytes(b'''#include "msvc_fastfail.h"
#if !defined(_MSC_VER) || !defined(_M_X64)
#error Expected native x64 MSVC
#endif
typedef int64_t (*Scalar)(int64_t, int64_t, int64_t);
Scalar peer_scalar(void) { return &affine; }
''')
    reports, failures = {}, {}
    for language, dialect in [('c11', ['/TC', '/std:c11']), ('cpp17', ['/TP', '/std:c++17'])]:
        for debug in (False, True):
            tag = language + ('-debug' if debug else '-release')
            flags = dialect + (['/DGYEOL_DEBUG'] if debug else [])
            try:
                reports[tag] = check_caller(work, tag, flags, exports, pairs)
            except (AssertionError, KeyError, OSError, ValueError, subprocess.SubprocessError) as error:
                failures[tag] = repr(error)
    assert digest == sha256(compiler.read_bytes()).hexdigest()
    report = dict(compilerSHA256=digest, callers=reports, failures=failures)
    (work/'results.json').write_text(json.dumps(report, indent=2), encoding='ascii')
    print(json.dumps(report))
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
