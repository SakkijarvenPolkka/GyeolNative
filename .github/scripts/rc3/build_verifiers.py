"""Build both standalone checkers and exercise the exact files from the archive."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo, ZIP_STORED
import argparse
import json
import os
import stat
import subprocess
import sys

HOST = 'win64' if sys.platform == 'win32' else 'linux-x64'
EXT = '.exe' if HOST == 'win64' else ''
SCORE = b"""@spec { range0:0 63 result:add(x0,1) }
@machine_contract { target:x86_64 max_bytes:256 max_literals:8 }
fn score(x:i64)->i64 { return x+1; }
fn main()->i64 { return score(6); }
"""
GUIDE = """# Gyeol @VERSION@ verification tools

Unpack the archive and run these commands from its top directory. On
Windows use .\\win64\\gyeol-verify.exe or .\\win64\\gyeol-recheck.exe in
place of the corresponding Linux command and select score-win64.json
and score-win64.obj. No compiler or network access is needed for replay.

~~~sh
./linux-x64/gyeol-verify samples/score-linux-x64.json --object samples/score-linux-x64.o
./linux-x64/gyeol-recheck samples/gap.json samples/gap.jsonl
~~~

The first command checks the proof against a specific exported object.
The second checks 165 ordered rows against a trusted independent integer
formula. It makes no claim about the binary that produced those rows.
Use trusted source, rebuilt images and the image replay procedure for
executable binding. Keep the proof, object and target together. An
unsupported profile or an incomplete proof must be treated as unverified.

To reproduce the tools from the source and platform packages, run
the compiler in native/ with dev build verify_scalar.gy and dev build
recheck_scalar.gy. Supply -o and the desired --target for each output.
See native/docs/scalar-proof-targets.md, native/docs/leaf-resources.md
and native/docs/scalar-io.md in the source distribution.
"""
KO = """# 결 @VERSION@ 독립 검증기

압축을 풀고 최상위 폴더에서 다음 명령을 실행하세요. Windows PowerShell에서는
아래 두 명령으로 각각 기계어 증명과 정수 입력·출력 표를 검사할 수 있습니다.

~~~powershell
.\\win64\\gyeol-verify.exe samples\\score-win64.json --object samples\\score-win64.obj
.\\win64\\gyeol-recheck.exe samples\\gap.json samples\\gap.jsonl
~~~

Linux에서는 아래 명령을 사용하세요.

~~~sh
./linux-x64/gyeol-verify samples/score-linux-x64.json --object samples/score-linux-x64.o
./linux-x64/gyeol-recheck samples/gap.json samples/gap.jsonl
~~~

첫 명령은 증명과 같은 대상으로 만든 오브젝트를 비교합니다. 두 번째 명령은 독립적으로
계산한 165개 행을 신뢰한 기준식과 비교합니다. 표의 일치만으로 프로그램의 출처를
확인할 수는 없습니다. 실행 파일의 출처와 바이트 일치를 확인할 때는 신뢰할 수 있는
환경에서 재빌드하고 실행 이미지 검사를 별도로 수행하세요.

독립 검증기는 지원하는 스칼라 산술과 특정 자원 선언만 검사합니다. 일반적인 메모리
조회, 임의 재귀나 전체 프로그램의 동작까지 보증하지 않습니다. 지원하지 않는 형식,
예산 초과, 증명 실패는 모두 미검증으로 취급하세요. 프로젝트를 인증하려면 호스트용 오프라인 ZIP과
검토자가 별도로 승인한 정책이 필요합니다. native/docs/closed-project.md를 참조하세요.
"""


def sha(raw):
    return sha256(raw).hexdigest()


def run(cwd, *args, reject=False):
    env = {'PATH': ''}
    if HOST == 'win64':
        env.update({k: os.environ[k] for k in ('SystemRoot', 'windir') if k in os.environ})
    r = subprocess.run(args, cwd=cwd, env=env, input=b'', capture_output=True, timeout=120)
    result = json.loads(r.stdout)
    if (r.returncode == 0) == reject or result.get('ok') != (not reject) or r.stderr:
        raise RuntimeError((args[1:], r.returncode, r.stdout[:200], r.stderr[:90]))
    if args[1:2] == ('dev',):
        assert result == dict(ok=True, certified=False, mode='development')
    return result


def make(native, dest):
    cc = native / 'build' / ('gyeol.exe' if HOST == 'win64' else 'gyeol-linux-x64')
    version = json.loads((native/'docs/language.json').read_bytes())['version']
    name = 'Gyeol-' + version + '-verifiers'
    if subprocess.check_output([cc, '--version'], cwd=native).decode().strip() != version:
        raise ValueError('issuer differs from the release catalog')
    files = {'README.md': GUIDE.replace('@VERSION@', version).encode(),
             'README.ko.md': KO.replace('@VERSION@', version).encode(), 'LICENSE': (native/'LICENSE').read_bytes(),
             'samples/score.gy': SCORE, 'samples/gap.json': (native/'examples/scalar_io.json').read_bytes()}
    rows = [[a, b, abs(a-b)] for b in range(-5, 6) for a in range(-7, 8)]
    files['samples/gap.jsonl'] = ''.join(json.dumps(row, separators=(',', ':'))+'\n' for row in rows).encode()
    with TemporaryDirectory() as tmp:
        d = Path(tmp)
        (d/'score.gy').write_bytes(SCORE)
        for label, target, suffix, obj in [('win64','windows-x64','.exe','.obj'), ('linux-x64','linux-x64','','.o')]:
            for mode in ('verify', 'recheck'):
                binary = 'gyeol-' + mode + suffix
                cli = d / binary
                run(native, cc, 'dev', 'build', mode+'_scalar.gy', '--target', target, '-o', cli)
                files[label+'/'+binary] = cli.read_bytes()
            for verb, ext in [('proof','.json'), ('object', obj)]:
                filename = 'score-' + label + ext
                run(d, cc, 'dev', verb, 'score.gy', '--target', target, '-o', filename)
                files['samples/'+filename] = (d/filename).read_bytes()
    files['SHA256SUMS'] = ''.join(sha(v)+'  '+k+'\n' for k, v in sorted(files.items())).encode()
    buf = BytesIO()
    with ZipFile(buf, 'w', compression=ZIP_STORED) as z:
        for k, data in sorted(files.items()):
            zi = ZipInfo(name+'/'+k)
            zi.create_system = 3
            zi.external_attr = (stat.S_IFREG | (0o755 if k.startswith('linux-x64/') else 0o644)) << 16
            z.writestr(zi, data)
    raw = buf.getvalue()
    with TemporaryDirectory() as tmp, ZipFile(BytesIO(raw)) as z:
        d = Path(tmp)
        if z.testzip() is not None or len(z.namelist()) != len(files):
            raise ValueError('bad archive layout')
        for k, data in files.items():
            item = z.read(name+'/'+k)
            if item != data:
                raise ValueError('mismatched entry '+k)
            path = d/k
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(item)
            if k.startswith('linux-x64/'):
                path.chmod(0o755)
        results = {}
        for platform, ext in [('linux-x64','.o'), ('win64','.obj')]:
            base = 'samples/score-'+platform
            proof, obj = base+'.json', base+ext
            verifier = d / HOST / ('gyeol-verify'+EXT)
            valid = run(d, verifier, proof, '--object', obj)
            if not valid.get('objectCompared') or valid['proofSha256'] != sha(files[proof]):
                raise ValueError('object verification missing')
            corrupt = bytearray(files[obj])
            corrupt[json.loads(files[proof])['exports'][0]['offset']] ^= 1
            (d/'mutated.obj').write_bytes(corrupt)
            bad = run(d, verifier, proof, '--object', 'mutated.obj', reject=True)
            results[platform] = dict(object=sha(files[obj]), proof=sha(files[proof]), refused=bad['reason'])
        checker = d / HOST / ('gyeol-recheck'+EXT)
        table = run(d, checker, 'samples/gap.json', 'samples/gap.jsonl')
        rows[31][-1] += 1
        (d/'incorrect.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='ascii')
        bad = run(d, checker, 'samples/gap.json', 'incorrect.jsonl', reject=True)
        results['table'] = dict(rows=len(rows), scope=table['scope'], refused=bad['reason'])
    dest.mkdir(exist_ok=True, parents=True)
    with (dest/(name+'.zip')).open('xb') as f:
        f.write(raw)
    print(json.dumps(dict(archive=sha(raw), bytes=len(raw), host=HOST, replay=results,
                          products={k:sha(v) for k,v in files.items() if k.startswith(('linux-x64/','win64/'))})))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--native', type=Path, default=Path.cwd())
    args = parser.parse_args()
    make(args.native.resolve(strict=True), args.out.resolve())
