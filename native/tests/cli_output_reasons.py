"""S503 carries the native refusal. No test opens a user's output for writing."""
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import copyfile
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root

checks = 0
windows = host == 'windows-x64'
native_key = 'win32' if windows else 'errno'


def snapshot(folder):
    result = {}
    for p in folder.iterdir():
        st = p.lstat()
        if p.is_symlink():
            value = os.readlink(p)
        elif p.is_file():
            value = sha256(p.read_bytes()).digest()
        else:
            value = None
        result[p.name] = st.st_ino, st.st_mtime_ns, st.st_mode, value
    return result


def refused(output, reason, *flags, verb='build', inputs=('main.gy',), native=None, expected_stage=None):
    global checks
    before = snapshot(work)
    args = [compiler, 'dev', verb, *inputs, '-o', output, '--target', host, *flags]
    p = invoke(args, work, 1)
    info = json.loads(p.stdout)
    assert not p.stderr and info['ok'] is False and info['code'] == 'S503', (args, p)
    reasons = (reason,) if isinstance(reason, str) else reason
    assert info['outputReason'] in reasons and info['message'].endswith('.'), (args, info)
    assert ('errno' if windows else 'win32') not in info, info
    if native is not None:
        assert info[native_key] in native, info
    if native_key in info:
        assert type(info[native_key]) is int and info[native_key] > 0, info
        stage = info['outputStage']
        assert stage in ('inspect_file', 'resolve_path', 'open_parent', 'create_temporary',
                         'recheck_identity', 'commit_output'), info
        if expected_stage is not None:
            assert stage == expected_stage, info
    else:
        assert 'outputStage' not in info, info
    assert before == snapshot(work), args
    checks += 1


with TemporaryDirectory(prefix='refuse-', dir=root/'build') as tmp:
    work = Path(tmp)
    # The compiler-alias case uses only an expendable private copy.
    compiler = work/'tool.exe'
    copyfile(cc, compiler)
    if not windows:
        compiler.chmod(0o700)
    (work/'main.gy').write_bytes(b'fn main()->i64{return 42;}\n')
    (work/'next.gy').write_bytes(b'fn f(x:i64)->i64{return x;}\n')
    (work/'folder.exe').mkdir()
    old = work/'old.exe'
    old.write_bytes(b'preserve until a successful replacement')
    ro = work/'readonly.exe'
    ro.write_bytes(b'read-only')
    os.link(work/'main.gy', work/'same.exe')
    invoke([compiler, 'dev', 'build', 'main.gy', '-o', 'first.exe', '--target', host,
            '--incremental', 'build.gic'], work)
    os.link(work/'build.gic', work/'cache-alias.exe')
    # The default occupied-name response is a stable CLI protocol.
    before = snapshot(work)
    occupied = invoke([compiler, 'dev', 'build', 'main.gy', '-o', old.name, '--target', host], work, 1)
    newline = b'\r\n' if windows else b'\n'
    assert not occupied.stderr and occupied.stdout == b'{"ok":false,"code":"S503"}' + newline
    assert before == snapshot(work)
    checks += 1
    # Other OS failures still carry the stage and native code without a flag.
    refused('missing/app.exe', 'parent_not_found', native=(3,) if windows else (2,))
    try:
        ro.chmod(0o444)
        for switch in ('--force', '--overwrite'):
            refused('./main.gy', 'input_alias', switch)
            refused('same.exe', 'input_alias', switch)
            refused('next.gy', 'input_alias', switch, '--jobs', '2',
                    verb='build-many', inputs=('main.gy', 'next.gy'))
            refused(compiler.name, 'compiler_alias', switch)
            refused('cache-alias.exe', 'cache_alias', switch, '--incremental', 'build.gic')
            refused('folder.exe', 'directory', switch, '--incremental', 'build.gic')
            refused('readonly.exe', 'read_only', switch)
            refused('missing/app.exe', 'parent_not_found', switch, native=(3,) if windows else (2,))
            refused('main.gy/app.exe', 'parent_not_directory', switch,
                    native=(3, 267) if windows else (20,))
            refused('main.gy/a/b/c/app.exe', 'parent_not_directory', switch,
                    native=(3, 267) if windows else (20,))
            refused('missing/a/b/c/app.exe', 'parent_not_found', switch,
                    native=(3,) if windows else (2,))
            invoke([compiler, 'dev', 'build', 'main.gy', '-o', old.name, switch, '--target', host,
                    '--incremental', 'build.gic'], work)
            assert old.read_bytes() == (work/'first.exe').read_bytes()
            assert invoke([old], work).stdout.strip() == b'42'
            checks += 1
    finally:
        ro.chmod(0o644)
    if windows:
        # An open reader may prevent the final rename even after a
        # successful metadata check. Preserve the actual OS error.
        with old.open('rb'):
            refused(old.name, ('access_denied', 'file_in_use'), '--force', native=(5, 32, 33),
                    expected_stage='commit_output')
    if not windows:
        (work/'link.exe').symlink_to('main.gy')
        refused('link.exe', 'link', '--force')
        os.mkfifo(work/'pipe.exe')
        refused('pipe.exe', 'not_regular', '--force')
print(json.dumps(dict(passed=checks, host=host)))
