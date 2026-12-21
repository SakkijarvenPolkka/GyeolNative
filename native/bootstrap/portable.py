"""Verify two targets and both standalone seeds using the installed Gyeol compiler."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse,json,os,subprocess,sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'bootstrap'))
from catalog import validate

def pair():
    if not __debug__: raise RuntimeError('verification requires assertions')
    validate()
    win=sys.platform=='win32'
    if not win and sys.platform!='linux': raise RuntimeError('unsupported bootstrap host')
    name='gyeol.exe' if win else 'gyeol-linux-x64'
    host=ROOT/'build'/name
    env={'PATH':''}
    if win: env.update({k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ})
    with TemporaryDirectory(prefix='portable-',dir=ROOT/'build') as folder:
        products={}
        def make(compiler,verb,filename,target=None):
            out=Path(folder)/filename
            tail=['--target',target] if target else []
            p=subprocess.run([compiler,verb,'-o',out,*tail],
                             cwd=ROOT,env=env,input=b'',capture_output=True,timeout=120)
            if p.returncode or p.stderr or json.loads(p.stdout)!={'ok':True}:
                raise RuntimeError((verb,target,p.returncode,p.stdout[:256],p.stderr[:256]))
            return out
        stage=make(host,'rebuild-seed','first-seed.exe' if win else 'first-seed')
        for target,filename,seed in [('windows-x64','gyeol.exe','gyeol-seed.exe'),
                                     ('linux-x64','gyeol-linux-x64','gyeol-seed-linux-x64')]:
            products[filename]=make(host,'rebuild',filename,target).read_bytes()
            products[seed]=make(stage,'rebuild-seed',seed,target).read_bytes()
        local=Path(folder)/('gyeol-seed.exe' if win else 'gyeol-seed-linux-x64')
        again=make(local,'rebuild-seed','again.exe' if win else 'again')
        if local.read_bytes()!=again.read_bytes(): raise ValueError('unstable seed')
        products['gyeol-history.exe']=make(host,'rebuild-history','gyeol-history.exe').read_bytes()
    if products[name]!=host.read_bytes(): raise ValueError('portable image does not match the native rebuild')
    return products

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--write',action='store_true',help='save verified artifacts under build/portable')
    args=ap.parse_args()
    products=pair()
    if args.write:
        out=ROOT/'build'/'portable'
        out.mkdir(exist_ok=True)
        if out.is_symlink() or out.resolve()!=out: raise ValueError('unexpected output directory')
        for name,raw in products.items():
            dest=out/name
            if dest.exists():
                if dest.is_symlink() or not dest.is_file() or dest.read_bytes()!=raw:
                    raise FileExistsError('choose a clean tree for different compiler products')
            else:
                mode=0o755 if name.endswith('-linux-x64') else 0o644
                fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_BINARY',0),mode)
                with os.fdopen(fd,'wb') as f: f.write(raw)
    print(json.dumps(dict(host=sys.platform,portable={k:sha256(v).hexdigest() for k,v in products.items()},
                          localMatch=True,bytes={k:len(v) for k,v in products.items()})))

if __name__=='__main__': main()
