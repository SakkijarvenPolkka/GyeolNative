"""Check staged native products and optional release ZIPs without rebuilding.

Invoke from native/ with python -I -B -S tests/package_integrity.py
--portable build/portable [--archives build/packages] [--checksums SHA256SUMS].
Use verified outputs
of bootstrap/portable.py --write as the independent binary reference. The
four compiler editions are checked here. Example bundles have separate
validators. Never extract or execute an archive member.
"""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile, ZIP_STORED
import argparse
import json
import re
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'tests'))
from native_integrity import audit, image_check, require
sys.path.insert(0, str(ROOT/'bootstrap'))
from package import canonical, source_files, standalone, packages, encode_zip

PRODUCTS = {'win64': ('gyeol.exe', 'gyeol-seed.exe', 'gyeol-history.exe'),
            'linux-x64': ('gyeol-linux-x64', 'gyeol-seed-linux-x64'),
            'src': (), 'tools': ()}


def digest(raw):
    return sha256(raw).hexdigest()


def manifest(files):
    return ''.join(f'{digest(files[k])}  {k}\n' for k in sorted(files)).encode()


def products(folder):
    require(folder.resolve() == folder, folder, 'indirect product directory')
    names = {name for edition in PRODUCTS.values() for name in edition}
    require({p.name for p in folder.iterdir()} == names, folder, 'unexpected or missing portable product')
    result = {}
    for name in sorted(names):
        path = folder/name
        require(path.resolve() == path and path.is_file(), path, 'indirect product')
        raw = path.read_bytes()
        image_check(raw, 'history' if name == 'gyeol-history.exe' else 'compiler', name.endswith('.exe'))
        result[name] = raw
    local = 'gyeol.exe' if sys.platform == 'win32' else 'gyeol-linux-x64'
    require((ROOT/'build'/local).read_bytes() == result[local], local, 'installed host differs')
    return result


def members(raw, label):
    result = {}
    with ZipFile(BytesIO(raw)) as archive:
        for entry in archive.infolist():
            name = entry.filename.removeprefix(label+'/')
            require(entry.filename != name and entry.orig_filename == entry.filename
                    and entry.compress_type == ZIP_STORED and entry.compress_size == entry.file_size
                    and stat.S_ISREG(entry.external_attr >> 16), entry.filename, 'invalid release member')
            require(name not in result, name, 'duplicate member')
            result[name] = archive.read(entry)
    require(len(result) == len({k.casefold() for k in result}), label, 'case alias')
    # Re-encoding also checks ordering, permissions, timestamps, comments, trailing data and extra fields.
    require(encode_zip(label, result) == raw, label, 'noncanonical archive')
    return result


def check_files(edition, files, sources, binaries, version):
    payload = {'native/build/'+k: binaries[k] for k in PRODUCTS[edition]}
    paths = set(sources) | set(payload) | {'README.md', 'SHA256SUMS', 'RELEASE.json'}
    if edition == 'tools':
        paths.add('LICENSE')
        require(files.get('LICENSE') == (ROOT/'LICENSE').read_bytes(), edition, 'license')
    require(paths == set(files), edition, f'unexpected or missing paths {sorted(paths ^ set(files))}')
    require(files['SHA256SUMS'] == manifest({k: v for k, v in files.items() if k != 'SHA256SUMS'}),
            edition, 'member hashes')
    expected = dict(version=version, edition=edition, license='MIT', directory='native',
                    sourceManifestSHA256=digest(manifest(sources)), sourceCount=len(sources),
                    binaries={k: digest(v) for k, v in payload.items()})
    metadata = (json.dumps(expected, indent=2, sort_keys=True, ensure_ascii=False)+'\n').encode()
    require(files['RELEASE.json'] == metadata, edition, 'release metadata or binary digest')
    for name, contents in (sources | payload).items():
        require(files[name] == contents, name, 'differs from checked source or independent product')


def controls(files, sources, binaries, version):
    # Refresh internal checksums even for a dishonest payload. The external
    # product set, byte comparison and distribution must reject it anyway.
    compiler, seed = ('native/build/'+n for n in PRODUCTS['win64'][:2])
    cases = [('native/project.gic', b'cache'), ('native/build/worker.exe', files[compiler]),
             ('native/tests/oracle.py', b'pass\n'), (compiler, files[seed]),
             ('native/bootstrap/certify.py', b'pass\n'),
             ('native/cert/sha256.gy', b'// missing implementation\n'),
             ('native/cert/paths.gy', b'// removed path checks\n'),
             ('native/bootstrap/missing.py', b'pass\n')]
    for path, content in cases:
        changed = dict(files)
        changed[path] = content
        info = json.loads(files['RELEASE.json'])
        if path.startswith('native/build/'):
            info['binaries'][path] = digest(content)
        elif path in sources:
            info['sourceManifestSHA256'] = digest(manifest({**sources, path: content}))
        changed['RELEASE.json'] = (json.dumps(info, sort_keys=True, indent=2)+'\n').encode()
        del changed['SHA256SUMS']
        changed['SHA256SUMS'] = manifest(changed)
        try:
            check_files('win64', changed, sources, binaries, version)
        except ValueError:
            continue
        raise ValueError(f'accepted altered package {path}')
    return len(cases)


def check_receipt(raw, archives):
    # SHA256SUMS also lists separately tested examples and verification
    # evidence. Parse those names but never open paths supplied by a receipt.
    found = {}
    for line in raw.decode('ascii').splitlines():
        row = re.fullmatch(r'([0-9a-f]{64})  ([A-Za-z0-9][A-Za-z0-9_.-]*)', line)
        require(row and row[2].casefold() not in found, 'SHA256SUMS', 'invalid or duplicate row')
        found[row[2].casefold()] = (row[2], row[1])
    for path, expected in archives.items():
        require(found.get(path.casefold()) == (path, expected), path, 'archive digest differs from receipt')


def receipt_controls(archives):
    lines = [f'{h}  {path}\n' for path, h in sorted(archives.items())]
    valid = ''.join(lines)
    check_receipt(valid.encode(), archives)
    wrong = ('0' if valid[0] != '0' else '1') + valid[1:]
    for fixture in (wrong, ''.join(lines[1:]), valid+lines[0], valid.replace('  ', '  ../', 1)):
        try:
            check_receipt(fixture.encode(), archives)
        except ValueError:
            continue
        raise ValueError('accepted an inconsistent release receipt')
    return 4


def verify(portable, archives, checksums=None):
    if not __debug__ or sys.platform not in ('linux', 'win32'):
        raise RuntimeError('requires assertions and a native host')
    require(not checksums or archives, 'SHA256SUMS', 'provide --archives with a receipt')
    audit(ROOT)
    binaries = products(portable)
    version = canonical()['version']
    sources = source_files()
    core = standalone(sources, version, include_issuer=True)
    tools = {k: v for k, v in sources.items() if k not in core}
    for name in sources:
        developer = name.startswith(('native/tests/', 'native/bootstrap/', 'native/bench/'))
        developer |= name.endswith(('.py', '.cpp', '.c', '.S'))
        require((name in tools) == (developer and name != 'native/bootstrap/certify.py'),
                name, 'wrong tool or standalone edition')
    require({'native/bootstrap/certify.py', 'native/cert/sha256.gy', 'native/verify_scalar.gy',
             'native/cert/driver.gy', 'native/cert/linux.gy', 'native/cert/windows.gy', 'native/cert/paths.gy'} <= core.keys(),
            'src', 'incomplete standalone issuer')
    # This path does not call portable.pair(). Existing tests/packages.py
    # still runs its own two full builds and extracted seed round trips.
    first, = packages(source_only=True, include_issuer=True)
    second, = packages(source_only=True, include_issuer=True)
    require(first == second, 'src', 'nondeterministic source ZIP')
    report = dict(products={k: digest(v) for k, v in binaries.items()},
                  sourceZip=digest(first[1]), archives={}, packageControls=0)
    for edition in PRODUCTS if archives else ('src',):
        label = f'Gyeol-{version}-{edition}'
        path = label+'.zip'
        if archives:
            item = archives/path
            require(item.resolve() == item and item.is_file(), item, 'missing or indirect archive')
            raw = item.read_bytes()
            report['archives'][path] = digest(raw)
        else:
            raw = first[1]
        if edition == 'src':
            require((path, raw) == first, path, 'source archive differs from local build')
        files = members(raw, label)
        check_files(edition, files, tools if edition == 'tools' else core, binaries, version)
        if edition == 'win64':
            report['packageControls'] = controls(files, core, binaries, version)
    if archives:
        report['receiptControls'] = receipt_controls(report['archives'])
    if checksums:
        raw = checksums.read_bytes()
        check_receipt(raw, report['archives'])
        report['receiptSHA256'] = digest(raw)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--portable', type=Path, required=True)
    parser.add_argument('--archives', type=Path, help='directory with all four compiler ZIPs')
    parser.add_argument('--checksums', type=Path, help='independently verified release SHA256SUMS')
    args = parser.parse_args()
    print(json.dumps(verify(args.portable.absolute(), args.archives and args.archives.absolute(), args.checksums)))
