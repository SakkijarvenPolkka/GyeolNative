"""Build fault-injected private compilers. No injection hook is shipped."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, copy_compiler, invoke


def variant(host, name):
    child = 'label job-child\n'
    done = '  st rdi rbx 0\n  imm rdi 0\n  jmp job-exit\n'
    fail = '  test rbx\n  jne job-child-other\n  jmp job-abort\nlabel job-child-other\n'
    # Empty, successful exit must fail the independent completion check.
    empty = '  test rbx\n  jne job-child-other\n  imm rdi 0\n  jmp job-exit\nlabel job-child-other\n'
    # Complete the first job after every other job and report actual ranks.
    reorder = """  getrip rax job-rank
  cmpi rax 1
  jne observed
  imm r10 1000000
label await-others
  getrip rax job-count
  getrip rdx job-output
label await-next
  subi rax 1
  je observed
  addi rdx 8
  ld rcx rdx 0
  test rcx
  jne await-next
  subi r10 1
  je job-abort
  imm rax 24
  syscall
  jmp await-others
label observed
  getrip rax job-rank
  addi rax 48
  st rax rsp 32
  lea rcx rsp 32
  imm rdx 1
  imm r8 2
  call write
"""
    if name in ('halt', 'haltwrite'):
        # A bounded wait lets the test send SIGKILL to its own compiler
        # after the rendezvous. Stop even when the supervising test dies.
        pause = """  imm rax 5
  st rax rsp 32
  imm rax 0
  st rax rsp 40
  lea rdi rsp 32
  imm rsi 0
  imm rax 35
  syscall
  int3
"""
        ready = """  imm rax 80
  st rax rsp 32
  lea rsi rsp 32
  imm rdx 1
  imm rdi 1
  imm rax 1
  syscall
"""
        if name == 'halt':
            source = variant(host, 'cancel')
            assert source.count(ready+'  int3\n') == 1
            return source.replace(ready+'  int3\n', ready+pause)
        normal = '  mov rdx rbx\n  call write-all\n'
        assert host.count(normal) == 1
        return host.replace(normal, """  getrip rax job-request
  cmpi rax 2
  jb test-whole
  mov rdx rbx
  shr rdx 1
  call write-all
  test rax
  jne io
""" + ready + pause + 'label test-whole\n' + normal)
    if name == 'cancel':
        # Rendezvous after PR_SET_PDEATHSIG and the parent-ID check.
        # Deliberately interrupt the coordinator. The pipe stays open
        # while a child lives. Any child left behind emits a second byte.
        host = host.replace('frame job-execute 1 5 ', 'frame job-execute 2 5 ')
        a = 'label job-reap\n'
        b = a + """  cmp rbx r12
  jne job-failed
  getrip rsi job-output
  imm r10 1000000
label cancel-await
  ld rax rsi 0
  test rax
  jne cancel-ready
  subi r10 1
  je job-failed
  imm rax 24
  syscall
  jmp cancel-await
label cancel-ready
  addi rsi 8
  subi rbx 1
  jne cancel-await
  imm rax 80
  st rax rsp 32
  lea rsi rsp 32
  imm rdx 1
  imm rdi 1
  imm rax 1
  syscall
  int3
"""
        assert host.count(a) == 1
        host = host.replace(a, b)
        a = '  putrip rax job-rank\n'
        b = a + """  getrip rsi job-output
  muli rbx 8
  add rsi rbx
  st rax rsi 0
  imm rax 1
  st rax rsp 32
  imm rax 0
  st rax rsp 40
  lea rdi rsp 32
  imm rsi 0
  imm rax 35
  syscall
  imm rax 76
  st rax rsp 32
  lea rsi rsp 32
  imm rdx 1
  imm rdi 1
  imm rax 1
  syscall
  jmp job-abort
"""
        assert host.count(a) == 1
        return host.replace(a, b)
    if name == 'limits':
        for path, fixture in (('/proc/self/cgroup', 'membership'),
                              ('/sys/fs/cgroup', 'quotas')):
            assert host.count(path) == 1
            host = host.replace(path, fixture)
        name = 'reorder'
    if name == 'reorder':
        rejection = 'label job-reject\n'
        tag = 'text job-option '
        assert host.count(rejection) == host.count(tag) == 1
        host = host.replace(tag, 'bytes job-retry-mark R\n' + tag)
        host = host.replace(rejection, rejection + """  imm rdi 2
  addr rsi job-retry-mark
  imm rdx 1
  imm rax 1
  syscall
""")
        marker = 'frame job-commit 0 3 rbx rsi rdi\n'
        assert host.count(marker) == 1
        host = host.replace(marker, marker.replace(' 0 3 ', ' 1 3 '))
    a, b = {
        'fail': (child, child + fail),
        'empty': (child, child + empty),
        'short': (done, '  subi rdi 1\n' + done),
        'spurious': (done, '  imm rdi -405\n' + done),
        'wrongextent': ('  st rcx r11 0\n  addi rax 8\n  putrip rax job-cursor',
                        '  addi rcx 1\n  st rcx r11 0\n  addi rax 8\n  putrip rax job-cursor'),
        'reorder': (done, reorder + done),
        'postsignal': (done, done.replace('  imm rdi 0', '  int3\n  imm rdi 0')),
        'signal': (child, child + '  test rbx\n  jne signal-other\n  int3\nlabel signal-other\n'),
        'nomem': ('  imm rax 9\n  syscall\n  test rax\n  jle job-no-memory\n',
                  '  imm rax -12\n  test rax\n  jle job-no-memory\n'),
        'late': (child, child + '  ld rax r14 8519960\n  test rax\n  jne job-abort\n'),
        'wrongrow': ('  st rcx r11 0\n  addi rax 8\n  putrip rax job-cursor',
                     '  imm rcx 0\n  st rcx r11 0\n  addi rax 8\n  putrip rax job-cursor'),
        'launch': ('label job-spawn\n', 'label job-spawn\n  test rbx\n  jne job-reap\n'),
        'procfd': ('  imm r8 4096\n  imm rax 265\n  syscall\n  test rax\n  je publish-finished',
                   '  imm rax -1\n  test rax\n  je publish-finished'),
        'unsupported': ('  imm rdx 4784129\n  imm rax 257\n  syscall\n  test rax\n  jl publish-unavailable',
                        '  imm rax -95\n  test rax\n  jl publish-unavailable'),
        'partial': ('  mov rdx rbx\n  call write-all\n',
                    '  mov rdx rbx\n  shr rdx 1\n  call write-all\n  int3\n'),
    }[name]
    assert host.count(a) == 1
    return host.replace(a, b)


def build(compiler, destination, names=('fail', 'empty', 'short', 'reorder', 'signal', 'postsignal', 'launch', 'partial', 'late', 'wrongrow', 'cancel', 'nomem',
                                        'procfd', 'unsupported', 'limits', 'spurious', 'wrongextent', 'halt', 'haltwrite')):
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        copy_compiler(work)
        adapter = work / 'host/linux.gya'
        original = adapter.read_text('ascii')
        for name in names:
            output = destination / name
            assert not output.exists()
            adapter.write_bytes(variant(original, name).encode('ascii'))
            invoke([compiler, 'rebuild', '-o', output, '--target', 'linux-x64'], work, timeout=240)
            assert output.is_file()


if __name__ == '__main__':
    build(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else cc, Path.cwd())
