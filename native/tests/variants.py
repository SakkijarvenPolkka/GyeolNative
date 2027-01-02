"""Build independent, otherwise identical native compiler profiles offline."""
from pathlib import Path
from subprocess import run
from shutil import copyfile
import os, sys, json
from hashlib import sha256

root=Path(__file__).resolve().parents[1]
win=sys.platform=='win32'
cc=root/'build'/('gyeol.exe' if win else 'gyeol-linux-x64')
suffix='.exe' if win else '.elf'
host='windows-x64' if win else 'linux-x64'
prologue=bytes.fromhex('535657415441554156554881ec200400004889cb4889d64c89c74d89cc')
epilogue=bytes.fromhex('4881c4200400005d415e415d415c5f5e5bc3')
profiles=('abi','inline','resident')

def dev_command(compiler, verb, *args):
    """Build argv for development tests that also query compiler metadata."""
    if verb in ('check', 'check-many', 'build', 'build-many', 'proof', 'object',
                'header', 'run', 'run-text', 'test'):
        return [compiler, 'dev', verb, *args]
    return [compiler, verb, *args]


def dev_success(**extra):
    """Expected fields of the full development reply. No stdout transformation."""
    return dict(ok=True, certified=False, mode='development', **extra)


def invoke(cmd,work,code=0,*,timeout=45,raw=b''):
    env={'PATH':''}
    if win: env.update({k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ})
    p=run(cmd,cwd=work,input=raw,capture_output=True,timeout=timeout,env=env)
    allowed=(0,1) if code is None else (code,)
    assert p.returncode in allowed,(cmd,code,p.returncode,p.stdout[:300],p.stderr[:300])
    if code!=2: assert not p.stderr,(cmd,p.stderr[:300])
    return p

def compiler_inputs():
    names=(root/'platform/sources.txt').read_text('ascii').splitlines()
    names.extend((root/'platform/inputs.txt').read_text('ascii').splitlines())
    names.append('platform/sources.txt')
    return names

def copy_compiler(work):
    for name in compiler_inputs():
        out=work/name
        out.parent.mkdir(parents=True,exist_ok=True)
        copyfile(root/name,out)

def variants(work):
    copy_compiler(work)
    source=work/'src/kernel_inline.gy'
    original=source.read_bytes()
    policy=b'fn kernel_policy()->i64 { return 2; }'
    assert original.count(policy)==1
    built={}
    for n,label in enumerate(profiles):
        source.write_bytes(original.replace(policy,policy.replace(b'return 2;',('return %d;'%n).encode())))
        out=work/('compiler-'+label+suffix)
        assert json.loads(invoke([cc,'rebuild','-o',out],work).stdout)=={'ok':True}
        built[label]=out
    assert len({sha256(p.read_bytes()).digest() for p in built.values()})==len(profiles)
    assert built['resident'].read_bytes()==cc.read_bytes()
    return built

def inspect_loop(path,ops):
    """Collect direct evidence only inside the generated main function."""
    data=path.read_bytes()
    begin=data.index(prologue)
    end=data.index(epilogue,begin)+len(epilogue)
    wrapper=data.index(prologue,end)
    leaf=data.index(ops+b'\xc3',wrapper)
    assert data[leaf-len(epilogue):leaf]==epilogue
    assert data[wrapper:leaf].count(prologue)==1
    hot=data[begin:end]
    def refs(op,to):
        return [j for j in range(begin,end-len(op)-3) if data.startswith(op,j)
                and j+len(op)+4+int.from_bytes(data[j+len(op):j+len(op)+4],'little',signed=True)==to]
    calls=refs(b'\xe8',wrapper)
    loop=None
    for at in range(begin,end-5):
        if not data.startswith(b'\x0f\x8c',at): continue
        back=at+6+int.from_bytes(data[at+2:at+6],'little',signed=True)
        if begin<=back<at and (ops in data[back:at] or any(back<=c<at for c in calls)):
            loop=data[back:at+6]
    return dict(leafBytes=len(ops)+1,leafOffset=leaf,wrapperBytes=leaf-wrapper,mainBytes=len(hot),
                imageBytes=len(data),mainOps=hot.count(ops),calls=len(calls),
                loopBytes=len(loop) if loop else None,loopHex=loop.hex() if loop else None)

def release_executable(path):
    """Let Windows release an exited image. Never change its ACL or attributes."""
    from time import sleep
    for delay in (0.01,0.02,0.04,0.08,0.16,0.32,0.64):
        try:
            path.unlink()
            return
        except PermissionError as exc:
            if not win or exc.winerror not in (5,32): raise
            sleep(delay)
    path.unlink()

def policies(work, profiles):
    """Rebuild each requested compiler with explicit, verified switches."""
    originals={name:(root/name).read_bytes() for name in compiler_inputs()}
    trees={}
    for label,switches in profiles.items():
        assert label.isidentifier() and len(set(switches))==len(switches)
        folder=work/label
        folder.mkdir()
        remaining=set(switches)
        for name,data in originals.items():
            out=folder/name
            out.parent.mkdir(exist_ok=True)
            for switch in switches:
                assert switch.isidentifier()
                signature=('fn '+switch+'_policy()->bool { return true; }').encode()
                if switch=='resident': signature=b'fn kernel_policy()->i64 { return 2; }'
                if signature not in data: continue
                assert data.count(signature)==1
                data=data.replace(signature,signature.replace(b'true',b'false').replace(b'return 2;',b'return 1;'))
                remaining.remove(switch)
            out.write_bytes(data)
        assert not remaining,remaining
        exe=folder/('compiler'+suffix)
        assert json.loads(invoke([cc,'rebuild','-o',exe],folder).stdout)=={'ok':True}
        if not switches: assert exe.read_bytes()==cc.read_bytes()
        trees[label]=exe
    return trees

class ModuleBuilder:
    """Exercise every artifact from one source in a fresh output slot."""
    def __init__(self,work,check):
        self.work=work
        self.check=check
        self.serial=0

    def __call__(self,src,verb='build',err='',target=None,*,compiler=cc,historical=False):
        work,check=self.work,self.check
        self.serial+=1
        gy=work/'unit.gy'
        gy.write_bytes(src.encode())
        out=work/(str(self.serial)+(suffix if verb=='build' else '.out'))
        cmd=[compiler,*([] if historical else ['dev']),verb,gy]+(['--json'] if verb=='check' else ['-o',out])
        if target: cmd+=['--target',target]
        info=json.loads(invoke(cmd,work,int(bool(err))).stdout)
        if err:
            check(info.get('code')==err and not out.exists(),(verb,err,info,src[:240]))
            return info
        check(info==({'ok':True} if historical else dev_success()),info)
        if verb=='check': return info
        check(out.is_file(),cmd)
        if verb=='build': return out
        if verb=='proof': return json.loads(out.read_bytes())
        return out.read_bytes()
