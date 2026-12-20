"""Offline first-stage assembler. No third-party dependencies."""
from pathlib import Path
from hashlib import sha256
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/'bootstrap'),str(ROOT/'win64'),str(ROOT/'linux64'),str(ROOT/'driver')]

def save(name,raw):
    out=ROOT/'build'/name
    out.parent.mkdir(exist_ok=True)
    if out.exists() and out.read_bytes()==raw: pass
    else:
        if name=='gyeol-linux-x64' and sys.platform=='linux':
            import os
            fd=os.open(out,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o755)
            with os.fdopen(fd,'wb') as f: f.write(raw)
        else:
            with out.open('xb') as f: f.write(raw)
    print(name,len(raw),sha256(raw).hexdigest())

def linux():
    from compiler import compiler_image
    raw=compiler_image()
    if sys.platform!='linux':
        # Cross-built executable used to check the first stage on Windows.
        save('gyeol-linux-x64',raw)
        return
    from tempfile import TemporaryDirectory
    from subprocess import run,PIPE
    import os
    (ROOT/'build').mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='seed-',dir=ROOT/'build') as tmp:
        stage=Path(tmp)/'seed'
        with os.fdopen(os.open(stage,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o755),'wb') as f:
            f.write(raw)
        print('linux stack seed',len(raw),sha256(raw).hexdigest(),flush=True)
        for i in (1,2):
            out=stage.with_name('generation-'+str(i))
            p=run([stage,'rebuild','-o',out],cwd=ROOT,env={'PATH':''},stdout=PIPE,stderr=PIPE,timeout=60)
            if p.returncode or p.stderr or p.stdout.strip()!=b'{"ok":true}':
                raise RuntimeError((i,p.returncode,p.stdout[:512],p.stderr[:512]))
            if i==2 and stage.read_bytes()!=out.read_bytes():
                raise RuntimeError('native generations differ')
            stage=out
            print('linux native',i,sha256(out.read_bytes()).hexdigest(),flush=True)
        save('gyeol-linux-x64',stage.read_bytes())

def bootstrap():
    # The initial stack-code compiler is a different implementation. Recompile
    # the same units twice with fresh native programs and byte-compare.
    from tempfile import TemporaryDirectory
    from subprocess import run,PIPE
    from platform13 import platform
    from seed import initial
    from history_cli import history_image
    import os
    lib=platform()
    path=ROOT/'platform'/'windows-x64.gyl'
    if not path.exists():
        with path.open('xb') as f: f.write(lib)
    if path.read_bytes()!=lib:
        raise ValueError('Use a clean build tree for a changed platform object')
    print(path.name,len(lib),sha256(lib).hexdigest())
    save('gyeol-history.exe',history_image())
    system=os.environ['SystemRoot']
    env={'SystemRoot':system,'windir':system,'PATH':str(Path(system)/'System32')}
    with TemporaryDirectory(prefix='seed-',dir=ROOT/'build') as folder:
        base=Path(folder)
        stage=base/'first.exe'
        raw=initial(lib)
        print('stack seed',len(raw),sha256(raw).hexdigest())
        with stage.open('xb') as f: f.write(raw)
        for i in (1,2):
            out=base/f'generation-{i}.exe'
            p=run([stage,'rebuild','-o',out],cwd=ROOT,env=env,stdout=PIPE,stderr=PIPE,timeout=60)
            if p.returncode or p.stderr or p.stdout.strip()!=b'{"ok":true}':
                raise RuntimeError((i,p.returncode,p.stdout[:512],p.stderr[:512]))
            if i==2 and stage.read_bytes()!=out.read_bytes():
                raise RuntimeError('native generations differ')
            stage=out
            print('native',i,sha256(out.read_bytes()).hexdigest())
        save('gyeol.exe',stage.read_bytes())

if __name__=='__main__':
    from catalog import validate
    validate()
    if sys.argv[1:]==['linux'] or (not sys.argv[1:] and sys.platform=='linux'):
        linux()
    elif not sys.argv[1:] or sys.argv[1:]==['all']: bootstrap()
    elif sys.argv[1:]==['history']:
        from history_cli import history_image
        save('gyeol-history.exe',history_image())
    else: raise SystemExit('Usage: assemble.py [all | history | linux]')
