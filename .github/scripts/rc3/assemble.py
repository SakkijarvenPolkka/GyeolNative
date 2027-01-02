"""Issue the exact release tool set from RC2 in a fresh working tree."""
import argparse
from pathlib import Path
import hashlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import zipfile

if not __debug__:
    raise RuntimeError("Assertions are required")
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
WIN = os.name == 'nt'
HOST, OTHER = ('windows-x64', 'linux-x64') if WIN else ('linux-x64', 'windows-x64')
FULL = {'windows-x64': 'gyeol.exe', 'linux-x64': 'gyeol-linux-x64'}
SEED = {'windows-x64': 'gyeol-seed.exe', 'linux-x64': 'gyeol-seed-linux-x64'}
SUFFIX = {'windows-x64': '.exe', 'linux-x64': '.elf'}
VERSION = '0.2.0-rc.3'
RELEASE = '0.2.0-rc.2'
PREFIX = 'https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v' + RELEASE + '/'
# Exact published archive, full compiler and seed hashes. Do not derive these from a download.
ARCHIVES = {
    'win64': ('windows-x64', 'dc5d157c4e8f37b5512db14ebf14ce7272507575b26a7aa916280009b3c5387a',
              '0eddea4199f471279be68811fb98bcf9afd2c11925abe0fd5bfe0e17f973a7c6',
              'dbe5245e81758af9a49c700cdb865309cae8064eddf0672866fc8202feba232a'),
    'linux-x64': ('linux-x64', '9847b43dae078562b1b04d3c8c3f00e3181aa4c4ae3d79d57409c459cd166240',
                  '9848d6f9754b578ae2405206c62a14f0bea955e0bbbf56b1556283cc094f99f1',
                  '5bca8f54cfee9bdecd216160b2214cd5807143e0ba9a84539290068e1c38d0a8'),
}
# These independent approvals cover only the two bundled demonstration policies.
BILL = 'cb15d7906581421d99e7d29471679c789c05b869b88f09bbb309cd5f63c0037b'
PARCEL = '25c2d9c1db73bc4b5e4486eca3b17f761e268fd25e8b16f2ecbdce53f07bfc7c'
PY = [sys.executable, '-X', 'utf8', '-I', '-B', '-S']


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(path):
    return sha(path.read_bytes())


def read(path):
    return json.loads(path.read_bytes())


def record(path, value):
    with path.open('xb') as stream:
        stream.write((json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False) + '\n').encode())


def executable(path, raw):
    with path.open('xb') as file:
        file.write(raw)
    path.chmod(0o755)


def run(cwd, *args, capture=False, timeout=1200):
    print('>', Path(args[0]).name, *[str(x) for x in args[1:7]], flush=True)
    proc = subprocess.run(list(args), stdin=subprocess.DEVNULL, cwd=cwd,
                          stdout=subprocess.PIPE if capture else None, timeout=timeout, check=True)
    return proc.stdout


def previous(home, local):
    path = home / 'rc2'
    path.mkdir()
    pins = {}
    for edition, (target, expected, full, small) in ARCHIVES.items():
        name = 'Gyeol-' + RELEASE + '-' + edition
        file = name + '.zip'
        archive = (local or path) / file
        if local is None:
            run(path, 'curl.exe' if WIN else 'curl', '--proto', '=https', '--proto-redir', '=https',
                '-fsSL', '--retry', '3', '-o', archive, PREFIX + file)
        assert digest(archive) == expected, file
        if local is not None and target == HOST:
            shutil.copyfile(archive, path/file)
        with zipfile.ZipFile(archive) as source:
            assert not source.testzip() and len(source.namelist()) == len(set(source.namelist()))
            for item, pin in [(FULL[target], full), (SEED[target], small)]:
                data = source.read(name + '/native/build/' + item)
                assert sha(data) == pin, item
                executable(path / item, data)
                pins[item] = pin
    record(home / 'test/issuers.json', pins)


def snapshot(home):
    project = home / 'project'
    n = project / 'native'
    tests = home / 'test'
    tests.mkdir(parents=True)
    manifest = (ROOT / 'native/platform/distribution.txt').read_text('ascii').splitlines()
    assert manifest == sorted(set(manifest))
    inputs = {}
    extra = ['.github/scripts/rc2_cli.py', 'AGENTS.md', 'GPT.md', 'LICENSE', 'README.md']
    for item in ['native/' + x for x in manifest] + extra:
        src = ROOT / item
        assert src.resolve() == src and src.is_file() and src.is_relative_to(ROOT)
        dest = project / item
        dest.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(src, dest)
        inputs[item] = digest(src)
    base = read(HERE / 'baseline.json')
    assert all(inputs[p] == pin for p, pin in base['publicTests'].items())
    record(tests / 'inputs.json', inputs)
    for file in HERE.iterdir():
        if file.is_file() and file.suffix in ('.py', '.json'):
            shutil.copyfile(file, tests / file.name)
    run(n, *PY, 'bootstrap/catalog.py', '--check')
    return n


def assemble(home, archives):
    home.mkdir(parents=True, exist_ok=False)
    n = snapshot(home)
    previous(home, archives)
    test = home / 'test'
    build = n / 'build'
    build.mkdir()
    boot = home / 'boot'
    cmd = [*PY, 'tests/certification_bootstrap.py']
    run(n, *cmd, '--issuers', home / 'rc2', '--out', boot)
    result = read(boot / 'report.json')
    assert result['ok'] and result['generations'] == 4 and not result['matching']
    for key, file, name in [
        ('full', 'full4' + SUFFIX[HOST], FULL[HOST]), ('seed', 'seed4' + SUFFIX[HOST], SEED[HOST]),
        ('fullCross', 'full-cross' + SUFFIX[OTHER], FULL[OTHER]),
        ('seedCross', 'seed-cross' + SUFFIX[OTHER], SEED[OTHER]),
        ('history', 'history.exe', 'gyeol-history.exe'),
    ]:
        image = boot / 'images' / file
        assert digest(image) == result['products'][key]
        executable(build / name, image.read_bytes())
    compiler = build / FULL[HOST]
    assert run(n, compiler, '--version', capture=True).decode().strip() == VERSION
    assert json.loads(run(n, compiler, 'spec', '--json', capture=True)) == read(n / 'docs/language.json')
    help_text = run(n, compiler, '--help', capture=True).decode()
    assert all(t in help_text for t in (VERSION, 'closed pure i64', 'dev build', 'gyeol-verify', 'nmh:data'))
    run(n, *cmd, '--issuers', build, '--out', home / 'matching', '--peer', build, '--matching')
    rebuilt = read(home / 'matching/report.json')
    assert rebuilt['ok'] and rebuilt['matching'] and rebuilt['generations'] == 4
    assert result['products'] == rebuilt['products']
    source = n / 'examples/certified-bill'
    assert digest(source / 'gyeol.policy.json') == BILL
    assert digest(n / 'examples/certified-parcel/gyeol.policy.json') == PARCEL
    # The challenge is drawn only after the compiler products have been frozen.
    installers = {}
    for target in FULL:
        box = home / target
        suffix = '.exe' if target == 'windows-x64' else ''
        run(n, *PY, 'bootstrap/certify.py', '--compiler', compiler, '--target', target,
            '--target-compiler', build / FULL[target], '--out', box, '--policy', source / 'gyeol.policy.json',
            '--approve-sha256', BILL)
        info = read(box / 'installation.json')
        assert info['policySha256'] == BILL and info['target'] == target
        assert all(digest(box / k) == v for k, v in info['sha256'].items())
        installers[target] = info
        ver = 'gyeol-verify' + suffix
        executable(build / ver, (box / ver).read_bytes())
        rep = json.loads(run(n, compiler, 'dev', 'build', 'recheck_scalar.gy', '-o',
                             build / ('gyeol-recheck' + suffix), '--target', target, capture=True))
        assert rep == dict(ok=True, certified=False, mode='development')
    products = {p.name: digest(p) for p in build.iterdir() if p.is_file()}
    assert len(products) == 9
    record(test / 'tools.json', products)
    pin = run(ROOT, 'git', 'rev-parse', 'HEAD', capture=True).decode().strip()
    tree = run(ROOT, 'git', 'rev-parse', 'HEAD^{tree}', capture=True).decode().strip()
    assert pin == os.environ.get('GITHUB_SHA', pin)
    scope = dict(commit=pin, tree=tree, version=VERSION, projectInputs=digest(test / 'inputs.json'),
                 products=digest(test / 'tools.json'), host=HOST, run=os.environ.get('GITHUB_RUN_ID'))
    record(test / 'commit.json', scope)
    record(test / 'post-freeze.json', dict(commit=pin, fixture=digest(source / 'bill.gy'),
          policy=BILL, installations=installers, salt=secrets.token_hex(32), caseCount=8))
    print('Verified four generations from each issuer set', HOST, products, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--archives', type=Path, help='Offline copy of the published RC2 platform ZIPs')
    opts = parser.parse_args()
    assemble(opts.destination.resolve(), opts.archives.resolve(strict=True) if opts.archives else None)
