"""Transfer a narrowly selected set of runner results without build caches or project directories."""
import argparse
from pathlib import Path
import re
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from assemble import HOST, digest, read, record
from check_packages import EDITIONS, LABEL, manifest
from audit_run import audit as audit_suite
from audit_workers import audit as audit_workers

FIXED = ['commit.json', 'post-freeze.json', 'inputs.json', 'issuers.json', 'tools.json',
         'baseline.json', 'order.json', 'development.py', 'unextended.json']
REPORTS = [
    'acceptance/report.json', 'acceptance/metered-bill-results.json', 'acceptance/parcel-results.json',
    'trace/result.json', 'trace/executions.json', 'trace/rows.json', 'nodes/coverage.json', 'wire/wire.json',
    'cert.json', 'integrity/report.json', 'boundaries/result.json', 'holdout/result.json', 'field/result.json',
    'diagnostics/report.json', 'workers/report.json', 'workers/audit.json',
] + ['delivery/'+stem+'.json' for stem in ('abi', 'examples', 'images', 'installed', 'kernels',
                                         'packages', 'source', 'standalone', 'verifiers')]


def collect(home, packet):
    src = home/'test'
    dst = packet/'records'
    dst.mkdir(parents=True)
    def copy(file, relative):
        target = dst/relative
        assert file.is_file() and file.resolve() == file and target.resolve().is_relative_to(dst)
        target.parent.mkdir(parents=True, exist_ok=True)
        assert not target.exists()
        shutil.copyfile(file, target)
        assert digest(file) == digest(target)
    for name in FIXED:
        copy(src/name, 'test/'+name)
    for name in REPORTS:
        copy(home/name, name)
    for role in ('boot', 'matching'):
        data = read(home/role/'report.json')
        assert data['path'] == ''
        for key in ('source', 'peer', 'issuers'):
            if data[key] is not None:
                data[key] = Path(data[key]).resolve().relative_to(home).as_posix()
        record(dst/(role+'.json'), data)
    suite = src/'round'
    for folder, allowed in [('', {'.json', '.jsonl'}), ('logs', {'.out', '.err'}), ('traces', {'.json'})]:
        for f in (suite/folder).iterdir():
            if f.is_file() and f.suffix in allowed:
                assert re.fullmatch(r'[A-Za-z0-9._-]+', f.name)
                copy(f, f.relative_to(home))
    if HOST == 'linux-x64':
        for target in ['linux-x64', 'windows-x64']:
            for jobs in range(1,5):
                label = target+'-'+str(jobs)
                copy(home/'workers/work'/label/'processes.trace', 'workers/'+label+'.trace')
    assert audit_suite(dst/'test', dst/'test/round')['allIncludingCLI']
    assert audit_workers(dst/'test', dst/'workers')['passed']
    data = {p.relative_to(dst).as_posix(): p.read_bytes() for p in dst.rglob('*') if p.is_file()}
    (dst/'SHA256SUMS').write_bytes(manifest(data))
    if HOST == 'linux-x64':
        assets = packet/'assets'
        assets.mkdir()
        for label in EDITIONS:
            name = LABEL+label+'.zip'
            shutil.copyfile(home/'assets'/name, assets/name)
    print('Verified records', HOST, len(data), digest(dst/'SHA256SUMS'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('home', type=Path)
    parser.add_argument('packet', type=Path)
    args = parser.parse_args()
    collect(args.home.resolve(strict=True), args.packet.resolve())
