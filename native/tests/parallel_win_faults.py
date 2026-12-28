"""Issue private Windows probes. The regular host has no injection hook."""
from pathlib import Path
from tempfile import TemporaryDirectory
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import copy_compiler, invoke

NAMES = ('empty', 'short', 'status', 'launch', 'late', 'wrongrow', 'nomem',
         'page', 'mapping', 'identity', 'spurious', 'wrongextent',
         'reorder', 'cancel', 'earlycancel', 'partial', 'completed')


def substitute(source, before, after):
    assert source.count(before) == 1, before
    return source.replace(before, after)


def instrument(source, name):
    early = '  st rax rbx 16\n  call guest:parse_program\n'
    child = '  jmp job-child-end\n'
    enter = 'label job-enter\n'
    done = '  st rdi rbx 32\n'
    launch = 'label job-spawn\n'
    sizing = '  st rcx r11 0\n  addi rax 8\n  st rax rdx 40\n'
    reserve = '  call win:reserve\n  test rax\n  je job-no-memory\n  putrip rax job-plan\n'
    view = '  call job-map\n  test rax\n  je job-child-error\n  mov r14 rax\n'
    changes = {
        'empty': (early, early.replace('  call guest:parse_program', '  imm rax 0\n  jmp job-child-end')),
        'short': (done, '  subi rdi 1\n' + done),
        'status': (child, '  imm rax 1\n' + child),
        'launch': (launch, launch + '  test rbx\n  jne job-spawn-end\n'),
        'late': (enter, enter + '  ld rax r14 8519960\n  test rax\n  jne job-child-error\n'),
        'wrongrow': (sizing, '  imm rcx 0\n' + sizing),
        'wrongextent': (sizing, '  addi rcx 1\n' + sizing),
        'spurious': (done, '  imm rdi -405\n' + done),
        'nomem': (reserve, reserve.replace('call win:reserve', 'imm rax 0')),
        'page': ('label job-page-bind\n', 'label job-page-bind\n  jmp job-page-bad\n'),
        'mapping': (view, view.replace('call job-map', 'imm rax 0')),
        'identity': (early, '  addi rax 1\n' + early),
    }
    if name in changes:
        return substitute(source, *changes[name])
    if name == 'reorder':
        count = re.search(r'imports 2 (\d+)\ndll KERNEL32.dll (\d+)\n', source)
        source = substitute(source, count[0],
                            f'imports 2 {int(count[1])+1}\ndll KERNEL32.dll {int(count[2])+1}\n'
                            'api QueryPerformanceCounter iat:QueryPerformanceCounter\n')
        # Every participant must be alive before any can finish. The
        # first waits for all other completion slots before recording
        # its timestamp. The joined controller reports the exact PIDs,
        # ranks, pass, time and number of concurrent processes.
        source = substitute(source, 'frame job-commit 0 3 ', 'frame job-commit 4 3 ')
        source = substitute(source, done, """  imm rax 1
  st rax rbx 8
  imm rax 1000
  st rax rsp 48
label test-live
  getrip rcx job-count
  getrip rdx job-view
  addi rdx 256
label test-next
  ld rax rdx 8
  test rax
  je test-busy
  addi rdx 64
  subi rcx 1
  jne test-next
  jmp test-joined
label test-busy
  ld rax rsp 48
  subi rax 1
  je job-commit-error
  st rax rsp 48
  imm rcx 1
  invoke iat:Sleep
  jmp test-live
label test-joined
  ld rax rbx 48
  cmpi rax 1
  jne test-observe
  imm rax 1000
  st rax rsp 48
label test-poll
  getrip rcx job-count
  mov rdx rbx
label test-check
  subi rcx 1
  je test-last
  addi rdx 64
  ld r10 rdx 32
  test r10
  jne test-check
  ld rax rsp 48
  subi rax 1
  je job-commit-error
  st rax rsp 48
  imm rcx 1
  invoke iat:Sleep
  jmp test-poll
label test-last
  imm rcx 2
  invoke iat:Sleep
label test-observe
  lea rcx rbx 8
  invoke iat:QueryPerformanceCounter
  test rax
  je job-commit-error
""" + done)
        source = substitute(source, 'frame job-execute 4 5 ', 'frame job-execute 12 5 ')
        waited = 'label job-waited\n'
        return substitute(source, waited, waited + """  ld rax r12 16
  st rax rsp 64
  ld rax r12 48
  st rax rsp 72
  ld rax r14 8519960
  st rax rsp 80
  ld rax r12 8
  st rax rsp 88
  getrip rax job-count
  st rax rsp 96
  imm rcx 2
  lea rdx rsp 64
  imm r8 40
  call win:write
""")
    if name in ('cancel', 'earlycancel'):
        source = substitute(source, early, """  st rax rbx 16
  imm rcx 30000
  invoke iat:Sleep
  jmp job-child-error
""")
        # Only the parent has a diagnostic stream. Report launched
        # child processes after each has reached the private barrier.
        position = 'label job-spawn-end\n'
        if name == 'earlycancel':
            source = substitute(source, '  cmp rbx r12\n  jb job-spawn\n', '  jmp job-spawn-end\n')
        return substitute(source, position, position + """  getrip r13 job-view
  addi r13 256
  imm r12 0
  imm rax 1000
  st rax rsp 248
label test-announced
  cmp r12 rbx
  jae test-announce-end
  ld rax r13 16
  test rax
  jne test-write-id
  ld rax rsp 248
  subi rax 1
  je job-failed
  st rax rsp 248
  imm rcx 1
  invoke iat:Sleep
  jmp test-announced
label test-write-id
  imm rcx 2
  lea rdx r13 16
  imm r8 8
  call win:write
  addi r13 64
  addi r12 1
  jmp test-announced
label test-announce-end
  imm rcx 30000
  invoke iat:Sleep
  jmp job-failed
""")
    if name == 'completed':
        # A process has written an exact positive length. Suspend that
        # rank inside its own code, before successful exit. The external
        # test receives that row and the next ordinal, then terminates
        # just the announced child within its own private test job.
        source = substitute(source, done, done + """  ld rax rbx 48
  cmpi rax 1
  jne test-completed
  imm rcx 30000
  invoke iat:Sleep
label test-completed
""")
        position = 'label job-spawn-end\n'
        return substitute(source, position, position + """  cmp rbx r12
  jne job-failed
  getrip r13 job-view
  addi r13 256
  imm rax 2000
  st rax rsp 248
label test-finished
  ld rax r13 32
  test rax
  jne test-expect
  ld rax rsp 248
  subi rax 1
  je job-failed
  st rax rsp 248
  imm rcx 1
  invoke iat:Sleep
  jmp test-finished
label test-expect
  getrip rdx job-plan
  ld rcx rdx 16
  ld rax r13 16
  cmp rcx rax
  jne job-failed
  imm rcx 2
  mov rdx r13
  imm r8 72
  call win:write
""")
    if name == 'partial':
        source = substitute(source, 'wide job-option ', 'bytes test-rendezvous P\nwide job-option ')
        write = '  mov r8 rdi\n  call win:write-all\n  test rax\n  je publish-stop\n'
        short = write.replace('  call win:write-all', '  shr r8 1\n  call win:write-all')
        return substitute(source, write, '  getrip rax job-request\n  cmpi rax 1\n  je test-full\n'
                          + short + """  imm rcx 2
  addr rdx test-rendezvous
  imm r8 1
  call win:write
  imm rcx 30000
  invoke iat:Sleep
  jmp publish-stop
label test-full
""" + write)
    raise ValueError(name)


def build(compiler, directory, names=NAMES):
    with TemporaryDirectory(prefix='process-probes-', dir=directory) as folder:
        work = Path(folder)
        copy_compiler(work)
        win = work / 'host/windows.gya'
        original = win.read_text('ascii')
        for name in names:
            target = (directory / (name + '.exe')).resolve()
            assert not target.exists()
            win.write_bytes(instrument(original, name).encode('ascii'))
            invoke([compiler, 'rebuild', '-o', target, '--target', 'windows-x64'],
                   work, timeout=240)
            assert target.is_file()
