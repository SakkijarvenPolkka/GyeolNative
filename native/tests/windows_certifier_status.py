"""Exercise the Windows policy CLI with a temporary, exit-only process.

The probe never certifies a source, emits a receipt or changes installed tools.
On Windows use --host PATH_TO_GYEOL.EXE. Cross testing requires an explicit
Windows runner. Supply --issuer with a standalone native compiler when the
host is a seed that cannot build applications outside its source tree.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory, TemporaryFile


PROBE = '''@extern("KERNEL32.dll","ExitProcess") fn finish_status(code:u32)->unit;
@unsafe fn main()->unit {
    assert(arg_count() >= 2);
    let input = read_bytes(arg_text(1));
    assert(array_len(input) > 0);
    let bytes = read_bytes("status.bin");
    assert(array_len(bytes) == 4);
    var status = 0;
    for i in 0..array_len(bytes) {
        status = status * 256 + bytes[i];
    }
    finish_status(status);
}
'''
U8_MAX = (1 << 8) - 1
U32_MAX = (1 << 32) - 1


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def request(work, argv):
    # A compatibility runner can keep a helper process alive past CLI exit.
    # Inspect completed output without waiting for inherited pipes to close.
    with TemporaryFile() as out, TemporaryFile() as err:
        p = subprocess.run(argv, cwd=work, stdin=subprocess.DEVNULL,
                           stdout=out, stderr=err, timeout=60)
        out.seek(0)
        err.seek(0)
        return subprocess.CompletedProcess(argv, p.returncode, out.read(), err.read())


def exact_json(raw, expected):
    # JSON booleans must not compare equal to numeric status fields.
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), 'duplicate JSON field')
        return obj
    actual = json.loads(raw, object_pairs_hook=unique)
    return json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True)


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def verify(work, host, issuer, runner, report):
    tools = work / 'tool folder'
    tools.mkdir()
    app = work / 'project'
    app.mkdir()
    cc = tools / 'gyeol.exe'
    shutil.copyfile(host, cc)
    src = app / 'sample.gy'
    src.write_bytes(b'fn main()->i64 { return 1; }\n')
    args = ([runner] if runner else []) + [cc]

    def check(value, command):
        if value is not None:
            (app / 'status.bin').write_bytes(value.to_bytes(4, 'big'))
        before = {p.name: sha(p) for p in app.iterdir()}
        flags = ['-o', 'result.exe'] if command == 'build' else ['--json']
        p = request(app, [*args, command, src.name, *flags])
        observed = dict(command=command, childExit=value, hostExit=p.returncode,
                        stdout=p.stdout.decode('utf8'), stderr=p.stderr.decode('utf8'))
        report['requests'].append(observed)
        require(not p.stderr and before == {q.name: sha(q) for q in app.iterdir()}, observed)
        if value is not None and value <= U8_MAX:
            require(p.returncode == value and not p.stdout, observed)
            return
        expected = dict(ok=False, certified=False, mode='policy', reason='certifier_unavailable')
        if value is not None:
            expected.update(reason='certifier_abnormal_exit', exitCode=value)
        require(p.returncode == 2 and exact_json(p.stdout, expected), observed)

    check(None, 'build')
    probe = work / 'exit_only.gy'
    probe.write_bytes(PROBE.encode('ascii'))
    child = tools / 'gyeol-cert.exe'
    builder = [issuer] if issuer else args
    exe = work / 'exit_only.exe'
    build = request(work, [*builder, 'dev', 'build', probe.name, '-o', exe.name,
                           '--target', 'windows-x64'])
    report['probeBuild'] = dict(sourceSHA256=sha(probe), exit=build.returncode,
                                stdout=build.stdout.decode('utf8'), stderr=build.stderr.decode('utf8'))
    require(build.returncode == 0 and not build.stderr and
            exact_json(build.stdout, dict(ok=True, certified=False, mode='development')), build)
    exe.rename(child)
    report['childSHA256'] = sha(child)
    # The top two DWORDs alias the internal negative results if sign-extended.
    # A process can explicitly return any of these values without a crash.
    for value in (0, 1, 2, U8_MAX, U8_MAX + 1, 259, 1 << 16, (1 << 31) - 1,
                  1 << 31, 0xC0000005, U32_MAX - 1, U32_MAX):
        check(value, 'check')
    check(0xC0000005, 'build')
    require(sha(cc) == report['hostSHA256'] and sha(child) == report['childSHA256'], 'tools changed')
    report['status'] = 'pass'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--host', type=Path, required=True, help='Windows x64 compiler under test')
    ap.add_argument('--issuer', type=Path, help='optional native compiler for the exit-only probe')
    ap.add_argument('--runner', type=Path, help='optional Windows compatibility launcher')
    ap.add_argument('--out', type=Path, required=True, help='new report path')
    args = ap.parse_args()
    if os.name != 'nt' and not args.runner:
        ap.error('native Windows or --runner is required')
    host = args.host.resolve(strict=True)
    issuer = args.issuer.resolve(strict=True) if args.issuer else None
    runner = args.runner.resolve(strict=True) if args.runner else None
    report = dict(status='fail', hostSHA256=sha(host), issuerSHA256=sha(issuer or host),
                  runtime='compatibility' if runner else 'Windows', requests=[])
    with args.out.open('x', encoding='utf8') as output:
        try:
            with TemporaryDirectory() as tmp:
                verify(Path(tmp), host, issuer, runner, report)
        finally:
            json.dump(report, output, indent=2)
            output.write('\n')
    print(json.dumps(dict(status=report['status'], requests=len(report['requests']))))


if __name__ == '__main__':
    main()
