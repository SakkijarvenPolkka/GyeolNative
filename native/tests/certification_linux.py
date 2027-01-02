"""Linux broker regression through an installed compiler, using the reviewed bill fixture."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from certification import BILL, BROKER, COMPILER, EXPECTED_POLICY, FAMILIES, VERIFIER, digest, total


def child_environment():
    # A launcher may ignore child exits and start with no standard error.
    signal.signal(signal.SIGCHLD, signal.SIG_IGN)
    os.close(2)


def snapshot(root):
    return {p.relative_to(root): os.readlink(p) if p.is_symlink() else
            digest(p) if p.is_file() else None for p in root.rglob('*')}


def run(tools, out):
    out.mkdir(parents=True, mode=0o700)
    info = json.loads((tools / 'installation.json').read_bytes())
    assert info['target'] == 'linux-x64'
    assert info['policySha256'] == digest(BILL / 'gyeol.policy.json') == EXPECTED_POLICY
    # Exercise sibling lookup independently of the project and PATH.
    box = out / '검토 도구 📦'
    box.mkdir()
    for tool in (COMPILER, BROKER, VERIFIER):
        shutil.copy2(tools / tool, box / tool)
        assert digest(box / tool) == info['sha256'][tool]
    work = out / '프로젝트 é'
    work.mkdir()
    shutil.copyfile(BILL / 'gyeol.policy.json', work / 'gyeol.policy.json')
    folder = '자료 é 📂'
    (work / folder).mkdir()
    source = f'{folder}/표 --target e\u0301.gy'
    shutil.copyfile(BILL / 'bill.gy', work / source)
    events = []

    def call(*args, refuse=None, inherited=False):
        before = snapshot(work)
        result = subprocess.run(
            [box / COMPILER, *args], cwd=work, env={'PATH': ''},
            stdin=subprocess.DEVNULL, capture_output=True, timeout=120,
            preexec_fn=child_environment if inherited else None)
        detail = (args, result.returncode, result.stdout[:512], result.stderr[:256])
        assert not result.stderr, detail
        row = json.loads(result.stdout)
        reason = row.get('cause', row).get('reason')
        if refuse:
            assert result.returncode in (1, 2) and reason == refuse, detail
            assert row['ok'] is False and row['certified'] is False, detail
            assert snapshot(work) == before, detail
        else:
            assert result.returncode == 0 and row['ok'] is True and row['certified'] is True, detail
            assert row['policySha256'] == EXPECTED_POLICY and row['command'] == args[0], detail
            if args[0] in ('check', 'verify'):
                assert snapshot(work) == before, detail
        assert not list(work.glob('gyeol-stage-*')), detail
        events.append(dict(argv=args, exit=result.returncode, reason=reason, inherited=inherited))
        return row

    image, cache = f'{folder}/최종 결과', f'{folder}/증분 💾.gic'
    check = call('check', './' + source, '--json', inherited=True)
    cold = call('build', source, '-o', image, '--incremental', './' + cache)
    # The same basename in a different directory is a distinct destination.
    alternate = Path(cache).name
    hot = call('build', source, '-o', alternate, '--incremental', cache)
    verify = call('verify', source, '-o', './' + image)
    assert cold['developmentEngine']['incremental']['cache'] == 'written'
    assert hot['developmentEngine']['incremental']['cache'] == 'hit'
    assert cold['cacheSnapshotPresent'] is True and hot['cacheSnapshotPresent'] is True
    binary = work / image
    assert all(r['imageSha256'] == digest(binary) for r in (check, cold, hot, verify))
    assert binary.read_bytes() == (work / alternate).read_bytes()
    receipt = (work / (image + '.gyeol.json')).read_bytes()
    proof = json.loads(receipt)
    assert proof['sourceSha256'] == digest(work / source)
    assert [c['family'] for c in proof['cases']] == FAMILIES
    for verb, leaf in [('proof', '증명 내역.json'), ('object', '객체 파일.o'), ('header', '공개 함수.h')]:
        dest = f'{folder}/{leaf}'
        value = call(verb, source, '-o', dest)
        assert value['artifactSha256'] == digest(work / dest)
        assert (work / (dest + '.gyeol.json')).read_bytes() == receipt
    for a, b in [(0, 7), (27, 4), (50, 0)]:
        assert int(subprocess.check_output([binary, str(a), str(b)], cwd=work, timeout=10)) == total(a, b)

    # Byte limit and scalar indexing differ on non-ASCII input.
    edge = '한' * 59 + '.gy'
    assert len(edge.encode()) == 180
    shutil.copyfile(work / source, work / edge)
    call('check', edge)
    call('check', 'a' + edge, refuse='unsupported_argument')
    for path in ['nul .gy', 'Com¹.gy', 'LPT² .gy', 'lPt³.gy', 'CON.gy', 'a\tb.gy', 'a\x85b.gy',
                 ' 앞.gy', '.앞.gy', '-앞.gy', '../다른.gy', str(work / source), 'a\\b.gy',
                 f'{folder}//x.gy', f'{folder}/../x.gy', f'{folder}/./x.gy', '././x.gy']:
        call('check', path, refuse='unsupported_argument')
    for path in ['결과 ', '결과.', ' 자료', 'a:b', '이름/없음', '../결과']:
        call('build', source, '-o', path, refuse='output_required')
    for path in ['same.gic', f'{folder}/같은 자리.gic']:
        for dest, other in [(path, path), (path, './' + path), ('./' + path, path)]:
            call('build', source, '-o', dest, '--incremental', other, refuse='cache_path')
    (work / '별칭').symlink_to(folder, target_is_directory=True)
    (work / '원본.gy').symlink_to(source)
    (work / '별칭.gic').symlink_to(cache)
    call('check', '원본.gy', refuse='missing_source')
    call('check', '별칭/입력.gy', refuse='unsupported_argument')
    call('build', source, '-o', '별칭/결과', refuse='output_required')
    call('build', source, '-o', '새 결과', '--incremental', '별칭.gic', refuse='cache_path')
    call('build', source, '-o', './' + image, refuse='output_exists')
    bad = (work / source).read_bytes().replace(b'UNIT_PRICES[1]', b'UNIT_PRICES[0]')
    assert bad != (work / source).read_bytes()
    (work / '다른 계산.gy').write_bytes(bad)
    call('build', '다른 계산.gy', '-o', '거부', '--incremental', cache, refuse='spec_mismatch')
    # Keep the reviewed bytes intact while making execv fail on our private copy.
    verifier = box / VERIFIER
    mode = verifier.stat().st_mode
    try:
        verifier.chmod(0o600)
        assert digest(verifier) == info['sha256'][VERIFIER]
        call('build', source, '-o', '실행 불가', refuse='tool_start_failed')
    finally:
        verifier.chmod(mode)
    report = dict(ok=True, image=digest(binary), events=events, executions=3)
    (out / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', 'utf8')
    print(json.dumps(dict(ok=True, calls=len(events), refused=sum(e['exit'] != 0 for e in events))))


if __name__ == '__main__':
    if not __debug__ or sys.platform != 'linux':
        raise RuntimeError('Run on Linux with assertions enabled.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tools', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    options = parser.parse_args()
    run(options.tools.resolve(strict=True), options.out.resolve())
