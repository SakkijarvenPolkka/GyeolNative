"""Check all stable archive entries, cross-edition contents, binary hashes and modes."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path, PurePosixPath
from zipfile import ZipFile
import json
import stat
import posixpath
import re

VERSION='0.2.0'
LABEL='Gyeol-'+VERSION+'-'
PLATFORMS=('win64','linux-x64')
OFFLINE=tuple(p+'-offline' for p in PLATFORMS)
EDITIONS=('src','tools',*PLATFORMS,*OFFLINE,'kernels','bmp','verifiers')


def sha(data):
    return sha256(data).hexdigest()


def manifest(files):
    return ''.join(sha(data)+'  '+name+'\n' for name,data in sorted(files.items())).encode('utf8')


def contents(path):
    with ZipFile(path) as archive:
        names=archive.namelist()
        assert len(names)==len({name.casefold() for name in names})
        assert sum(item.file_size for item in archive.infolist()) < 200_000_000
        files={}
        for item in archive.infolist():
            name=item.filename
            assert not item.is_dir() and name.startswith(path.stem+'/')
            assert not PurePosixPath(name).is_absolute() and '\\' not in name and ':' not in name
            assert not any(part in ('','.','..') for part in name.split('/'))
            assert not stat.S_ISLNK(item.external_attr>>16)
            rel=name.split('/',1)[1]
            files[rel]=archive.read(item)
            if rel.startswith('linux-x64/') or rel.endswith('-linux-x64'):
                assert item.external_attr>>16 & 0o111
        claimed=files.pop('SHA256SUMS')
        assert manifest(files)==claimed, path.name
        return files


def offline(archives, inventory, source_pins):
    """Compare each kit with its platform, tools and original, unmodified sources."""
    full = None
    for platform in PLATFORMS:
        edition = platform + '-offline'
        files = archives[edition]
        manifest_doc = json.loads(files['RELEASE.json'])
        assert set(files) - inventory == {'README.md', 'RELEASE.json'} | {
            n for n in archives[platform] if n.startswith('native/build/')}
        subset = {k: files[k] for k in inventory}
        assert set(subset) == inventory
        if full is not None:
            assert full == subset
        full = subset
        executable = {k: v for k, v in files.items() if k.startswith('native/build/')}
        assert executable and executable == {
            k: v for k, v in archives[platform].items() if k.startswith('native/build/')}
        assert manifest_doc == dict(edition=edition, version=VERSION, license='MIT', directory='native',
            sourceCount=len(subset), sourceManifestSHA256=sha(manifest(subset)),
            binaries={k: sha(v) for k, v in executable.items()})
        if source_pins is not None:
            assert all(sha(data) == source_pins[key] for key, data in subset.items())
    overlay = {name: data for name, data in archives['tools'].items() if name.startswith('native/')}
    assert overlay == {k: full[k] for k in overlay}
    # In the smaller editions, local references to omitted tools use the matching version tag.
    def markdown(name, content):
        def expand(match):
            key = posixpath.normpath(posixpath.join(posixpath.dirname(name), match[1]))
            if key not in overlay:
                return match[0]
            return '](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v' + VERSION + '/' + key
        return re.sub(r'\]\(([\w./-]+)(?=[#)])', expand, content.decode('utf8')).encode()
    for key in inventory - overlay.keys():
        data = full[key]
        assert archives['src'][key] == (markdown(key, data) if key.endswith('.md') else data), key
    return sha(manifest(full))


def validate(root, products, complete=False, source_pins=None):
    if not __debug__:
        raise RuntimeError('Assertions are required')
    inventory={}
    packages={}
    for edition in EDITIONS:
        path=root/(LABEL+edition+'.zip')
        data=path.read_bytes()
        files=contents(path)
        inventory[path.name]=dict(sha256=sha(data),bytes=len(data),entries=len(files)+1)
        packages[edition]=files
    src=packages['src']
    core={k:v for k,v in src.items() if k.startswith('native/')}
    binaries={}
    for edition in ('src','tools','win64','linux-x64'):
        files=packages[edition]
        doc=json.loads(files['RELEASE.json'])
        assert doc['version']==VERSION and doc['edition']==edition and doc['license']=='MIT'
        issued={k:sha(v) for k,v in files.items() if k.startswith('native/build/')}
        assert doc['binaries']==issued
        binaries.update({k.split('/')[-1]:v for k,v in issued.items()})
        local={k:v for k,v in files.items() if k.startswith('native/') and k not in issued}
        assert doc['sourceCount']==len(local) and doc['sourceManifestSHA256']==sha(manifest(local))
        if edition!='tools':
            assert local==core
        else:
            assert not set(local).intersection(core)
            listed={f'native/{k}' for k in core['native/platform/distribution.txt'].decode().splitlines()}
            assert set(core).union(local)==listed
    all_sources=offline(packages,listed,source_pins)
    verifiers=packages['verifiers']
    assert verifiers['README.md'].splitlines()[0]==('# Gyeol '+VERSION+' verification tools').encode()
    assert verifiers['README.ko.md'].splitlines()[0]==('# 결 '+VERSION+' 독립 검증기').encode()
    assert 'native/docs/closed-project.md' in core
    for k,raw in verifiers.items():
        if k.startswith(('linux-x64/','win64/')):
            binaries[k.split('/')[-1]]=sha(raw)
    assert len(products)==len(binaries)==9 and binaries==products
    assert packages['bmp']['bmp.gy']==core['native/examples/bmp.gy']
    assert packages['kernels']['affine.gy']==core['native/examples/affine.gy']
    assert verifiers['samples/gap.json']==core['native/examples/scalar_io.json']
    for osname in ('linux-x64','win64'):
        key='samples/score-'+osname
        obj=verifiers[key+('.o' if osname=='linux-x64' else '.obj')]
        export,=json.loads(verifiers[key+'.json'])['exports']
        code=bytes.fromhex(export['hex']);offset=export['offset']
        assert offset>=0 and code and obj[offset:offset+len(code)]==code
    if complete:
        p=root/(LABEL+'verification.zip')
        verified=contents(p)
        summary=(root/'verification.json').read_bytes()
        assert verified['verification.json']==summary
        verification=json.loads(summary)
        assert verification['products']==products and verification['ok'] is True
        assert verification['packages']==inventory
        assert verification['sourceManifestSHA256']==all_sources
        assets={name:(root/name).read_bytes() for name in inventory}
        assets.update({p.name:p.read_bytes(),'verification.json':summary})
        assert (root/'SHA256SUMS').read_bytes()==manifest(assets)
        assert set(f.name for f in root.iterdir())==set(assets)|{'SHA256SUMS'}
        inventory[p.name]=dict(sha256=sha(p.read_bytes()),bytes=p.stat().st_size,entries=len(verified)+1)
    return dict(version=VERSION,packages=inventory,toolDigests=binaries,distribution=len(listed),sourceManifestSHA256=all_sources,ok=True)


if __name__=='__main__':
    parser=ArgumentParser(description=__doc__)
    parser.add_argument('directory',type=Path)
    args=parser.parse_args()
    products=json.loads((args.directory/'verification.json').read_bytes())['products']
    print(json.dumps(validate(args.directory,products,True),sort_keys=True,indent=2))
