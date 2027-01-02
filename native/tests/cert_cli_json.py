"""Exercise installed project commands with a reviewer-approved source and a wrong implementation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


COMMANDS = ('check', 'build', 'object', 'header', 'proof', 'verify')
HOST = 'windows-x64' if os.name == 'nt' else 'linux-x64'


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), pairs)
    return obj


def exercise(cc, policy, source, wrong, cwd):
    rows = []

    def invoke(*args, status=0, text=False):
        p = subprocess.run([cc, *args], cwd=cwd, input=b'', capture_output=True, timeout=60)
        detail = (args, p.returncode, p.stdout[:480], p.stderr[:120])
        require(p.returncode == status and not p.stderr, detail)
        raw = p.stdout
        if '--json' in args:
            # Allow either platform's final terminator. Embedded CR or LF is a second record.
            require(raw.endswith(b'\n'), detail)
            record = raw.removesuffix(b'\n').removesuffix(b'\r')
            require(b'\n' not in record and b'\r' not in record, detail)
        row = dict(args=args, exit=p.returncode, lines=raw.count(b'\n'), sha256=digest(raw))
        rows.append(row)
        if text:
            return raw.decode('utf-8').splitlines()
        data = json.loads(raw.decode('utf-8'), object_pairs_hook=unique)
        require(isinstance(data, dict), detail)
        if status:
            require(data['ok'] is False and data['certified'] is False, detail)
        for key in ('certified', 'mode', 'reason', 'command', 'cause', 'usage', 'developmentEngine'):
            if key in data:
                row[key] = data[key]
        return data

    catalog = invoke('spec', '--json')['cli']
    require(invoke('capabilities', '--json')['cli'] == catalog, 'catalog mismatch')
    menu = invoke('--help', text=True)
    command_forms = set()
    for line in catalog['both']:
        names, _, tail = line.partition(' ')
        if set(names.split('|')) & set(COMMANDS):
            require(menu.count('  ' + line) == 1, ('missing or repeated usage', line))
            command_forms.update(name + ' ' + tail for name in names.split('|'))

    # No project is present. Only a standalone help request can succeed.
    for cmd in COMMANDS:
        plain = invoke(cmd, '--help', text=True)
        info = invoke(cmd, '--help', '--json')
        require(info == invoke(cmd, '--json', '--help'), cmd)
        require(info['ok'] is True and info['certified'] is False and info['mode'] == 'help', info)
        require(info['command'] == cmd and not {'scope', 'artifactSha256', 'imageSha256'} & info.keys(), info)
        require(plain == [info['usage'], info['description']], info)
        usage = info['usage'].removeprefix('gyeol ')
        require(usage.startswith(cmd + ' FILE ') and '[--json]' in usage, info)
        require(usage in command_forms and cmd + ' --help [--json]' in command_forms, info)
        require(('-o IMAGE' in usage) == (cmd == 'verify'), info)
        require(('-o NEW' in usage) == (cmd in ('build', 'object', 'header', 'proof')), info)
        require(('--incremental' in usage) == (cmd == 'build'), info)
        for rest in [('--json', '--json'), ('--help', '--help'), ('input.gy', '--help', '--json'),
                     ('--help', '--target', HOST), ('--help', '-o', 'unexpected')]:
            failure = invoke(cmd, *rest, status=2)
            require(failure['reason'] == 'unsupported_argument', failure)
    require(not list(cwd.iterdir()), 'help or bad options wrote files')

    # Keep the names independent of the upstream examples.
    (cwd / 'input.gy').write_bytes(source)
    (cwd / 'different.gy').write_bytes(wrong)
    require(source != wrong, 'supply an actual arithmetic error against the same policy')
    missing = invoke('check', 'input.gy', '--json', status=2)
    require(missing['reason'] == 'policy_missing', missing)
    (cwd / 'gyeol.policy.json').write_bytes(policy)

    def snapshot():
        return {p.name: digest(p.read_bytes()) for p in cwd.iterdir()}

    before = snapshot()
    bad = invoke('build', 'different.gy', '-o', 'refused', status=1)
    flagged = invoke('build', '--json', 'different.gy', '-o', 'refused', status=1)
    require(bad == flagged and bad['reason'] == 'policy_rejected', bad)
    cause = flagged['cause']
    require(cause['reason'] == 'spec_mismatch' and cause['inputs'] and
            cause['actual'] != cause['expected'], cause)
    require(invoke('check', 'input.gy', '--target', 'unknown', '--json',
                   status=2)['reason'] == 'unsupported_target', 'target')
    require(invoke('check', '--json', 'input.gy', '--incremental', 'temp.gic',
                   status=2)['reason'] == 'unsupported_argument', 'check cache')
    require(before == snapshot(), 'a refusal left an artifact or changed an input')

    def accepted(cmd, *args):
        reply = invoke(cmd, *args)
        require(reply['ok'] is True and reply['certified'] is True, reply)
        require(reply['command'] == cmd and reply['scope'] == 'closed-scalar-v1', reply)
        require(reply['policySha256'] == digest(policy), reply)
        if '-o' in args:
            name = args[args.index('-o') + 1]
            require(reply['artifactSha256'] == digest((cwd / name).read_bytes()), name)
            receipt = (cwd / (name + '.gyeol.json')).read_bytes()
            parsed = json.loads(receipt, object_pairs_hook=unique)
            require(parsed['imageSha256'] == reply['imageSha256'], name)
            require(parsed['sourceSha256'] == digest(source), name)
            require(parsed['policySha256'] == digest(policy), name)
            require(parsed['compilerSha256'] == digest(cc.read_bytes()), name)
        return reply

    check = accepted('check', '--target', HOST, '--json', 'input.gy')
    require(before == snapshot(), 'check published an artifact')
    cold = accepted('build', 'input.gy', '-o', 'first.exe', '--incremental', 'one.gic')
    explicit = accepted('build', 'input.gy', '-o', 'next.exe', '--incremental', 'two.gic', '--json')
    require(cold == explicit and cold['cacheSnapshotPresent'] is True, (cold, explicit))
    require(cold['developmentEngine']['incremental']['cache'] == 'written', cold)
    warm = accepted('build', '--json', '--incremental', 'two.gic', 'input.gy', '-o', 'warm.exe')
    require(warm['developmentEngine']['incremental']['cache'] == 'hit', warm)
    require(check['imageSha256'] == warm['imageSha256'] == explicit['imageSha256'], warm)
    for cmd, path in [('object', 'code.obj'), ('header', 'code.h'), ('proof', 'claims.json')]:
        export = accepted(cmd, 'input.gy', '--json', '-o', path)
        require(export['imageSha256'] == check['imageSha256'], export)
    before = snapshot()
    verified = accepted('verify', 'input.gy', '-o', 'next.exe', '--json')
    require(verified['imageSha256'] == check['imageSha256'], verified)
    require(snapshot() == before and not list(cwd.glob('gyeol-stage-*')), 'verify wrote files')
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('compiler', type=Path, help='policy-specific installed compiler')
    parser.add_argument('source', type=Path, help='approved source beside gyeol.policy.json')
    parser.add_argument('wrong', type=Path, help='same declarations, wrong arithmetic in the implementation')
    parser.add_argument('--report', type=Path, help='fresh output path')
    args = parser.parse_args()
    policy = args.source.with_name('gyeol.policy.json').read_bytes()
    with TemporaryDirectory(prefix='gyeol-cli-') as folder:
        rows = exercise(args.compiler.resolve(), policy, args.source.read_bytes(),
                        args.wrong.read_bytes(), Path(folder))
    result = dict(host=HOST, passed=len(rows), explicitJson=sum('--json' in r['args'] for r in rows),
                  policySha256=digest(policy))
    if args.report:
        with args.report.open('x', encoding='utf-8') as out:
            json.dump(dict(result, commands=rows), out, indent=2)
            out.write('\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
