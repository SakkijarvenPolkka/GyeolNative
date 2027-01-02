"""Audit Gyeol's bootstrap inputs before executing a new compiler.

From native/ run python -I -B -S tests/native_integrity.py, then after
bootstrap add --standalone and run tests/runtime_deps.py. Its portable.pair
already requires an empty-PATH self-rebuild identical to the installed host.
This is a review gate for declared dependencies, not a sandbox or proof of
arbitrary machine code. Explicit @extern in user programs stays supported.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse, json, re, shutil, sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from cert_broker_role import broker_sites, LIN, WINHOST
# The compiler and seed manifests use hs_sources. Assembly, the lexicon
# and the standalone history tool enter through separate inputs.
UNITS = ('platform/sources.txt', 'seed/sources.txt')
AUX = 'platform/inputs.txt'
OS_DLLS = {'kernel32.dll', 'shell32.dll'}
LIBRARIES = {'host/windows.gya': OS_DLLS,
             'host/history.gya': OS_DLLS | {'bcrypt.dll'},
             'host/services.gya': OS_DLLS | {'ntdll.dll'}}
# Include the optional cache's file publication and module path operations.
EXPORTS = {
    'kernel32.dll': set("""CloseHandle CompareStringOrdinal CreateDirectoryW CreateFileW
        CreateProcessW DeleteFileW ExitProcess FindClose FindFirstFileW FindNextFileW
        FlushFileBuffers GetCommandLineW GetConsoleMode GetCurrentProcessId
        GetCurrentThreadStackLimits GetExitCodeProcess GetFileAttributesW
        GetFileInformationByHandle GetFileSizeEx GetFileType GetLastError GetModuleFileNameW
        GetStdHandle GetSystemTimeAsFileTime GetTickCount64 MoveFileExW MultiByteToWideChar
        QueryPerformanceCounter QueryPerformanceFrequency ReadFile SetFileInformationByHandle SetFilePointerEx
        Sleep VirtualAlloc VirtualFree WaitForSingleObject WideCharToMultiByte WriteFile lstrlenW""".split()),
    'shell32.dll': {'CommandLineToArgvW'}, 'ntdll.dll': {'NtCreateFile'},
    'bcrypt.dll': {'BCryptHash', 'BCryptOpenAlgorithmProvider'}}
# Extra KERNEL32 entry points are approved only in their owning host frames.
# The normal run command and ic:compiler (the cache key) are separate paths.
JOB_CALLS = {
    'job-section-new': 'CreateFileMappingW',
    'job-map': 'MapViewOfFile',
    'job-budget': 'GetProcessAffinityMask GlobalMemoryStatusEx K32GetProcessMemoryInfo QueryInformationJobObject',
    'job-keeper-open': 'CreateJobObjectW SetInformationJobObject',
    'job-launch': 'InitializeProcThreadAttributeList UpdateProcThreadAttribute DeleteProcThreadAttributeList',
    'job-release': 'UnmapViewOfFile',
    'win:publish-image': 'GetFullPathNameW',
}
JOB_APIS = {symbol: frame for frame, names in JOB_CALLS.items() for symbol in names.split()}
# x86-64 Linux file I/O, memory, time, identity, resource queries and publication.
# fork/wait4/prctl/getppid in the same-image worker are checked separately below.
LINUX = {0, 1, 3, 5, 8, 9, 11, 17, 39, 60, 74, 97, 98, 99, 204, 228, 257, 263, 265, 316}
WORKER = {57: 'job-spawn', 61: 'job-wait', 157: 'job-child', 110: 'job-child'}
TOOL = re.compile(r'(?i)\b(?:gcc|g\+\+|clang(?:\+\+)?|llvm|libgcc|msvcrt|ucrtbase|libc\.so)'
                  r'(?=\W|\d|$)|\b(?:cmd|powershell|cl)\.exe\b|/bin/(?:ba)?sh\b')
PROCESS = re.compile(r'(?i)@\s*extern\b|\b(?:_?exec(?:[lv][ep]{0,2}|veat)?|_?popen|'
                     r'_?system|_?spawn[lv]?[ep]{0,2}|v?fork|syscall|CreateProcess\w*|WinExec|ShellExecute\w*|'
                     r'LoadLibrary\w*|GetProcAddress|dlopen|dlsym|posix_spawn\w*)\s*\(')


def require(ok, where, detail):
    if not ok:
        raise ValueError(f'{where} - {detail}')


def text(root, name):
    p = root / name
    require(p.resolve() == p and p.is_file(), name, 'expected a regular local input')
    data = p.read_bytes()
    require(b'\0' not in data and b'\r' not in data.replace(b'\r\n', b''), name, 'invalid text')
    return data.decode('utf8').replace('\r\n', '\n')


def listing(name, data):
    rows = data.removesuffix('\n').split('\n')
    require(len({s.casefold() for s in rows}) == len(rows), name, 'duplicate path')
    if name in UNITS:
        require(len(rows) >= 2 and rows[0] == 'platform/abi.gy', name, 'missing first ABI unit')
        for i, path in enumerate(rows[1:], 2):
            require(re.fullmatch(r'src/[A-Za-z0-9_-]+\.gy', path), f'{name}:{i}', repr(path))
    else:
        require(set(rows) == {'host/windows.gya', 'host/linux.gya', 'host/program.gya',
                              'host/services.gya', 'platform/words.txt'}, name, 'review host inputs')
    return set(rows)


def gyeol(name, data):
    # Keep quoted // intact. Comments end at a physical line break.
    code = re.sub(r'"(?:\\.|[^"\\\n])*"|//[^\n]*',
                  lambda m: '' if m[0].startswith('//') else m[0], data)
    hit = PROCESS.search(code) or TOOL.search(code)
    if hit:
        raise ValueError(f'{name}:{code.count(chr(10), 0, hit.start()) + 1} - review {hit[0]!r}')


def windows_worker(name, rows, apis, invokes):
    extra = {'iat:' + symbol for symbol in JOB_APIS}
    if not extra.intersection(apis | invokes) and not any(frame == 'job-launch' for frame, _, _ in rows):
        return False
    require(extra <= apis & invokes, name, 'incomplete Windows worker API set')
    launch = [row for frame, _, row in rows if frame == 'job-launch']
    require(sum(row.startswith('frame job-launch ') for row in launch) == 1, name, 'worker frame')
    seen = set()
    for frame, label, row in rows:
        if row.startswith('invoke iat:'):
            symbol = row.removeprefix('invoke iat:')
            if symbol in JOB_APIS:
                require(JOB_APIS[symbol] == frame, name, f'unexpected {symbol} in {frame}')
                seen.add(symbol)
            if symbol == 'GetModuleFileNameW':
                if frame == "entry" and label == "cert:enter":
                    require(sum(r == "invoke iat:GetModuleFileNameW" and lab == "cert:enter" for _,lab,r in rows) == 1, name, "sibling identity")
                    continue
                require(frame in ('job-launch', 'ic:compiler'), name, 'unexpected module path query')
        if row == 'call job-launch':
            require(frame == 'job-execute', name, 'worker caller')
    require(seen == set(JOB_APIS), name, 'missing Windows worker API calls')
    # Track both the option dispatch and its sole command template. Only the
    # rank and the section + batch handles are formatted. No user path.
    references = [row for _, _, row in rows if set(row.split()[1:]) &
                  {'job-command', 'job-worker-option', 'job-launch', 'job-spawn'} and not row.startswith('frame ')]
    require(references == ['addr rdx job-worker-option', 'label job-spawn', 'addr r8 job-command',
                           'jb job-spawn', 'call job-launch', r'wide job-worker-option --gyeol-worker\00',
                           r'wide job-command gyeol\20--gyeol-worker\20%u\20%u\20%u\00'],
            name, 'review worker dispatch or command')
    entry = '\n'.join(row for frame, _, row in rows if frame == 'entry')
    require('cmpi rsi 5\njne job-options\nld rcx rbx 8\naddr rdx job-worker-option\n'
            'call win:wide-different\ntest rax\njne job-options\ncall job-child\n'
            'mov rcx rax\ninvoke iat:ExitProcess\n' in entry, name, 'worker dispatch')
    # Track the explicit lpApplicationName buffer across the back edge.
    # GetModuleFileNameW(NULL, ...) must succeed without truncation and no
    # later instruction may repurpose that pointer or choose another launcher.
    body = '\n'.join(launch)
    require([s for s in launch[1:] if 'rdi' in s.split()] ==
            ['mov rdi rax', 'mov rdx rdi', 'mov rcx rdi', 'mov rcx rdi'] and
            [s for s in launch if s.startswith('call ')] ==
            ['call job-keeper-open', 'call win:fill', 'call win:reserve', 'call win:reserve',
             'call win:path', 'call job-free', 'call job-free'] and
            [s[11:] for s in launch if s.startswith('invoke iat:')] ==
            ['GetModuleFileNameW', 'InitializeProcThreadAttributeList', 'GetLastError',
             'InitializeProcThreadAttributeList', 'UpdateProcThreadAttribute', 'UpdateProcThreadAttribute',
             'CreateProcessW', 'CloseHandle', 'DeleteProcThreadAttributeList'],
            name, 'review worker path lifetime')
    require('imm rdx 65536\ncall win:reserve\ntest rax\nje job-no-memory\nmov rdi rax\n'
            'imm rcx 0\nmov rdx rdi\nimm r8 32768\ninvoke iat:GetModuleFileNameW\ntest rax\n'
            'je job-no-fork\ncmpi rax 32768\njae job-no-fork\n' in body,
            name, 'worker executable must be this module')
    # Bind the application startup record, two inherited handles and job
    # handle to their actual stack slots, independent of frame placement.
    slots = re.search(r'imm rax 112\nst32 rax rsp (\d+)\ngetrip rax job-section\nst rax rsp (\d+)\n'
                      r'getrip rax job-batch\nst rax rsp (\d+)\ngetrip rax job-keeper\nst rax rsp (\d+)\n', body)
    require(slots, name, 'worker startup handles')
    startup, section, batch, keeper = map(int, slots.groups())
    require(section + 8 == batch and batch + 8 == keeper and
            f'st rax rsp {startup + 104}\nmov rcx rsi\nimm rdx 2\n' in body,
            name, 'worker attribute list')
    for attribute, offset, size in ((0x20002, section, 16), (0x2000d, keeper, 8)):
        require(f'mov rcx rsi\nimm rdx 0\nimm r8 {attribute}\nlea r9 rsp {offset}\n'
                f'imm rax {size}\nst rax rsp 32\nimm rax 0\nst rax rsp 40\nst rax rsp 48\n'
                'invoke iat:UpdateProcThreadAttribute\ntest rax\nje job-no-fork\n' in body,
                name, 'worker handle or job list')
    require(re.search(r'label job-spawn\nlea rcx rsp (\d+)\nimm rdx 128\naddr r8 job-command\n'
                      rf'lea r9 rbx 1\nld rax rsp {section}\nst rax rsp 32\nld rax rsp {batch}\nst rax rsp 40\n'
                      r'call win:path\ncmpi rax 128\njae job-spawn-end\nmov rcx rdi\nlea rdx rsp \1\n'
                      r'imm r8 0\nimm r9 0\nimm rax 1\nst rax rsp 32\nimm rax 524296\nst rax rsp 40\n'
                      rf'imm rax 0\nst rax rsp 48\nst rax rsp 56\nlea rax rsp {startup}\nst rax rsp 64\n'
                      r'lea rax rsp \d+\nst rax rsp 72\ninvoke iat:CreateProcessW\ntest rax\nje job-spawn-end\n',
                      body), name, 'worker spawn arguments')
    return True


def assembly(name, data):
    # hs_messages consumes > and | records as literal catalog, diagnostics
    # and C header templates (including __clang__). They are not instructions.
    approved = broker_sites(name, data)
    message = name == 'host/program.gya'
    dll = frame = label = ''
    mode = 'all'
    # Two Linux streams. An intervening Windows or owners-only operation
    # cannot establish the syscall number in the basic Linux program.
    previous = {'basic': (), 'owners': ()} if name == 'host/program.gya' else {'all': ()}
    launch_args, path_uses, caller_path, windows = [], [], [], []
    worker, runner, apis, invokes = [], [], set(), set()
    for line, raw in enumerate(data.split('\n'), 1):
        row = re.sub(r'(?<!\S)#.*', '', raw).strip()
        if not row or (message and row[0] in '|>'):
            continue
        if row == 'endmsg':
            message = False
        where = f'{name}:{line}'
        fields = row.split()
        op = fields[0]
        # hs_string accepts \HH in data, including DLL and API names.
        decoded = re.sub(r'\\([0-9a-fA-F]{2})', lambda m: chr(int(m[1],16)), row)
        require(not TOOL.search(decoded) and not PROCESS.search(decoded), where, 'external tool or process')
        require(not set(fields[1:]).intersection(('on','syscall','invoke','dll','api')),
                where, 'put dependency directives on separate lines')
        if op == 'on':
            require(name in ('host/program.gya', 'host/services.gya') and len(fields) == 2
                    and fields[1] in ('all','basic','owners','linux','windows'),
                    where, 'invalid target clause')
            mode = fields[1]
            continue
        if op in ('label','frame'):
            require(len(fields) >= 2, where, 'missing name')
        if op == 'frame':
            frame = fields[1]
            label = ''
        if op == 'label':
            label = fields[1]
        if name == 'host/windows.gya':
            if fields == ["invoke","iat:GetModuleFileNameW"] and label == "cert:enter":
                require((line,"module") in approved, where, "unreviewed identity query")
            windows.append((frame, label, ' '.join(fields)))
        if op == 'dll':
            require(len(fields) == 3 and fields[1].lower() in LIBRARIES.get(name, ()), where, row)
            dll = fields[1].lower()
        if op == 'api':
            allowed = EXPORTS.get(dll, set())
            if name == 'host/windows.gya' and dll == 'kernel32.dll':
                allowed = allowed.union(JOB_APIS)
            require(len(fields) == 3 and fields[1] in allowed and
                    fields[2] == 'iat:' + fields[1] and fields[2] not in apis, where, row)
            apis.add(fields[2])
        if op in ('call','jmp') and len(fields) == 2:
            require(not PROCESS.fullmatch(fields[1]+'('), where, row)
        if op == 'invoke':
            require(len(fields) == 2 and fields[1].startswith('iat:'), where, row)
            invokes.add(fields[1])
        if name == 'host/windows.gya' and label in ('spawn', 'have-spawn-argv') and 'rdx' in fields:
            caller_path.append(fields[:3])
        if frame == 'win:run':
            if label == 'win:launch':
                launch_args.append(' '.join(fields))
            if 'rbx' in fields and op != 'frame':
                path_uses.append(' '.join(fields))
        if any(s in fields for s in ('win:run', 'win:launch', 'CreateProcessW', 'iat:CreateProcessW')):
            require(name == 'host/windows.gya', where, 'unexpected process reference')
            if op == 'call' and fields == ['call','win:run'] and label == 'have-spawn-argv':
                require(caller_path == [['lea', 'rdx', 'rsp']], where, 'review the generated program path')
                runner.append('call')
            elif fields == ["call", "win:run"] and (line, "sibling") in approved:
                require(frame == "entry" and label == "cert:append", where, "sibling launcher")
            elif op == 'frame' and fields[1] == 'win:run':
                runner.append('frame')
            elif fields in (['je','win:launch'], ['label','win:launch']) and frame == 'win:run':
                runner.append(op)
            elif fields == ['invoke','iat:CreateProcessW'] and frame == 'win:run' and label == 'win:launch':
                # The explicit application argument must still come from the caller,
                # separately from the command line. Review any change in that ABI.
                require(path_uses == ['mov rbx rdx', 'mov rcx rbx'] and
                        launch_args[-5:-1] == ['mov rcx rbx', 'mov rdx r12', 'imm r8 0', 'imm r9 0'],
                        where, 'review launcher arguments')
                runner.append('invoke')
            elif fields == ['invoke','iat:CreateProcessW'] and frame == 'job-launch' and label == 'job-spawn':
                pass  # Checked separately against the worker ABI after scanning the whole file.
            elif fields == ['api','CreateProcessW','iat:CreateProcessW']:
                runner.append('api')
            else:
                raise ValueError(f'{where} - unexpected process reference {row}')
        for profile in previous:
            if mode not in ('all', 'linux', profile):
                continue
            if op == 'syscall':
                source = previous[profile]
                require(name in ('host/linux.gya', 'host/program.gya') and len(fields) == 1
                        and len(source) == 3 and source[:2] == ['imm', 'rax'], where, 'unreviewed system call')
                number = int(source[2])
                if number == 25:
                    require(name == 'host/linux.gya' and frame == 'buffer-space' and label == 'buffer-grow',
                            where, 'unexpected remap outside owned buffer growth')
                elif name == "host/linux.gya" and (line, number) in approved:
                    require(number in (89, 59) and label == ("cert:enter" if number == 89 else "cert:append"), where, "sibling syscall")
                elif number in WORKER:
                    require(name == 'host/linux.gya' and frame == 'job-execute' and label == WORKER[number],
                            where, 'unexpected worker operation')
                    worker.append(number)
                else:
                    require(number in LINUX, where, f'unreviewed Linux syscall {number} ({profile})')
            previous[profile] = fields
        require(op != 'syscall' or mode != 'windows', where, 'unexpected Windows syscall')
    if name == 'host/windows.gya':
        require(runner == ['call','frame','je','label','invoke','api'], name, 'review the Windows run path')
        return apis, invokes, windows_worker(name, windows, apis, invokes)
    if worker:
        require(sorted(worker) == sorted(WORKER), name, 'review the fork, wait and child lifecycle')
    return apis, invokes, bool(worker)


def audit(root):
    units = set()
    for manifest in (*UNITS, AUX):
        units.update(listing(manifest, text(root, manifest)))
    units.add('host/history.gya')
    found = {p.relative_to(root).as_posix() for folder in ('src','host') for p in (root/folder).iterdir()}
    expected = {n for n in units if n.startswith(('src/','host/'))}
    require(found == expected, 'src/host', f'unlisted or missing inputs {sorted(found ^ expected)}')
    asm = {}
    for name in sorted(units):
        data = text(root, name)
        if name in ("host/linux.gya","host/windows.gya"):
            require(len(broker_sites(name, data)) == 2, name, "required sibling dispatch")
        if name.endswith('.gya'):
            asm[name] = assembly(name, data)
        elif name.endswith('.gy'):
            gyeol(name, data)
    for name, (_, invoked, _) in asm.items():
        table = 'host/services.gya' if name == 'host/program.gya' else name
        require(invoked <= asm[table][0], name, f'unreviewed invokes {sorted(invoked - asm[table][0])}')
    return dict(gy=sum(s.endswith('.gy') for s in units), gya=len(asm),
                workerFork=asm['host/linux.gya'][2], workerImage=asm['host/windows.gya'][2])


def broker_controls(root):
    changes = {
        LIN: [
            ('addr rdi ic:self','addr rdi cert:gate'), ('mov rsi r13','mov rsi r12'),
            ('mov rdi rsp','mov rdi r13'), ('muli rdx 8','muli rdx 16'),
            ('imm rax 89','imm rax 59'), ('imm rax 59','imm rax 322'),
            (r'text ic:self /proc/self/exe\00',r'text ic:self /proc/1/exe\00'),
            (r'text cert:gate gyeol-cert\00',r'text cert:gate other\00'),
            ('label cli-more','label cli-more\n  imm rax 89\n  syscall'),
            ('label cli-more','label cli-more\n  imm rax 59\n  syscall'),
            ('label cli-more','label cli-more\n  jmp cert:append'),
        ],
        WINHOST: [
            ('invoke iat:GetModuleFileNameW','invoke iat:GetCommandLineW'),
            ('mov rdx r12\n  lea r8 rsp 160','mov rdx r13\n  lea r8 rsp 160'),
            ('lea r8 rsp 160','lea r8 rsp 168'), ('cmp rax r13','cmp rax r12'),
            ('call win:run','call job-launch'), ('invoke iat:GetCommandLineW\n  st rax rsp 160','imm rax 0\n  st rax rsp 160'),
            (r'wide cert:gate gyeol-cert.exe\00',r'wide cert:gate other.exe\00'),
            ('ja cert:abnormal', 'ja cert:no-gate'),
            ('label win:wait-failed\n  imm rbx -2', 'label win:wait-failed\n  imm rbx -1'),
            ('ld32 rbx rsp 208\n  jmp win:close', 'ld8 rbx rsp 208\n  jmp win:close'),
            ('certifier_abnormal_exit', 'certifier_unavailable'),
            ('label options\n','label options\n  call win:run\n'),
            ('label options\n','label options\n  invoke iat:GetModuleFileNameW\n'),
            ('label options\n','label options\n  jmp cert:append\n'),
            ('mov rcx rbx\n  mov rdx r12\n  imm r8 0\n  imm r9 0\n  invoke iat:CreateProcessW',
             'imm rcx 0\n  mov rdx r12\n  imm r8 0\n  imm r9 0\n  invoke iat:CreateProcessW'),
        ],
    }
    refused = {}
    for name, cases in changes.items():
        data = text(root,name)
        assembly(name,data)
        for before, after in cases:
            assert before in data, before
            changed = data.replace(before,after,1)
            try:
                assembly(name,changed)
            except ValueError:
                continue
            raise ValueError('Accepted a broker mutation in '+name+': '+before)
        refused[name] = len(cases)
    return refused


def controls():
    # Test the same parsers, without touching the working tree or running a fixture.
    tests = [
        (listing, UNITS[0], 'platform/abi.gy\nsrc/bridge.cpp\n'),
        (listing, UNITS[1], 'platform/abi.gy\nsrc/../other.gy\n'),
        (gyeol, 'src/unit.gy', '@extern("other.dll","entry") fn renamed()->i32;'),
        (gyeol, 'src/unit.gy', 'fn entry()->i64 { return system("other"); }'),
        (assembly, 'host/linux.gya', r'bytes tool \63\6c\61\6e\67\00'),
        (assembly, 'host/services.gya', 'dll other.dll 1\napi Entry iat:Entry'),
        (assembly, 'host/services.gya', 'dll KERNEL32.dll 1\napi LoadLibraryW iat:ReadFile'),
        (assembly, 'host/program.gya', 'on basic\nimm rax 59\non owners\nimm rax 0\non linux\nsyscall'),
        (assembly, 'host/linux.gya', 'imm rax 25\nsyscall'),
        (assembly, 'host/linux.gya', 'imm rax 59\nsyscall'),
        (assembly, 'host/linux.gya', 'imm rax 322\nsyscall'),
        (assembly, 'host/linux.gya', 'mov rax rdx\nsyscall'),
        (assembly, 'host/linux.gya', 'imm rax 57\nsyscall')]
    for check, name, sample in tests:
        try:
            check(name, sample)
        except ValueError:
            continue
        raise ValueError(f'{name} - accepted negative control {sample!r}')
    return len(tests)


def worker_controls(sources):
    # Mutate only in memory. An unfound anchor indicates a changed ABI to review.
    cases = []
    if sources['workerImage']:
        name = 'host/windows.gya'
        data = text(ROOT, name)
        start = data.index('frame job-launch ')
        stop = data.index('frame job-execute ', start)
        frame = data[start:stop]
        for before, after in (
                ('mov rcx rdi', 'imm rcx 0'),
                ('mov rdx rdi', 'mov rdx rsi'),
                ('cmpi rax 32768', 'cmpi rax 65536'),
                ('imm r8 131074', 'imm r8 0'),
                ('imm rax 524296', 'imm rax 8'),
                ('addr r8 job-command', 'addr r8 user-command'),
                ('call win:path', 'call win:path\n  mov rdi rsi'),
                ('invoke iat:CreateProcessW', 'invoke iat:CreateProcessW\n  invoke iat:CreateProcessW')):
            require(before in frame, name, f'unknown worker control {before}')
            cases.append((name, data[:start]+frame.replace(before, after, 1)+data[stop:]))
        cases.append((name, data.replace(r'job-command gyeol\20', r'job-command other\20')))
        cases.append((name, data.replace('call job-child\n', 'call job-prepare\n')))
        cases.append((name, data+'\nframe extra 0 0\n  invoke iat:MapViewOfFile\nend 1\n'))
        # The producer window must not gain a whole-file mapping.
        for symbol in ('MapViewOfFile','UnmapViewOfFile','CreateFileMappingW'):
            cases.append((name, data.replace('label ic:load-self\n',
                                              'label ic:load-self\n  invoke iat:'+symbol+'\n')))
        start = data.index('frame job-map ')
        stop = data.index('end 1', start)
        cases.append((name, data[:start]+data[start:stop].replace('invoke iat:MapViewOfFile', '')+data[stop:]))
    if sources['workerFork']:
        name = 'host/linux.gya'
        data = text(ROOT, name)
        for original, number in ((57, 59), (61, 322), (157, 57)):
            cases.append((name, data.replace(f'imm rax {original}\n', f'imm rax {number}\n')))
    for name, changed in cases:
        try:
            assembly(name, changed)
        except ValueError:
            continue
        raise ValueError(f'{name} - accepted worker mutation')
    return len(cases)


def image_check(raw, role, windows):
    """Match actual DLLs and symbols with the checked host, including the seed."""
    from runtime_deps import imports
    from struct import unpack_from
    source = {'compiler': 'host/windows.gya', 'history': 'host/history.gya',
              'program': 'host/services.gya'}[role]
    if windows:
        require(raw.startswith(b'MZ'), role, 'expected PE')
    else:
        require(raw.startswith(b'\x7fELF') and unpack_from('<H', raw, 18) == (62,),
                role, 'expected Linux x86-64')
    found = imports(raw)
    expected = LIBRARIES[source] if windows else set()
    require(set(found) == expected, role, f'unexpected imports {sorted(found)}')
    if windows:
        declared = assembly(source, text(ROOT, source))[0]
        names = []
        for dll, symbols in found.items():
            allowed = EXPORTS[dll]
            if role == 'compiler' and dll == 'kernel32.dll':
                allowed = allowed.union(JOB_APIS)
            require(set(symbols) <= allowed, role, f'unreviewed {dll} imports {symbols}')
            require('CreateProcessW' not in symbols or role == 'compiler', role, 'extra launcher')
            names.extend('iat:' + symbol for symbol in symbols)
        require(len(names) == len(declared) and set(names) == declared,
                role, f'import table differs from {source}: {sorted(set(names) ^ declared)}')
    return sorted(found)


def refuse(raw, windows):
    try:
        image_check(raw, 'program', windows)
    except (AssertionError, ValueError):
        return
    raise ValueError('accepted a non-standalone program')


def foreign_controls(work, build):
    """Parse real imports independently, then reject them. Never execute these images."""
    from runtime_deps import rejected
    from foreign import audit as foreign_image
    count = 0
    for target, lib, symbol in [('windows-x64', 'msvcrt.dll', '_getpid'),
                                ('linux-x64', 'libc.so.6', 'getpid')]:
        dep = work/(target + '.gy')
        dep.write_bytes((f'@extern("{lib}","{symbol}") fn renamed()->i32;\n'
                         '@unsafe fn main()->i64 { return renamed(); }\n').encode())
        images = build(dep, target)
        require(images, dep, 'no dependency controls')
        for raw in images:
            require(lib.encode()+b'\0' in raw and symbol.encode()+b'\0' in raw, dep, 'missing import')
            foreign_image(raw, target, [(lib, [symbol])])
            rejected(raw, OS_DLLS | {'ntdll.dll'} if target == 'windows-x64' else set())
            refuse(raw, target == 'windows-x64')
            count += 1
    return count


def standalone():
    sys.path.insert(0, str(ROOT/'tests'))
    from variants import cc, invoke, win
    from runtime_deps import imports

    require(cc.is_file() and cc.resolve() == cc, cc, 'missing or indirect host compiler')
    # variants.invoke supplies an empty PATH, empty stdin and a hard timeout.
    # Put only the compiler and an ordinary source in a fresh directory.
    with TemporaryDirectory(prefix='integrity-', dir=ROOT/'build') as folder:
        work = Path(folder)
        host = work/cc.name
        shutil.copy(cc, host)
        image_check(host.read_bytes(), 'compiler', win)
        src = work/'sum.gy'
        shutil.copyfile(ROOT/'examples/sum.gy', src)
        out = work/('sum.exe' if win else 'sum')
        for args in (('check', src, '--json'), ('build', src, '-o', out)):
            require(json.loads(invoke([host, 'dev', *args], work).stdout) == {'ok': True, 'certified': False, 'mode': 'development'}, src, args)
        image_check(out.read_bytes(), 'program', win)
        inputs = (0, 7, 100)
        for count in inputs:
            expected = str(sum(range(count+1))).encode('ascii')
            require(invoke([out, str(count)], work).stdout.splitlines() == [expected], out, 'wrong output')

        def imported(dep, target):
            image = work/('foreign.exe' if target == 'windows-x64' else 'foreign')
            reply = invoke([host, 'dev', 'build', dep, '-o', image, '--target', target], work)
            require(json.loads(reply.stdout) == {'ok': True, 'certified': False, 'mode': 'development'}, dep, 'control build failed')
            return [image.read_bytes()]

        negative = foreign_controls(work, imported)
        # An unchanged DLL list alone cannot detect a new OS operation.
        # Change an import to a real API used by a different host role.
        pe = out.read_bytes()
        if not win:
            other = work/'sum.exe'
            result = invoke([host, 'dev', 'build', src, '-o', other, '--target', 'windows-x64'], work)
            require(json.loads(result.stdout) == {'ok': True, 'certified': False, 'mode': 'development'}, src, 'cross PE control')
            pe = other.read_bytes()
            image_check(pe, 'program', True)
        changed = pe.replace(b'CloseHandle\0', b'DeleteFileW\0')
        table = imports(changed)
        require(set(table) == OS_DLLS | {'ntdll.dll'} and 'DeleteFileW' in table['kernel32.dll'],
                src, 'missing same-library control')
        refuse(changed, True)
        require(cc.read_bytes() == host.read_bytes(), host, 'compiler changed')
    return dict(emptyPath=True, host=sys.platform, executedInputs=inputs,
                importedImagesRejected=negative, changedSymbolRejected=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--standalone', action='store_true', help='also check the installed host compiler')
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError('verification requires assertions')
    result = dict(sources=audit(ROOT), rejected=controls(), brokerRejections=broker_controls(ROOT))
    result['workerRejections'] = worker_controls(result['sources'])
    if args.standalone:
        result['standalone'] = standalone()
    print(json.dumps(dict(ok=True, **result)))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError) as exc:
        raise SystemExit(json.dumps(dict(ok=False, error=str(exc)))) from exc
