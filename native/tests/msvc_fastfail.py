"""Run from native in an x64 MSVC developer shell with build/gyeol.exe."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coff import validate_pe, windows_artifacts
from variants import cc, invoke, root, win


def run(work):
    source = work/'msvc_fastfail.gy'
    source.write_bytes(b'\n'.join((root/'examples'/(name+'.gy')).read_bytes().split(b'fn main(')[0]
                                  for name in ('affine', 'premul')))
    invoke([cc, 'check', '--export', source, '--json', '--target', 'windows-x64'], work)
    obj, entries = windows_artifacts(cc, source, work, None)
    expected = dict(scalar=[0, 12*3+5, 31*31+63],
                    lanes=[(x*6+127)//255 for x in (0, 1, 2, 127, 128, 149, 254, 255)])
    invalid = {'wide': 'affine 4294967296 2 3',  # becomes zero if narrowed to 32 bits
               'lower': 'affine 12 3 -1', 'upper': 'affine 31 32 63',
               'lane': 'premul 256'}  # only the final lane is out of range
    returned = dict(exception='0x00000000', reason=0, exit='0x00000000')
    # FAST_FAIL_INVALID_ARG is the first exception parameter, separate from NTSTATUS.
    fastfail = dict(exception='0xC0000409', reason=5, exit='0xC0000409')
    callers = {}
    for language, flags in [('c', ['/TC', '/std:c11']), ('c++', ['/TP', '/std:c++17'])]:
        exe = work/('caller-'+language+'.exe')
        subprocess.run(['cl.exe', '/nologo', '/O2', '/DGYEOL_DEBUG', '/I.', *flags,
                        root/'tests/check_msvc_fastfail.c', '/Fe'+str(exe),
                        '/link', obj, '/INCREMENTAL:NO'], cwd=work, check=True, timeout=120,
                       stdout=sys.stderr)
        assert validate_pe(exe, entries) == 2
        normal = json.loads(invoke([exe], work).stdout)
        assert normal == expected, (language, normal, expected)
        # Exercise the same child dispatch with legal boundary values.
        for arguments in ('affine 31 31 63', 'premul 255'):
            event = json.loads(invoke([exe, arguments], work).stdout)
            assert event == returned, (language, arguments, event)
        traps = {}
        for case, arguments in invalid.items():
            event = json.loads(invoke([exe, arguments], work).stdout)
            assert event == fastfail, (language, case, event)
            traps[case] = event
        callers[language] = dict(normal=normal, traps=traps)
    return callers


if __name__ == '__main__':
    if not __debug__ or not win:
        raise SystemExit('requires Python assertions and Windows x64 with MSVC')
    with TemporaryDirectory(dir=root/'build', prefix='msvc-fastfail-') as folder:
        print(json.dumps(run(Path(folder))))
