"""Rebuild from an extracted archive. Execute only the locally produced host image."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from urllib.parse import urljoin,urlsplit
import json,os,re,stat,subprocess,sys
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'bootstrap'))
from package import packages,standalone,manifest,canonical,sha,source_files
win=sys.platform=='win32'
env={'PATH':''}
if win: env.update({k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ})
version=canonical()['version']
cc='gyeol.exe' if win else 'gyeol-linux-x64'
suffix='.exe' if win else ''
passed=0

def check(ok):
    global passed
    if not ok: raise AssertionError('package check %d'%(passed+1))
    passed+=1

def missing_links(names):
    # Resolve links independently in each actual ZIP, including its generated README.
    missing=[]
    for name,raw in names.items():
        if not name.endswith('.md'): continue
        for href in re.findall(r'\]\(([^()\s]+)\)',raw.decode('utf8')):
            if urlsplit(href).scheme or href.startswith('#'): continue
            if urlsplit(urljoin(name,href)).path not in names: missing.append((name,href))
    return missing

def extract(data,name,out):
    names={}
    label=name[:-4]
    with ZipFile(BytesIO(data)) as z:
        check(z.testzip() is None)
        for info in z.infolist():
            path=info.filename
            if not path.startswith(label+'/'): raise ValueError(path)
            rel=path[len(label)+1:]
            if rel in names or any(v in ('','.','..') for v in rel.split('/')) or ':' in rel or '\\' in rel:
                raise ValueError(path)
            mode=info.external_attr>>16
            if not stat.S_ISREG(mode) or bool(mode&0o111)!=(rel.endswith('-linux-x64')):
                raise ValueError('invalid entry mode')
            names[rel]=z.read(info)
    check(names.pop('SHA256SUMS')==manifest(names))
    meta=json.loads(names['RELEASE.json'])
    check(meta['version']==version and meta['license']=='MIT')
    missing=missing_links(names)
    if missing: raise AssertionError(('broken archive links',missing))
    files=allfiles if meta['edition']=='src' else standalone(allfiles,version)
    if meta['edition']!='src': check(not any(k.endswith(('.py','.gyt')) for k in names))
    check(meta['sourceManifestSHA256']==sha(manifest(files)) and meta['sourceCount']==len(files))
    check({k:names[k] for k in files}==files)
    check(set(names)==set(files)|{'README.md','RELEASE.json'}|set(meta['binaries']))
    check(all(sha(names[k])==v for k,v in meta['binaries'].items()))
    if out:
        for k,v in names.items():
            dst=out/k
            dst.parent.mkdir(parents=True,exist_ok=True)
            mode=0o755 if k.endswith('-linux-x64') else 0o644
            fd=os.open(dst,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,'O_BINARY',0),mode)
            with os.fdopen(fd,'wb') as f: f.write(v)
    return meta

def run(work,*cmd):
    p=subprocess.run(cmd,cwd=work,env=env,input=b'',capture_output=True,timeout=120)
    if p.returncode or p.stderr: raise RuntimeError((p.returncode,p.stdout[-500:],p.stderr[-500:]))
    return p.stdout

def smoke(work):
    host=work/'build'/cc
    check(host.read_bytes()==(root/'build'/cc).read_bytes())
    check(run(work,host,'--version').decode().strip()==version)
    if win:
        check(not (work/'platform/windows-x64.gyl').exists())
        check((work/'build/gyeol-history.exe').read_bytes()==(root/'build/gyeol-history.exe').read_bytes())
    units=['examples/checkout.gy','examples/prices.gy']
    data=json.loads(run(work,host,'query',*units,'--function','@prices.net'))
    check(data['symbol']['name']=='net' and [r['name'] for r in data['callers']]==['main'])
    decl=run(work,host,'extract',*units,'--function','@prices.net')
    check(decl==(work/units[1]).read_bytes().split(b'\n',1)[1].rstrip())
    program=work/'build'/('tiny'+suffix)
    check(json.loads(run(work,host,'build','examples/compact.gy','-o',program))=={'ok':True})
    check(run(work,program,'100').strip()==b'4950')
    for n in (1,2):
        dest=work/'build'/('rebuilt'+str(n)+suffix)
        check(json.loads(run(work,host,'rebuild','-o',dest))=={'ok':True})
        check(host.read_bytes()==dest.read_bytes())
        host=dest

# A missing development source keeps its fragment. A local example stays offline.
guide='native/docs/test.md'
fixture={guide:b'[api](../tests/probe.py#entry) [example](../examples/probe.gy)',
         'native/tests/probe.py':b'', 'native/examples/probe.gy':b''}
check(missing_links({guide:b'[missing\nsource](../missing.gy)'})==[(guide,'../missing.gy')])
packed=standalone(fixture,version)
check(packed[guide].decode()==f'[api](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v{version}/native/tests/probe.py#entry) [example](../examples/probe.gy)')
check(b'github.com' not in fixture[guide] and 'native/tests/probe.py' not in packed)

allfiles=source_files()
archives=dict(packages())
check(len(archives)==3)
check(dict(packages())==archives)
check(next(iter(packages(True)))==next(iter(archives.items())))
with TemporaryDirectory(prefix='zip-roundtrip-',dir=root/'build') as tmp:
    folder=Path(tmp)
    for name,data in archives.items():
        local=name.endswith('-win64.zip' if win else '-linux-x64.zip')
        source=name.endswith('-src.zip')
        target=folder/name[:-4] if local or source else None
        meta=extract(data,name,target)
        if source:
            check(not meta['binaries'] and not (target/'native'/'build').exists())
            work=target/'native'
            (work/'build').mkdir()
            path=work/'build'/cc
            small=work/('native-seed'+suffix)
            check(json.loads(run(work,root/'build'/cc,'rebuild-seed','-o',small))['ok'])
            stage=work/('stage'+suffix)
            check(json.loads(run(work,small,'rebuild','-o',stage))['ok'])
            check(json.loads(run(work,stage,'rebuild','-o',path))['ok'])
            if win: check(json.loads(run(work,path,'rebuild-history','-o','build/gyeol-history.exe'))['ok'])
            smoke(work)
        if local:
            work=target/'native'
            seed=work/'build'/('gyeol-seed.exe' if win else 'gyeol-seed-linux-x64')
            repeat=work/('seed-copy'+suffix)
            check(json.loads(run(work,seed,'rebuild-seed','-o',repeat))['ok'])
            check(seed.read_bytes()==repeat.read_bytes())
            stage=work/('stage'+suffix)
            final=work/('final'+suffix)
            check(json.loads(run(work,seed,'rebuild','-o',stage))['ok'])
            check(json.loads(run(work,stage,'rebuild','-o',final))['ok'])
            check(final.read_bytes()==(work/'build'/cc).read_bytes())
            smoke(work)
print(json.dumps(dict(passed=passed,host=sys.platform,emptyPath=True,archiveSHA256={k:sha(v) for k,v in archives.items()})))
