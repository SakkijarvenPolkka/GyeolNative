"""Create deterministic source and portable archives from an explicit allowlist."""
from pathlib import Path
from posixpath import dirname,join,normpath
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile,ZipInfo,ZIP_STORED
import argparse,json,re,stat,sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'bootstrap'))
from portable import pair
from catalog import validate,canonical

def sha(raw): return sha256(raw).hexdigest()
def encoded(obj): return (json.dumps(obj,sort_keys=True,indent=2,ensure_ascii=False)+'\n').encode()

def allowed_source(name):
    if name in {'.gitignore','.gitattributes','LICENSE','README.md','GPT.md','project.py','portable_math.gy','recheck_scalar.gy','verify_scalar.gy'}:
        return True
    if name in {'cert/driver.gy','cert/windows.gy','cert/linux.gy'}: return True
    parts=name.split('/')
    if len(parts)<2 or parts[0] not in {'bench','bootstrap','docs','examples','host','platform','seed','src','stdlib','tests'}:
        return False
    # Permit grouped examples while preserving the single-level layout
    # for compiler inputs. Each component must be valid on both hosts.
    if len(parts)>2 and parts[0]!='examples':
        return False
    policy=parts[0]=='examples' and len(parts)>2 and parts[-1]=='gyeol.policy.json'
    if not policy and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*\.(?:gy|gya|gir|py|txt|json|md|ebnf|c|cpp|S)',parts[-1]):
        return False
    if any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*',p) for p in parts[1:-1]):
        return False
    return not any(re.fullmatch(r'(?i:con|nul|prn|aux|(?:com|lpt)[1-9])',p.partition('.')[0]) for p in parts)

def source_files():
    if not __debug__: raise RuntimeError('verification requires assertions')
    validate()
    names=(ROOT/'platform'/'distribution.txt').read_text('ascii').splitlines()
    if names!=sorted(set(names)) or len({v.casefold() for v in names})!=len(names):
        raise ValueError('duplicate or unsorted distribution manifest')
    required={'LICENSE','README.md','GPT.md','portable_math.gy','recheck_scalar.gy','verify_scalar.gy','docs/language.json','docs/spec-lock.json',
              'bootstrap/portable_scalar.py','host/history.gya','seed/sources.txt','platform/distribution.txt','platform/inputs.txt','platform/sources.txt','bootstrap/package.py'}
    required.update((ROOT/'platform'/'inputs.txt').read_text('ascii').splitlines())
    required.update({'bootstrap/certify.py','cert/driver.gy','cert/windows.gy','cert/linux.gy','docs/closed-project.md','docs/rc3.md','docs/release-readiness.md',
                     'tests/certification.py','tests/certification_bootstrap.py'})
    required.update((ROOT/'platform'/'sources.txt').read_text('ascii').splitlines())
    required.update((ROOT/'seed/sources.txt').read_text('ascii').splitlines())
    if not required.issubset(names): raise ValueError('incomplete distribution manifest')
    rows={}
    for name in names:
        if not allowed_source(name): raise ValueError('disallowed path '+name)
        path=ROOT/name
        if path.resolve()!=path or not stat.S_ISREG(path.lstat().st_mode) or path.stat().st_size>2<<20:
            raise ValueError('unsafe distribution source '+name)
        raw=path.read_bytes()
        if b'\0' in raw or b'\r' in raw: raise ValueError('expected LF text '+name)
        raw.decode('utf8')
        rows['native/'+name]=raw
    return rows

def manifest(files):
    return ''.join(sha(v)+'  '+k+'\n' for k,v in sorted(files.items())).encode()

def encode_zip(name,files):
    # Stored entries make the exact bytes independent of platform zlib.
    buf=BytesIO()
    with ZipFile(buf,'w',compression=ZIP_STORED) as archive:
        for k,raw in sorted(files.items()):
            info=ZipInfo(name+'/'+k,date_time=(1980,1,1,0,0,0))
            info.create_system=3
            mode=0o755 if k.endswith('-linux-x64') else 0o644
            info.external_attr=(stat.S_IFREG|mode)<<16
            archive.writestr(info,raw)
    return buf.getvalue()

def standalone(sources,version):
    files={k:v for k,v in sources.items()
           if not k.startswith(('native/bench/','native/tests/','native/bootstrap/'))
           and not k.endswith(('.py','.cpp','.c','.S'))}
    # Keep local navigation offline. Only the omitted developer files need the release tag.
    remote='https://github.com/SakkijarvenPolkka/GyeolNative/blob/v'+version+'/'
    for name in files:
        if not name.endswith('.md'): continue
        def link(match):
            target=normpath(join(dirname(name),match[1]))
            if target in sources and target not in files: return ']('+remote+target
            return match[0]
        files[name]=re.sub(r'\]\(([\w./-]+)(?=[#)])',link,files[name].decode('utf8')).encode()
    return files

def packages(source_only=False):
    sources=source_files()
    version=canonical()['version']
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+-(?:preview\.[0-9]+(?:\.[0-9]+)?(?:-dev)?|rc\.[1-9][0-9]*(?:\.cert-dev\.[1-9][0-9]*)?)',version):
        raise ValueError('unexpected version')
    core=standalone(sources,version)
    tools={k:v for k,v in sources.items() if k not in core}
    payloads={'src':{}}
    if not source_only:
        payloads['tools']={}
        products=pair()
        for platform,ending in [('win64','.exe'),('linux-x64','-linux-x64')]:
            payloads[platform]={'native/build/'+n:v for n,v in products.items() if n.endswith(ending)}
    for platform,extra in payloads.items():
        label='Gyeol-'+version+'-'+platform
        edition=tools if platform=='tools' else core
        files={**edition,**extra}
        files['RELEASE.json']=encoded(dict(version=version,edition=platform,license='MIT',directory='native',
                                          sourceManifestSHA256=sha(manifest(edition)),sourceCount=len(edition),
                                          binaries={k:sha(v) for k,v in extra.items()}))
        intro='# Gyeol '+version+' / '+platform+'\n\nOpen the native directory and read README.md and GPT.md.\n'
        if platform=='tools':
            files['LICENSE']=sources['native/LICENSE']
            intro='# Gyeol '+version+' / optional developer tools\n\n'
            intro+='Copy the contents of native/ into the native/ directory of the matching platform or source archive. No existing file needs to be overwritten. See the optional development checks in that directory’s README.md.\n'
        elif platform=='src':
            intro+='\nUse a matching Gyeol seed from a verified platform archive. See [the build guide](native/docs/selfhost.md).\n'
        else:
            command=r'.\build\gyeol-seed.exe rebuild -o stage.exe' if platform=='win64' else './build/gyeol-seed-linux-x64 rebuild -o stage'
            intro+='\n~~~\ncd native\n'+command+'\n~~~\n'
            intro+='\nSee [the build guide](native/docs/selfhost.md) for promotion and verification. Links to omitted developer files open the matching source on GitHub. The separate tools archive includes those files for offline use.\n'
        if platform != 'tools':
            intro+='\nRead [installation and migration](native/docs/rc3.md). Default builds require a reviewed project installation. '
            intro+='Use the matching tools ZIP for issuance. For ordinary uncertified code, explicitly use dev build.\n'
        if '.cert-dev.' in version:
            intro+='\nPrivate certification development build. Do not publish. '
            intro+='For policy installation use the matching tools archive and see native/docs/closed-project.md. '
            intro+='Use explicit dev commands only for uncertified work.\n'
        files['README.md']=intro.encode()
        files['SHA256SUMS']=manifest(files)
        yield label+'.zip',encode_zip(label,files)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source-only',action='store_true')
    ap.add_argument('--write',action='store_true',help='create new files under build/packages')
    args=ap.parse_args()
    summary={}
    out=ROOT/'build'/'packages'
    if args.write:
        out.mkdir(exist_ok=True,parents=True)
        if out.resolve()!=out or out.is_symlink(): raise ValueError('unexpected package destination')
    for name,raw in packages(args.source_only):
        summary[name]=dict(sha256=sha(raw),bytes=len(raw))
        if args.write:
            dest=out/name
            if dest.exists():
                if dest.is_symlink() or not dest.is_file() or dest.read_bytes()!=raw:
                    raise FileExistsError('archive already exists with different contents')
            else:
                with dest.open('xb') as f: f.write(raw)
    print(json.dumps(dict(packages=summary,written=args.write)))

if __name__=='__main__': main()
