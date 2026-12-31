"""Exercise Windows readers at the instant an output becomes visible.

Run from native with tests/publish_readers.py --compiler build/gyeol.exe.
Only temporary compiler copies add a rendezvous after the rename. The
ordinary product has no instrumentation or reader-specific fallback.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import argparse, ctypes, json, subprocess, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import copy_compiler, invoke, root
from parallel_win_faults import substitute
from cache_durability_g06 import pinned


def forbidden(path, access):
    """Attempt an open only. Do not write, delete or change any attributes."""
    from ctypes import wintypes as w
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    create = k.CreateFileW
    create.argtypes = (w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE)
    create.restype = w.HANDLE
    h = create(str(path), access, 7, None, 3, 0x80, None)
    if h != ctypes.c_void_p(-1).value:
        k.CloseHandle(w.HANDLE(h))
        raise AssertionError(('competing open succeeded', access))
    assert ctypes.get_last_error() == 32, ctypes.get_last_error()


def probe(issuer, work, mutant):
    folder = work / ('closed' if mutant else 'shared')
    folder.mkdir()
    copy_compiler(folder)
    source = folder/'host/windows.gya'
    original = source.read_text('ascii')
    if mutant:
        original = substitute(original, '  imm rdx 1073807360\n  imm r8 1\n',
                              '  imm rdx 1073807360\n  imm r8 0\n')
    original = substitute(original, 'wide job-option ', 'bytes reader-marker R\nwide job-option ')
    # Pause at the successful rename's final close. The failure branch
    # can report different OS errors without moving this observation.
    close = ('  mov rcx r15\n  invoke iat:CloseHandle\n'
             '  imm rax 1\n  jmp publish-done\n')
    changed = substitute(original, close, """  imm rcx 2
  addr rdx reader-marker
  imm r8 1
  call win:write
  imm rcx 1500
  invoke iat:Sleep
""" + close)
    source.write_bytes(changed.encode('ascii'))
    result = folder/'probe.exe'
    invoke([issuer, 'rebuild', '-o', result], folder, timeout=240)
    return result


def observe(cc, work, reference, name, command, mutant, cache=None):
    signal = work/(name+'.signal')
    dest = work/(name+'.exe')
    tail = ['--incremental','private.gic'] if cache else []
    with signal.open('xb') as marker, subprocess.Popen(
            [cc, *command, '-o', dest, *tail], cwd=work, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=marker) as child:
        deadline = monotonic()+30
        while not signal.stat().st_size and child.poll() is None and monotonic()<deadline:
            sleep(.002)
        assert signal.read_bytes() == b'R' and child.poll() is None
        try:
            with pinned(dest) as f:
                assert f.read() == reference
        except PermissionError as error:
            assert mutant and error.winerror == 32, error
        else:
            assert not mutant, 'the no-sharing control allowed a reader'
        # Sharing reads must not let another opener modify or remove the image.
        for access in (0x40000000, 0x10000):
            forbidden(dest, access)
        assert child.poll() is None
        stdout, _ = child.communicate(timeout=15)
        assert child.returncode == 0 and json.loads(stdout)['ok']
        assert json.loads(stdout).get('incremental',{}).get('cache') == cache
    assert dest.read_bytes() == reference
    assert invoke([dest], work).stdout.strip() == b'42'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', required=True, type=Path)
    issuer = parser.parse_args().compiler.resolve(strict=True)
    assert sys.platform == 'win32' and __debug__
    with TemporaryDirectory(dir=root/'build', prefix='published-') as temp:
        work = Path(temp)
        (work/'example.gy').write_bytes(b'fn main()->i64{return 42;}\n')
        ref = work/'ref.exe'
        invoke([issuer,'build','example.gy','-o',ref], work)
        reference = ref.read_bytes()
        normal = probe(issuer, work, False)
        observe(normal, work, reference, 'serial', ['build','example.gy'], False)
        for label in ('written','hit'):
            observe(normal, work, reference, label, ['build','--jobs','2','example.gy'], False, label)
        observe(probe(issuer, work, True), work, reference, 'control',
                ['build','example.gy'], True)
    print(json.dumps(dict(readers=3, refusedOpens=8, rejectedMutants=1, executed=4)))


if __name__ == '__main__':
    main()
