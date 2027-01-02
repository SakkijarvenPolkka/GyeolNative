"""Exercise the normal certified CLI. Install for the supplied example first.

The host is the executing OS. A target flag cannot count as a Windows host.
No command is routed through a legacy test wrapper or a development fallback.
"""
import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile

WINDOWS = 'windows-x64'
LINUX = 'linux-x64'
HOST = WINDOWS if os.name == 'nt' else LINUX


@dataclass(frozen=True)
class Case:
    name: str
    command: str
    source: str
    output: str = ''
    cache: str = ''
    refusal: str = ''
    target: str = ''
    host: str = ''

    def argv(self):
        args = [self.command, self.source]
        if self.command == 'check':
            args += ['--json']
        if self.output:
            args += ['-o', self.output]
        if self.cache:
            args += ['--incremental', self.cache]
        if self.target:
            args += ['--target', self.target]
        return args


def cases(original):
    sub = 'src/Unit-v2.gy'
    space = 'bill total.gy'
    hangul = '요금.gy'
    nested = '내 작업/입력/A\u030a 계산😀.gy'
    result = '내 작업/출력/새 결과😀.exe'
    cache = '내 작업/출력/계산 기록.gic'
    other = LINUX if HOST == WINDOWS else WINDOWS

    def win(s):
        return '.\\' + s.replace('/', '\\')

    yield Case('control', 'check', original)
    yield Case('subdirectory', 'build', './' + sub, './out/run.exe', './out/run.gic')
    yield Case('replay', 'verify', sub, 'out/run.exe')
    yield Case('reuse', 'build', original, 'out/warm.exe', 'out/run.gic')
    yield Case('cross-build', 'build', original, 'out/cross.exe', target=other)
    yield Case('cross-verify', 'verify', sub, './out/cross.exe', target=other)
    yield Case('existing-image', 'build', original, 'out/run.exe', refusal='output_exists')
    yield Case('missing-parent', 'build', sub, 'absent/product', refusal='output_required')
    yield Case('parent', 'check', '../' + original, refusal='unsupported_argument')
    yield Case('empty-component', 'check', 'src//Unit-v2.gy', refusal='unsupported_argument')
    yield Case('wrong-cache-suffix', 'build', sub, 'out/new.exe', 'out/item.tmp', 'cache_path')
    yield Case('too-long', 'build', sub, 'out/' + 'a' * 177, refusal='output_required')
    for command, ext in (('object', 'obj'), ('header', 'h'), ('proof', 'json')):
        yield Case('export-' + command, command, sub, 'out/export.' + ext)
    for label, source in (('basename', hangul), ('spaces', space), ('nested', nested)):
        yield Case('linux-' + label, 'check', source, host=LINUX)
        yield Case('windows-' + label, 'check', source, host=WINDOWS)
    yield Case('linux-output', 'build', sub, result, host=LINUX)
    yield Case('linux-cache', 'build', sub, 'out/fresh', cache, host=LINUX)
    yield Case('linux-cross', 'check', nested, target=WINDOWS, host=LINUX)
    yield Case('linux-replay', 'verify', nested, result, host=LINUX)
    yield Case('linux-reuse', 'build', nested, 'out/차기', './' + cache, host=LINUX)
    yield Case('windows-ordinal-alias', 'build', original, 'out/Å.GIC', './out/å.gic', 'cache_path', host=WINDOWS)
    yield Case('linux-separator', 'check', win(sub), refusal='unsupported_argument', host=LINUX)
    yield Case('windows-cross', 'check', win(nested), target=LINUX, host=WINDOWS)
    yield Case('windows-build', 'build', win(nested), win(result), './' + cache, host=WINDOWS)
    yield Case('windows-replay', 'verify', './' + nested, result, host=WINDOWS)
    yield Case('windows-refuse-replace', 'build', original, result, refusal='output_exists', host=WINDOWS)
    yield Case('windows-reuse', 'build', nested, 'out/두 번째.exe', win(cache), host=WINDOWS)
    yield Case('windows-replay-reused', 'verify', win(nested), win('out/두 번째.exe'), host=WINDOWS)
    yield Case('windows-cache-alias', 'build', original, './out/동일.gic', win('out/동일.gic'),
               'cache_path', host=WINDOWS)
    yield Case('windows-mixed', 'check', '.\\내 작업/입력\\A\u030a 계산😀.gy', host=WINDOWS)
    for command, ext in (('object', 'obj'), ('header', 'h'), ('proof', 'json')):
        yield Case('windows-' + command, command, win(nested), win('내 작업/출력/결과.' + ext), host=WINDOWS)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def snapshot(root):
    return {p.relative_to(root).as_posix(): digest(p) if p.is_file() else None for p in root.rglob('*')}


def check(condition, why):
    if not condition:
        raise AssertionError(why)


def execute(root, compiler, source, install, row, reference, record):
    before = snapshot(root)
    p = subprocess.run([compiler, *row.argv()], cwd=root, capture_output=True, timeout=120)
    record['rc'] = p.returncode
    data = json.loads(p.stdout)
    record.update({k: data[k] for k in ('reason', 'diagnostic', 'imageSha256', 'artifactSha256',
                                        'cacheSnapshotPresent', 'certified', 'ok') if k in data})
    check(not p.stderr, p.stderr[:256])
    after = snapshot(root)
    if row.refusal:
        check(p.returncode == 2 and data['ok'] is False and data['certified'] is False
              and data['reason'] == row.refusal, 'incorrect refusal')
        check(before == after, 'refused command changed the project')
        return
    check(p.returncode == 0 and data['ok'] is True and data['certified'] is True
          and data['scope'] == 'closed-scalar-v1' and data['command'] == row.command, 'uncertified command')
    check(data['policySha256'] == install['policySha256'], 'policy mismatch')
    target = row.target or HOST
    key = (target, 'image')
    check(reference.setdefault(key, data['imageSha256']) == data['imageSha256'], 'changed image')
    if row.command == 'check':
        check(before == after, 'check wrote a file')
        return
    product = Path(row.output).as_posix()
    receipt = product + '.gyeol.json'
    check(after[product] == data['artifactSha256'], 'artifact digest')
    kind = 'image' if row.command in ('build', 'verify') else row.command
    key = (target, kind)
    check(reference.setdefault(key, after[product]) == after[product], 'artifact depends on filename')
    rec = json.loads((root / receipt).read_bytes())
    check(rec['schema'] == 'gyeol.project-receipt' and rec['version'] == 1
          and rec['sourceSha256'] == digest(source) and rec['policySha256'] == data['policySha256']
          and rec['target'] == target and rec['imageSha256'] == data['imageSha256']
          and rec['requiresTrustedReplay'] is True and rec['challenge'] == install['challenge']
          and rec['compilerSha256'] == install['sha256'][compiler.name], 'receipt binding')
    key = (target, 'receipt')
    check(reference.setdefault(key, after[receipt]) == after[receipt], 'receipt depends on filename')
    expected = before.copy()
    if row.command != 'verify':
        expected.update({product: after[product], receipt: after[receipt]})
    if row.cache:
        cache = Path(row.cache).as_posix()
        record['cache'] = data['developmentEngine']['incremental']['cache']
        check(record['cache'] == ('hit' if cache in before else 'written'), 'unexpected cache result')
        check(data['cacheSnapshotPresent'] is True and (root / cache).stat().st_size > 0, 'cache absent')
        expected.setdefault(cache, after[cache])
    check(expected == after, 'unrelated file changed')


def run(compiler, source, root):
    install = json.loads((compiler.parent / 'installation.json').read_bytes())
    policy = source.with_name('gyeol.policy.json')
    check(install['target'] == HOST and digest(policy) == install['policySha256'], 'wrong installation')
    for name, expected in install['sha256'].items():
        check(digest(compiler.parent / name) == expected, 'tool changed')
    (root / policy.name).write_bytes(policy.read_bytes())
    for name in ('out', 'src', '내 작업/입력', '내 작업/출력'):
        (root / name).mkdir(parents=True, exist_ok=True)
    for name in (source.name, 'src/Unit-v2.gy', '요금.gy', 'bill total.gy', '내 작업/입력/A\u030a 계산😀.gy'):
        (root / name).write_bytes(source.read_bytes())
    references, results, skipped = {}, [], []
    for row in cases(source.name):
        if row.host and row.host != HOST:
            skipped.append(row.name)
            continue
        entry = dict(case=row.name, argv=row.argv(), expected=row.refusal or 'certified')
        try:
            execute(root, compiler, source, install, row, references, entry)
            entry['status'] = 'pass'
        except (AssertionError, KeyError, ValueError, OSError, subprocess.SubprocessError) as exc:
            entry.update(status='fail', error=str(exc)[:400])
        results.append(entry)
    failures = sum(r['status'] == 'fail' for r in results)
    print(json.dumps(dict(host=HOST, sha256=install['sha256'], sourceSha256=digest(source),
                          policySha256=digest(policy), passed=len(results) - failures,
                          failed=failures, notRun=skipped, results=results), indent=2))
    return bool(failures)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', required=True, type=Path, help='Issued compiler, outside the project')
    parser.add_argument('--source', required=True, type=Path, help='Approved .gy fixture beside its policy')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='Gyeol 작업 ') as directory:
        raise SystemExit(run(args.compiler.resolve(strict=True), args.source.resolve(strict=True), Path(directory)))
