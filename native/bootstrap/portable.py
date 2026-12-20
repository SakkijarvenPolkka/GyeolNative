"""Link both host compilers from the same native Gyeol compilation.

This optional packaging path can run offline on either supported host. It
takes no input binaries or object paths from the command line. The normal
host bootstrap must already have completed from the same source directory.
"""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse,json,os,subprocess,sys

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/d) for d in ('bootstrap','win64','linux64')]
from catalog import validate
from platform13 import platform,link,word
from compiler import compiler_image
from target import UNITS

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
        obj=Path(folder)/'compiler-core.exe'
        # Reuse the compiler's ordinary packed code and function table.
        # The platform placeholders are regular declarations in this pass.
        p=subprocess.run([host,'build-many','-o',obj,*UNITS,'--target','windows-x64'],
                         cwd=ROOT,env=env,input=b'',capture_output=True,timeout=60)
        if p.returncode or p.stderr or json.loads(p.stdout)!={'ok':True}:
            raise RuntimeError((p.returncode,p.stdout[:256],p.stderr[:256]))
        core=obj.read_bytes()
    if word(core,292)%12 or word(core,292)//12-10!=sum(
            sum(line.startswith(b'fn ') for line in (ROOT/f).read_bytes().splitlines()) for f in UNITS):
        raise ValueError('compiler function table mismatch')
    lib=platform()
    pe=link(lib,core)
    elf=compiler_image(core)
    products={'gyeol.exe':pe,'gyeol-linux-x64':elf,'windows-x64.gyl':lib}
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
                mode=0o755 if name=='gyeol-linux-x64' else 0o644
                fd=os.open(dest,os.O_WRONLY|os.O_CREAT|os.O_EXCL|getattr(os,'O_BINARY',0),mode)
                with os.fdopen(fd,'wb') as f: f.write(raw)
    print(json.dumps(dict(host=sys.platform,portable={k:sha256(v).hexdigest() for k,v in products.items()},
                          localMatch=True,bytes={k:len(v) for k,v in products.items()})))

if __name__=='__main__': main()
