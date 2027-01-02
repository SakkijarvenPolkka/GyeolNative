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

CERT_SOURCES = frozenset({'cert/driver.gy','cert/paths.gy','cert/linux.gy','cert/sha256.gy','cert/windows.gy'})

def sha(raw): return sha256(raw).hexdigest()
def encoded(obj): return (json.dumps(obj,sort_keys=True,indent=2,ensure_ascii=False)+'\n').encode()

def allowed_source(name):
    if name in {'.gitignore','.gitattributes','LICENSE','README.md','GPT.md','project.py','portable_math.gy','recheck_scalar.gy','verify_scalar.gy'}:
        return True
    if name in CERT_SOURCES: return True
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
    required.update(CERT_SOURCES)
    required.update({'bootstrap/certify.py','docs/closed-project.md','docs/rc3.md','docs/rc4.md','docs/release-readiness.md',
                     'tests/certification.py','tests/certification_bootstrap.py','tests/certification_digest.py',
                     'tests/runner_modes.py','tests/run.py','tests/cert_broker_role.py','tests/policy_admission.py',
                     'tests/project_named.py','tests/contracted_entry.py','tests/certification_evidence.py','tests/offline_archive.py'})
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

def standalone(sources,version,*,include_issuer=False):
    """Select a native-only core, or include the stdlib policy issuer for distribution."""
    files={k:v for k,v in sources.items()
           if (include_issuer and k=='native/bootstrap/certify.py') or
           (not k.startswith(('native/bench/','native/tests/','native/bootstrap/'))
            and not k.endswith(('.py','.cpp','.c','.S')))}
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

def offline_guide(version,platform):
    win=platform=='win64'
    py=('py -3' if win else 'python3')+' -I -B -S'
    exe='gyeol.exe' if win else 'gyeol-linux-x64'
    image='bill.exe' if win else 'bill'
    installed='../../../approved-tools/'+exe
    amount='./'+image
    if win:
        installed=installed.replace('/','\\')
        amount=amount.replace('/','\\')
    return f"""# Gyeol {version} / {platform} offline kit

Verify this archive against an independent release digest before extracting it to a fresh folder.
Use {'PowerShell' if win else 'a shell and an extractor that preserves executable permissions'} and Python 3.11 or later.
No source checkout, overlay, network connection or Python package download is required.
Stop if a command fails. Start in the folder containing this file.

## Development self-test

~~~
cd native
{py} tests/run.py --mode dev
~~~

The full local suite takes time. Optional historical peers and token counts are reported separately.
Development does not certify a program.

## Install and qualify the reviewed demo

Stay in native. Read [the policy](native/examples/certified-bill/gyeol.policy.json) and the
[certification limits](native/docs/closed-project.md). The digest below is for this demonstration only.
For real work obtain the digest from an independent reviewer, keep the trusted installation
outside the project and protect it from edits by project authors. Never approve a policy by
computing the digest of an unreviewed file.

~~~
{py} bootstrap/certify.py --compiler build/{exe} --policy examples/certified-bill/gyeol.policy.json --approve-sha256 cb15d7906581421d99e7d29471679c789c05b869b88f09bbb309cd5f63c0037b --out ../approved-tools
{py} tests/run.py --mode certified --tools ../approved-tools --out ../certification-evidence
cd examples/certified-bill
{installed} build bill.gy -o {image}
{installed} verify bill.gy -o {image}
{amount} 27 4
~~~

Both project commands must return certified true. The last command should print 955.
The installed toolchain is tied to this policy. Results for the demo do not cover other programs.
""".encode()


def release_version(value):
    """Accept canonical SemVer triples and the project's existing pre-release labels."""
    core = r'(?:0|[1-9][0-9]*)'
    preview = r'preview\.[0-9]+(?:\.[0-9]+)?(?:-dev)?'
    candidate = r'rc\.[1-9][0-9]*(?:\.cert-dev\.[1-9][0-9]*)?'
    pattern = rf'{core}\.{core}\.{core}(?:-(?:{preview}|{candidate}))?'
    if not isinstance(value, str) or not re.fullmatch(pattern, value):
        raise ValueError('unexpected version')
    return value


def packages(source_only=False,*,offline=False,include_issuer=False):
    """The compact API keeps Python in the overlay. Release archives carry the issuer."""
    if offline and source_only: raise ValueError('choose either source or offline')
    sources=source_files()
    version=release_version(canonical()['version'])
    core=standalone(sources,version,include_issuer=include_issuer)
    tools={k:v for k,v in sources.items() if k not in core}
    payloads={} if offline else {'src':{}}
    if not source_only:
        if not offline: payloads['tools']={}
        products=pair()
        for platform,ending in [('win64','.exe'),('linux-x64','-linux-x64')]:
            payloads[platform]={'native/build/'+n:v for n,v in products.items() if n.endswith(ending)}
    for platform,extra in payloads.items():
        name=platform+'-offline' if offline else platform
        label='Gyeol-'+version+'-'+name
        edition=sources if offline else tools if platform=='tools' else core
        files={**edition,**extra}
        files['RELEASE.json']=encoded(dict(version=version,edition=name,license='MIT',directory='native',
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
            intro+='\nRead [installation and migration](native/docs/rc4.md). Default builds require a reviewed project installation. '
            if include_issuer:
                intro+='The included [issuer](native/bootstrap/certify.py) requires Python 3.11 or later. '
            else:
                intro+='This minimal core has no Python files. Use the matching minimal tools overlay for issuance. '
            intro+='For ordinary uncertified code, explicitly use dev build.\n'
        if '.cert-dev.' in version:
            intro+='\nPrivate certification development build. Do not publish. '
            intro+='For policy installation see native/docs/closed-project.md in the platform archive. '
            intro+='Use explicit dev commands only for uncertified work.\n'
        files['README.md']=offline_guide(version,platform) if offline else intro.encode()
        files['SHA256SUMS']=manifest(files)
        yield label+'.zip',encode_zip(label,files)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    choice=ap.add_mutually_exclusive_group()
    choice.add_argument('--source-only',action='store_true')
    choice.add_argument('--offline',action='store_true',help='two self-contained host kits including tests')
    choice.add_argument('--minimal',action='store_true',help='keep Python in a separate overlay under build/packages-minimal')
    ap.add_argument('--write',action='store_true',help='create new files under build/packages or build/packages-minimal')
    args=ap.parse_args()
    summary={}
    out=ROOT/'build'/('packages-minimal' if args.minimal else 'packages')
    if args.write:
        out.mkdir(exist_ok=True,parents=True)
        if out.resolve()!=out or out.is_symlink(): raise ValueError('unexpected package destination')
    for name,raw in packages(args.source_only,offline=args.offline,include_issuer=not args.minimal):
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
