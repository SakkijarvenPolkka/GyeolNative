"""Independently audit both single-archive editions against checked sources and products."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tests'))
from package_integrity import (PRODUCTS, audit, canonical, check_receipt, digest, manifest,
                               members, products, receipt_controls, require, source_files)
from package import offline_guide


def inspect(host, files, sources, binaries, version):
    name = host + '-offline'
    extra = {'native/build/'+k: binaries[k] for k in PRODUCTS[host]}
    expected = set(sources) | set(extra) | {'README.md', 'RELEASE.json', 'SHA256SUMS'}
    require(set(files) == expected, name, 'kit member set differs')
    require(files['SHA256SUMS'] == manifest({k: v for k, v in files.items() if k != 'SHA256SUMS'}),
            name, 'kit checksum table')
    meta = dict(edition=name, directory='native', license='MIT', version=version,
                sourceCount=len(sources), sourceManifestSHA256=digest(manifest(sources)),
                binaries={k: digest(v) for k, v in extra.items()})
    require(files['RELEASE.json'] == (json.dumps(meta, sort_keys=True, indent=2)+'\n').encode(),
            name, 'kit metadata')
    require(files['README.md'] == offline_guide(version, host), name, 'installation steps differ')
    for path, original in (sources | extra).items():
        require(files[path] == original, path, 'archive differs from checked input')
    return len(expected)


def controls(host, files, sources, binaries, version):
    compiler = 'native/build/'+PRODUCTS[host][0]
    changes = [('native/tests/run.py', None), ('native/bootstrap/certify.py', b'pass\n'),
               ('native/verify_scalar.gy', b'// omitted\n'), ('native/examples/certified-bill/gyeol.policy.json', b'{}'),
               ('native/build/gyeol-cert', b'not part of an unissued compiler'),
               ('native/build/demo.gic', b'private'), ('README.md', b'omit verification'),
               (compiler, binaries[PRODUCTS[host][1]])]
    for path, data in changes:
        trial = dict(files)
        if data is None:
            trial.pop(path)
        else:
            trial[path] = data
        info = json.loads(files['RELEASE.json'])
        if path in sources:
            altered = {k: trial[k] for k in sources if k in trial}
            info.update(sourceManifestSHA256=digest(manifest(altered)), sourceCount=len(altered))
        if path.startswith('native/build/'):
            info['binaries'][path] = digest(data)
        trial['RELEASE.json'] = (json.dumps(info, sort_keys=True, indent=2)+'\n').encode()
        del trial['SHA256SUMS']
        trial['SHA256SUMS'] = manifest(trial)
        try:
            inspect(host, trial, sources, binaries, version)
        except ValueError:
            continue
        raise ValueError(f'accepted modified offline kit {path}')
    return len(changes)


def verify(portable, archives, receipt):
    if not __debug__ or sys.platform not in ('linux', 'win32'):
        raise RuntimeError('requires assertions and a native host')
    audit(ROOT)
    sources, binaries = source_files(), products(portable)
    version = canonical()['version']
    report = dict(archives={}, count={}, controls=0)
    for host in ('win64', 'linux-x64'):
        label = f'Gyeol-{version}-{host}-offline'
        path = archives/(label+'.zip')
        require(path.resolve() == path and path.is_file(), path, 'missing or indirect kit')
        data = path.read_bytes()
        report['archives'][path.name] = digest(data)
        files = members(data, label)
        report['count'][host] = inspect(host, files, sources, binaries, version)
        report['controls'] += controls(host, files, sources, binaries, version)
    report['receiptControls'] = receipt_controls(report['archives'])
    if receipt:
        check_receipt(receipt.read_bytes(), report['archives'])
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--portable', type=Path, required=True)
    parser.add_argument('--archives', type=Path, required=True)
    parser.add_argument('--checksums', type=Path)
    args = parser.parse_args()
    print(json.dumps(verify(args.portable.absolute(), args.archives.absolute(), args.checksums)))
