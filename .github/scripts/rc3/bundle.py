"""Combine independently qualified runner packets. This script does not publish."""
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import argparse
import json
import os
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from assemble import PY, ROOT, read, record, digest
from evidence import qualify
from check_packages import LABEL, manifest, validate, contents

GUIDE = """# Gyeol 0.2.0 검증 기록

공식 릴리스의 SHA256SUMS와 ZIP을 먼저 대조한다. 내부 SHA256SUMS는 각 파일의 무결성 확인용이다.
발행자 신원을 증명하지 않는다. 독립적으로 확인한 소스 커밋과 아래 명령을 함께 사용한다.

이 디렉터리에서 COMMIT을 확인한 40자리 해시로 바꾸어 실행한다.

    python -IBS scripts/evidence.py records/windows-x64 records/linux-x64 --require-all --summary verification.json --commit COMMIT

모든 배포 파일 12개만 들어 있는 디렉터리를 검사한다.

    python -IBS scripts/check_packages.py PATH_TO_DOWNLOADS

전체 Git 이력이 있는 원본 저장소에서 호스트마다 새 경로 OUT을 정한다. Python 3.11 이상과 curl이
필요하다. Linux에는 strace가 있어야 한다. Windows에서는 원본 심볼릭 링크 시험이
동작하는 환경이어야 한다. 보안 설정은 변경하지 않는다. 대규모 시험은 충분한 RAM과
실제 병렬 작업자가 있는 머신에서 실행한다.

    python -IBS .github/scripts/rc3/assemble.py OUT
    python -IBS .github/scripts/rc3/stages.py OUT cert integrity applications additional diagnostics suite workers delivery direct
    python -IBS .github/scripts/rc3/export.py OUT NEW_PACKET

개별 기록을 재생하면 실제 실행 시간, 임의 선택, PID와 임시 경로는 달라질 수 있다.
보고서는 현재 시점의 인증 권한이 아니다. 저장된 프로젝트와 승인 정책은 공개 예제 전용이다.
새 프로젝트에는 구현과 독립적으로 검토한 의도와 예산, 신뢰할 수 있는 새 도구 발급이 필요하다.

Each platform executes the preserved tests and the installed CLI independently.
Both include the old suite totals plus two checks for each added diagnostic.
The two record sets contain the original suite counts and paired development responses,
separate default certification checks, post-freeze exercises, worker schedules,
package digests and installation tests. Compiler and checker execution are separate.
The closed-scalar-v1 profile covers bounded pure i64 projects. It excludes general
loops, recursion, indirect calls, dynamic table selection, FFI and floating point.
Existing development workloads use explicit dev. A passing regression suite
does not certify those applications. Read native/docs/closed-project.md in the
source distribution for the trust boundary, recovery rules and proof limits.
"""


def bundle(windows, linux, root, commit):
    assert os.environ.get('GITHUB_SHA',commit) == commit
    assert subprocess.check_output(['git','rev-parse','HEAD'], cwd=ROOT).decode().strip() == commit
    folders = [windows/'records', linux/'records']
    summary = qualify(*folders, commit)
    assert summary['tree'] == subprocess.check_output(['git', 'rev-parse','HEAD^{tree}'], cwd=ROOT).decode().strip()
    assert summary['run'] == os.environ.get('GITHUB_RUN_ID',summary['run'])
    for name, pin in read(folders[0]/'test/inputs.json').items():
        source = ROOT/name
        assert source.resolve() == source and source.is_relative_to(ROOT) and digest(source) == pin
    built = validate(linux/'assets',summary['products'],source_pins=read(folders[0]/'test/inputs.json'))
    assert built['packages']==summary['packages'] and built['sourceManifestSHA256']==summary['sourceManifestSHA256']
    root.mkdir(parents=True, exist_ok=False)
    for name in summary['packages']:
        shutil.copyfile(linux/'assets'/name, root/name)
    record(root/'verification.json', summary)
    files = {'verification.json':(root/'verification.json').read_bytes(), 'README.md':GUIDE.encode()}
    for p in HERE.iterdir():
        if p.is_file() and p.suffix in ('.py','.json'):
            assert p.resolve() == p and re.fullmatch(r'[a-z0-9_]+[.](py|json)', p.name)
            files['scripts/'+p.name] = p.read_bytes()
    for host, folder in zip(('windows-x64','linux-x64'), folders):
        for file in folder.rglob('*'):
            if file.is_file():
                assert file.resolve() == file and file.is_relative_to(folder)
                raw = file.read_bytes()
                assert b'-----BEGIN PRIVATE KEY-----' not in raw and not re.search(rb'gh[pousr]_[A-Za-z0-9]{36,}', raw)
                files['records/'+host+'/'+file.relative_to(folder).as_posix()] = raw
    files['SHA256SUMS'] = manifest(files)
    pack = root/(LABEL+'verification.zip')
    with ZipFile(pack, 'x') as z:
        for name,data in sorted(files.items()):
            item = ZipInfo(pack.stem+'/'+name, (2026,1,1,0,0,0))
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            z.writestr(item,data,compress_type=ZIP_DEFLATED,compresslevel=9)
    (root/'SHA256SUMS').write_bytes(manifest({f.name:f.read_bytes() for f in root.iterdir()}))
    validate(root, summary['products'], True)
    subprocess.run([*PY, ROOT/'.github/scripts/stable/website.py', '--root', ROOT,
                    '--assets', root], cwd=ROOT, check=True)
    # Test the same offline entry point as the release reader. Only the audited
    # checkout supplies executable scripts. The exported records remain data.
    with TemporaryDirectory() as temp:
        directory = Path(temp).resolve()
        for path, data in contents(pack).items():
            file = directory/path
            file.parent.mkdir(parents=True,exist_ok=True)
            if path.startswith('scripts/'):
                assert data == (HERE/file.name).read_bytes()
            file.write_bytes(data)
        subprocess.run([*PY, 'scripts/evidence.py', 'records/windows-x64', 'records/linux-x64',
                        '--commit',commit,'--require-all','--summary','verification.json'],
                       cwd=directory, check=True, stdout=subprocess.DEVNULL)
    print('Validated candidate', commit, summary['tree'])
    for host, row in summary['hosts'].items():
        print(host, row['regression']['checks'], row['workers']['schedules'], row['applications'])
    print((root/'SHA256SUMS').read_text('ascii'), 'SHA256SUMS digest', digest(root/'SHA256SUMS'))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    for name in ['windows','linux','dest']:
        p.add_argument(name, type=Path)
    p.add_argument('--commit',required=True)
    p.add_argument('--require-all',action='store_true',required=True)
    args = p.parse_args()
    bundle(args.windows.resolve(strict=True),args.linux.resolve(strict=True),args.dest.resolve(),args.commit)
