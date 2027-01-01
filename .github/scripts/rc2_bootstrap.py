"""Rebuild RC2 from the released RC1 full and seed issuers, with no tools on PATH."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import json
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2] / 'native'
WIN = sys.platform == 'win32'
HOST = 'windows-x64' if WIN else 'linux-x64'
SUFFIX = '.exe' if WIN else ''
TAG = 'v0.2.0-rc.1'
NAME = 'Gyeol-' + TAG[1:] + ('-win64' if WIN else '-linux-x64')
URL = 'https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/' + TAG + '/' + NAME + '.zip'
CC = 'gyeol.exe' if WIN else 'gyeol-linux-x64'
SEED = 'gyeol-seed.exe' if WIN else 'gyeol-seed-linux-x64'
PIN = {
    'windows-x64': (
        '6d71db520ac2c38eb224008cd3360ee8d7723548ad431a358b01288d81d4ff3a',
        '2db5988ed7d809a56abd476bc1f97b71eb138340b803cebca698ed8a980179b1',
        'ae89a1ddbefafc7d82d45b46905748b260efe2a8f96ffd8bbd2dd7af44058de5'),
    'linux-x64': (
        '5f50277151c5e0aaac4610a84df30128a11cd49e341f9bdf5ad28b14bd472624',
        'ee1fad4cbf5c0b51c19202bd8044e287cbe09102a16944f6742862f47a37b7a2',
        '11a0ddea7c484529d8c20623c13817f96d81a5d6644ed4f7313bc1472d37b3a2'),
}


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def require(condition, label):
    if not condition:
        raise RuntimeError(label)


def bootstrap(archive, peer, dest):
    dest.mkdir(parents=True)
    pin, full_pin, seed_pin = PIN[HOST]
    require(digest(archive) == pin, 'RC1 archive digest')
    with ZipFile(archive) as files:
        for name, label, expected in [(CC, 'rc1', full_pin), (SEED, 'rc1-seed', seed_pin)]:
            data = files.read(NAME + '/native/build/' + name)
            require(sha256(data).hexdigest() == expected, label + ' digest')
            path = dest / (label + SUFFIX)
            path.write_bytes(data)
            path.chmod(0o755)
    report = dict(host=HOST, commit=os.environ.get('GITHUB_SHA'), url=URL,
                  archive=pin, issuer=full_pin, issuerSeed=seed_pin, generations={})
    version = json.loads((ROOT / 'docs/language.json').read_bytes())['version']
    env = {'PATH': ''}
    if WIN:
        env.update({k: os.environ[k] for k in ('SystemRoot', 'windir') if k in os.environ})

    def issue(tool, verb, name):
        output = dest / (name + SUFFIX)
        proc = subprocess.run([tool, verb, '-o', output, '--target', HOST], env=env, cwd=ROOT,
                              input=b'', capture_output=True, timeout=300)
        require(proc.returncode == 0 and not proc.stderr and json.loads(proc.stdout) == {'ok': True},
                (name, proc.returncode, proc.stdout[:250], proc.stderr[:250]))
        return output

    last = {}
    for label, verb, previous in [('seed', 'rebuild-seed', 'rc1-seed'), ('full', 'rebuild', 'rc1')]:
        compiler = dest / (previous + SUFFIX)
        chain = report['generations'][label] = []
        for i in range(1, 5):
            compiler = issue(compiler, verb, label + str(i))
            seen = subprocess.check_output([compiler, '--version'], cwd=ROOT, env=env, timeout=30)
            require(seen.decode('utf8').strip() == version, label + ' version')
            chain.append(digest(compiler))
            print(label, i, chain[-1], flush=True)
        require(len(set(chain)) == 1, label + ' did not converge')
        last[label] = compiler
    serial = issue(last['seed'], 'rebuild', 'serial')
    optimized = issue(serial, 'rebuild', 'optimized')
    require(optimized.read_bytes() == last['full'].read_bytes() == peer.read_bytes(),
            'seed, RC1 and independent release chain disagree')
    require(serial.read_bytes() != optimized.read_bytes(), 'expected a distinct seed-built serial issuer')
    report.update(version=version, serial=digest(serial), optimized=digest(optimized), peer=digest(peer))
    (dest / 'bootstrap.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf8')
    print(json.dumps(report))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--archive', type=Path)
    parser.add_argument('--peer', type=Path, default=ROOT / 'build' / CC)
    parser.add_argument('--out', type=Path, default=ROOT / 'build' / 'compare')
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        archive = args.archive
        if archive is None:
            archive = Path(tmp) / 'rc1.zip'
            subprocess.run(['curl.exe' if WIN else 'curl', '-fsSL', '--retry', '3',
                            '--proto', '=https', URL, '-o', archive], check=True)
        bootstrap(archive.resolve(strict=True), args.peer.resolve(strict=True), args.out.resolve())


if __name__ == '__main__':
    main()
