"""Add a reviewed broker role to the RC2 source auditor, in a new test directory.

The control tree retains 336 byte-identical public test files. The previous, pinned
auditor first checks the published RC2 host. The second profile is constructed
by insertions alone. No original check or negative control can be dropped.
"""
from pathlib import Path
import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from assemble import ARCHIVES, FULL, HOST, PREFIX, PY, RELEASE, WIN, digest, read, record, run, sha

AUDITOR = 'b6eabda84bbc881417f38a5182ec651ba5b20200724795c8f9cba4a0eca05f95'
from broker_role import LIN, WINHOST, PROLOGUES, need


def compose(original):
    need(sha(original.encode('utf-8')) == AUDITOR, 'tests/native_integrity.py')
    additions = [
        ('    message = name == \'host/program.gya\'\n',
         '    import sys\n'
         '    sys.path.insert(0, str(ROOT / "tests"))\n'
         '    from rc3_broker_role import broker_sites\n'
         '    approved = broker_sites(name, data)\n'),
        ('                elif number in WORKER:\n',
         '                elif name == "host/linux.gya" and (line, number) in approved:\n'
         '                    require(number in (89, 59) and label == ("cert:enter" if number == 89 else "cert:append"), where, "sibling syscall")\n'),
        ("            elif op == 'frame' and fields[1] == 'win:run':\n",
         '            elif fields == ["call", "win:run"] and (line, "sibling") in approved:\n'
         '                require(frame == "entry" and label == "cert:append", where, "sibling launcher")\n'),
        ("                require(frame in ('job-launch', 'ic:compiler'), name, 'unexpected module path query')\n",
         '                if frame == "entry" and label == "cert:enter":\n'
         '                    require(sum(r == "invoke iat:GetModuleFileNameW" and lab == "cert:enter" for _,lab,r in rows) == 1, name, "sibling identity")\n'
         '                    continue\n'),
        ("        if name.endswith('.gya'):\n",
         '        if name in ("host/linux.gya","host/windows.gya"):\n'
         '            sys.path.insert(0, str(ROOT / "tests"))\n'
         '            from rc3_broker_role import broker_sites\n'
         '            require(len(broker_sites(name, data)) == 2, name, "required sibling dispatch")\n'),
    ]
    # A Windows identity query must be the one reviewed instruction. Reject
    # duplicates and out-of-scope calls before collecting worker references.
    additions.append(("            windows.append((frame, label, ' '.join(fields)))\n",
                      '            if fields == ["invoke","iat:GetModuleFileNameW"] and label == "cert:enter":\n'
                      '                require((line,"module") in approved, where, "unreviewed identity query")\n'))
    out = original
    for anchor, inserted in additions:
        assert out.count(anchor) == 1 and inserted not in out
        out = out.replace(anchor, inserted+anchor)
    back = out
    for anchor, inserted in reversed(additions):
        back = back.replace(inserted+anchor, anchor)
    assert back == original
    return out


def controls(scanner, root):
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
            ('label options\n','label options\n  call win:run\n'),
            ('label options\n','label options\n  invoke iat:GetModuleFileNameW\n'),
            ('label options\n','label options\n  jmp cert:append\n'),
            ('mov rcx rbx\n  mov rdx r12\n  imm r8 0\n  imm r9 0\n  invoke iat:CreateProcessW',
             'imm rcx 0\n  mov rdx r12\n  imm r8 0\n  imm r9 0\n  invoke iat:CreateProcessW'),
        ],
    }
    refused = {}
    for name, cases in changes.items():
        data = scanner.text(root,name)
        scanner.assembly(name,data)
        for before, after in cases:
            assert before in data, before
            changed = data.replace(before,after,1)
            try:
                scanner.assembly(name,changed)
            except ValueError:
                continue
            raise ValueError('Accepted a broker mutation in '+name+': '+before)
        refused[name] = len(cases)
    return refused


def get_previous(work, archives):
    label = 'win64' if WIN else 'linux-x64'
    _, pin, compiler, _ = ARCHIVES[label]
    stem = 'Gyeol-'+RELEASE+'-'+label
    filename = stem+'.zip'
    path = (archives or work)/filename
    if archives is None:
        run(work, 'curl.exe' if WIN else 'curl', '--proto', '=https', '--proto-redir', '=https',
            '-fsSL', '--retry', '3', '-o', path, PREFIX + filename)
    assert digest(path) == pin
    old = work/'previous/native'
    with zipfile.ZipFile(path) as z:
        for item in z.namelist():
            name = item.removeprefix(stem+'/native/')
            if item == name or not (name.startswith(('src/', 'host/', 'seed/', 'platform/')) or
                                    name in ('build/'+FULL[HOST],'examples/sum.gy')):
                continue
            target = old/name
            assert target.resolve() == target and target.is_relative_to(old)
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('xb') as stream:
                stream.write(z.read(item))
    exe = old/'build'/FULL[HOST]
    assert digest(exe) == compiler
    exe.chmod(0o755)
    return old


def invoke(n, args):
    result = subprocess.run([*PY, *args], stdin=subprocess.DEVNULL, cwd=n, capture_output=True, timeout=600)
    if result.returncode or result.stderr:
        raise ValueError((result.returncode, result.stdout[-600:], result.stderr[-1350:]))
    data = json.loads(result.stdout)
    if 'tests/build_integrity.py' in args:
        assert data['profile'] == args[-1] and data['emptyPath'] is True
        assert data['controls'] == 8 and data['importedImagesRejected'] == 4
        assert data['compiler'] == digest(n/'build'/FULL[HOST])
        assert len(data['results']) == (18 if WIN else 12)
        assert data['observer'] == ('Job Object' if WIN else None)
    else:
        assert data['ok'] is True
    return data


def fixture(n, work, archives, with_build, candidate=False, expected_role=None):
    work.mkdir(parents=True)
    previous = get_previous(work, archives)
    current = work/'candidate/native'
    current.mkdir(parents=True)
    test = 'tests/native_integrity.py'
    pins = read(HERE/'baseline.json')['publicTests']
    assert len(pins)==336 and all(digest(n.parent/path)==pin for path,pin in pins.items())
    assert digest(n/test) == AUDITOR
    for path in ['host','src','seed','platform']:
        shutil.copytree(n/path,current/path)
    for path in ['examples/sum.gy','build/'+FULL[HOST]]:
        (current/path).parent.mkdir(parents=True,exist_ok=True)
        shutil.copy(n/path,current/path)
    for root in (current,previous):
        for path in ['bootstrap','tests']:
            (root/path).mkdir()
            for p in (n/path).glob('*.py'):
                target = root/path/p.name
                if root==current and target == current/test:
                    continue
                shutil.copyfile(p,target)
    # First run the unmodified source gate and compiler on RC2.
    historical = invoke(previous,[test,'--standalone'])
    print('RC2 original', historical, flush=True)
    # The original scanner must continue to refuse the new operations.
    spec = importlib.util.spec_from_file_location('original_integrity', previous/test)
    original = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(original)
    refusals = {}
    for name, reason in [(LIN,'unreviewed Linux syscall 89'), (WINHOST,'unexpected process reference')]:
        try:
            original.assembly(name,original.text(n,name))
        except ValueError as e:
            assert reason in str(e), str(e)
            refusals[name] = str(e)
        else:
            raise AssertionError('Missing historical refusal in '+name)
    # Install the additional reviewed role only in this separate fixture.
    overlay = compose(original.text(n,test))
    with (current/test).open('xb') as f:
        f.write(overlay.encode('utf-8'))
    role = n/'tests/cert_broker_role.py' if candidate else HERE/'broker_role.py'
    if candidate:
        # The compatibility tree carries the exact extra role shipped in this release.
        if expected_role is None:
            expected_role = read(HERE/'inputs.json')['native/tests/cert_broker_role.py']
        assert digest(role) == expected_role
    shutil.copyfile(role, current/'tests/rc3_broker_role.py')
    spec = importlib.util.spec_from_file_location('candidate_integrity',current/test)
    scanner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scanner)
    mutations = controls(scanner,current)
    legacy = HERE/'legacy.py'
    latest = invoke(current,[legacy,test,'--standalone'])
    print('Candidate role' if candidate else 'RC3 additional role',latest,mutations,flush=True)
    assert historical['rejected']==latest['rejected']==13
    assert historical['workerRejections']==latest['workerRejections']>0
    assert historical['standalone']==latest['standalone']
    assert historical['sources']['workerFork'] and historical['sources']['workerImage']
    assert latest['sources']['workerFork'] and latest['sources']['workerImage']
    for name in PROLOGUES:
        assert digest(n/name) == digest(current/name)
    result = dict(host=HOST,originalGate=AUDITOR,extension=digest(current/test),role=digest(role),
                  originalHost=digest(previous/'build'/FULL[HOST]),candidateHost=digest(current/'build'/FULL[HOST]),
                  original=historical,actual=latest,originalRefusals=refusals,mutations=mutations)
    if with_build:
        profile = 'combined' if WIN else 'cache'
        result['build'] = invoke(current,[legacy,'tests/build_integrity.py','--profile',profile])
        print('Build profile',profile,result['build']['controls'],len(result['build']['results']),flush=True)
    assert all(digest(n.parent/path)==pin for path,pin in pins.items())
    record(work/'report.json',dict(result,ok=True))


def checkout(n, work, archives, with_build):
    """Compare the original test files against the current, pinned broker role."""
    from assemble import ROOT
    from retention import inventory, bytes_at, ORIGIN
    from compat import write, install
    assert n == ROOT/'native'
    revision = subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT).decode().strip()
    pins = inventory(revision)
    tests = bytes_at(ORIGIN,'native/tests','.github/scripts/rc2_cli.py')
    current = bytes_at(revision,'native/host','native/src','native/seed','native/platform',
                       'native/bootstrap','native/examples/sum.gy','native/tests/cert_broker_role.py')
    work.mkdir(parents=True)
    scratch = work/'inputs'
    for file,data in tests.items():
        write(scratch,file,data)
    for file,data in current.items():
        assert digest(ROOT/file)==sha(data), file
        write(scratch,file,data)
    cc = n/'build'/FULL[HOST]
    install(cc, scratch/'native/build'/cc.name)
    approved = pins['current']['native/tests/cert_broker_role.py']
    fixture(scratch/'native',work/'composed',archives,with_build,True,approved)
    assert all(digest(ROOT/file)==value for file,value in pins['current'].items())
    direct = invoke(n,['tests/native_integrity.py','--standalone'])
    assert direct['brokerRejections']=={LIN:11,WINHOST:15}
    composed = read(work/'composed/report.json')['actual']
    for name in ('workerRejections','rejected','standalone'):
        assert composed[name]==direct[name], name
    record(work/'report.json', direct)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('native',type=Path)
    parser.add_argument('out',type=Path)
    parser.add_argument('--archives',type=Path)
    parser.add_argument('--build',action='store_true')
    parser.add_argument('--candidate',action='store_true')
    parser.add_argument('--checkout',action='store_true')
    args = parser.parse_args()
    paths = (args.native.resolve(strict=True),args.out.resolve(),args.archives.resolve(strict=True) if args.archives else None)
    if args.checkout:
        assert not args.candidate
        checkout(*paths,args.build)
    else:
        fixture(*paths,args.build,args.candidate)
