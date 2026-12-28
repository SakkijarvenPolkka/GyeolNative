"""Hold back the second Windows worker and observe the first without a timing oracle.

Temporary compiler copies report whether rank one waited at admission or
completed before rank two was even created. A second copy without the
admission request must reproduce the old behavior on the same inputs.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from parallel_linux import PROGRAM
from parallel_win_faults import substitute
from variants import copy_compiler, invoke, root


def probe(compiler, work, old):
    folder = work / ('early' if old else 'wait')
    folder.mkdir()
    copy_compiler(folder)
    if old:
        path = folder/'src/statements.gy'
        request = '        if select_fn(-JOB_RUN) != rank { return select_fn(-JOB_ABORT); }\n'
        path.write_bytes(substitute(path.read_bytes().decode(), request, '').encode())
    host = folder/'host/windows.gya'
    text = host.read_text('ascii')
    # The first unadmitted worker sets an otherwise unused header word.
    text = substitute(text, '  jne job-admit-check\n', '''  jne job-admit-check
  imm rcx 1
  st rcx rdx 72
''')
    # During this observation rank one is the only worker. Its completion
    # word is 32 bytes into the first row. The bound only detects a hang.
    text = substitute(text, 'label job-spawn\n', '''label job-spawn
  cmpi rbx 1
  jne probe-continue
  imm rax 3000
  st rax rsp 248
label probe-wait
  getrip rdx job-view
  ld rax rdx 72
  test rax
  jne probe-report
  ld rax rdx 288
  test rax
  jne probe-report
  ld rax rsp 248
  subi rax 1
  je job-failed
  st rax rsp 248
  imm rcx 1
  invoke iat:Sleep
  jmp probe-wait
label probe-report
  imm rcx 2
  lea rdx rdx 72
  imm r8 1
  call win:write
label probe-continue
''')
    host.write_bytes(text.encode('ascii'))
    image = folder/'compiler.exe'
    invoke([compiler, 'rebuild', '-o', image], folder, timeout=240)
    return image


def run(compiler, work):
    src = work/'case.gy'
    src.write_bytes(PROGRAM.encode('ascii'))
    serial = work/'serial.exe'
    invoke([compiler, 'build', src, '-o', serial], work)
    observations = []
    for old in (False, True):
        image = probe(compiler, work, old)
        for jobs in (2, 3):
            out = work/f'program-{jobs}-{old}.exe'
            result = subprocess.run([image, 'build', '--jobs', str(jobs), src, '-o', out],
                                    cwd=work, stdin=subprocess.DEVNULL, capture_output=True, timeout=45)
            assert result.returncode == 0 and json.loads(result.stdout)['ok'], result
            assert result.stderr and set(result.stderr) == {int(not old)}, (old, jobs, result.stderr)
            assert out.read_bytes() == serial.read_bytes()
            assert invoke([out, '5'], work).stdout.strip() == b'42'
            observations.append(dict(jobs=jobs, earlyControl=old, passes=len(result.stderr)))
    return observations


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != 'win32':
        parser.error('requires a Windows host with at least two available workers')
    with TemporaryDirectory(prefix='admission-', dir=root/'build') as folder:
        print(json.dumps(run(args.compiler.resolve(strict=True), Path(folder))))
