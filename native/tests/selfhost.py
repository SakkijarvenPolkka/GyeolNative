"""Rebuild with only one seed and text inputs. Prove source sensitivity on both hosts."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json,os,subprocess,sys

root=Path(__file__).resolve().parents[1]
win=sys.platform=='win32'
here,there=('windows-x64','linux-x64') if win else ('linux-x64','windows-x64')
name='gyeol.exe' if win else 'gyeol-linux-x64'
suffix='.exe' if win else ''
seed=root/'build'/name
units=['platform/sources.txt','host/history.gya','seed/sources.txt']
units.extend((root/'seed/sources.txt').read_text('ascii').splitlines())
for group in ('sources','inputs'):
    units.extend((root/'platform'/(group+'.txt')).read_text('ascii').splitlines())
units=list(dict.fromkeys(units))
passed=0
env={'PATH':''}
if win: env.update({k:os.environ[k] for k in ('SystemRoot','windir')})
def check(value,detail):
    global passed
    if not value: raise AssertionError(detail)
    passed+=1
def run(*args,code=0):
    r=subprocess.run(args,cwd=w,env=env,input=b'',capture_output=True,timeout=120)
    if r.returncode!=code or r.stderr: raise RuntimeError((args,r.returncode,r.stdout[:160],r.stderr[:160]))
    return r.stdout.strip()
def build(cc,out,target=None,code=None):
    tail=['--target',target] if target else []
    reply=json.loads(run(cc,'rebuild','-o',out,*tail,code=int(code is not None)))
    if code:
        check(reply.get('code')==code and not out.exists(),(out,code,reply))
    else:
        check(reply=={'ok':True} and out.is_file(),(out,reply))
def copy_text():
    for unit in units:
        path=w/unit
        path.parent.mkdir(parents=True,exist_ok=True)
        raw=(root/unit).read_bytes()
        if not unit.endswith(('.gy','.gya','.txt')) or b'\0' in raw:
            raise ValueError(unit)
        raw.decode('utf8')
        path.write_bytes(raw)
def digest(path): return sha256(path.read_bytes()).hexdigest()
with TemporaryDirectory(dir=root/'build',prefix='native-seed-') as tmp:
    w=Path(tmp)
    copy_text()
    check(len(list(p for p in w.rglob('*') if p.is_file()))==len(set(units)),units)
    cc=w/name
    cc.write_bytes(seed.read_bytes())
    if not win: cc.chmod(0o755)
    version=run(cc,'--version')
    check(version==json.loads((root/'docs/language.json').read_bytes())['version'].encode('ascii'),version)
    expected=digest(cc)
    for gen in (1,2,3):
        out=w/('native-'+str(gen)+suffix)
        build(cc,out,here if gen==2 else None)
        check(digest(out)==expected,gen)
        cc=out
    other=w/('cross.elf' if win else 'cross.exe')
    build(cc,other,there)
    cross=digest(other)
    check(other.read_bytes().startswith(b'\x7fELF' if win else b'MZ'),there)
    # Only modify copied source. The extra instruction is overwritten before use.
    # It shifts real branches, symbols, runtime gates, entry code and PE unwind data.
    own=w/'host'/('windows.gya' if win else 'linux.gya')
    remote=w/'host'/('linux.gya' if win else 'windows.gya')
    original=own.read_bytes()
    foreign=remote.read_bytes()
    marker=b'  lea r15 rsp -524288\n' if win else b'  mov rbx rsp\n'
    check(marker in original and version in original and version in foreign,marker)
    changed=original.replace(marker,b'  imm rax 17\n'+marker,1).replace(version,version[:-3]+b'mut')
    own.write_bytes(changed)
    first=w/('new'+suffix)
    second=w/('again'+suffix)
    build(cc,first)
    check(digest(first)!=expected and run(first,'--version')==version[:-3]+b'mut','mutated host')
    build(first,second)
    check(digest(first)==digest(second),'modified generation')
    sample=w/'sample.gir'
    sample.write_bytes(b'gir1\nfn 0 i64\nbb 0 0\nimm i64 1 42\nret i64 1\nend\n')
    app=w/('answer'+suffix)
    check(json.loads(run(second,'dev','build',sample,'-o',app))=={'ok': True, 'certified': False, 'mode': 'development'} and run(app)==b'42','changed host compiled program')
    own.write_bytes(original)
    remote.write_bytes(foreign.replace(version,version[:-3]+b'elf'))
    restored=w/('restored'+suffix)
    build(second,restored)
    check(digest(restored)==expected,'host from restored source')
    changed_foreign=w/('altered.elf' if win else 'altered.exe')
    build(restored,changed_foreign,there)
    check(digest(changed_foreign)!=cross and version[:-3]+b'elf' in changed_foreign.read_bytes(),there)
    remote.write_bytes(foreign)
    same=w/('identical.elf' if win else 'identical.exe')
    build(restored,same,there)
    check(digest(same)==cross,'cross reproduction')
    bad=w/('invalid'+suffix)
    for broken in [original.replace(marker,b'  jmp unknown_target\n'+marker,1),
                   original.replace(marker,b'label entry\n'+marker,1)]:
        own.write_bytes(broken)
        build(cc,bad,code='S508')
    own.write_bytes(original)
    abi=w/'platform/abi.gy'
    data=abi.read_bytes()
    abi.write_bytes(data+b'\n')
    build(cc,bad,code='S507')
    abi.write_bytes(data)
    # Both program profiles come from named instructions. An unknown
    # mnemonic, an unresolved reference and a legacy directive all fail.
    table=w/'host/program.gya'
    raw=table.read_bytes()
    # Rebuild with a longer hint in the shared table. The driver's JSON
    # must still end at the intended byte without a separate size edit.
    old_hint=b'Put each rangeN: LOW HIGH in @spec before result, using ordered signed i64 bounds.'
    new_hint=b'Check the ordering of every declared pair of signed i64 endpoints.'
    check(raw.count(old_hint)==1,'shared hint')
    table.write_bytes(raw.replace(old_hint,new_hint))
    custom=w/('diagnostic'+suffix)
    build(cc,custom)
    sample=w/'hint.gy'
    sample.write_bytes(b'@spec { range0:2 1 result:x0} @machine_contract {target:x86_64 } fn f(x:i64)->i64{return x;}')
    problem=json.loads(run(custom,'dev','check',sample,'--json',code=1))
    check(problem['code']=='S353' and new_hint.decode() in problem['hint'],problem)
    table.write_bytes(raw)
    for damaged in (raw.replace(b'frame entry ',b'badop entry ',1),
                    raw.replace(b'  imm ',b'  jmp missing_label\n  imm ',1),
                    raw.replace(b'\ndata\n',b'\nop 2 48f7d8\ndata\n')):
        check(damaged!=raw,'program fixture')
        table.write_bytes(damaged)
        build(cc,bad,code='S508')
    table.write_bytes(raw)
    # Neither the seed compiler nor the checkpoint tool needs a Python host.
    def tool(compiler,verb,out,*more):
        reply=json.loads(run(compiler,verb,'-o',out,*more))
        check(reply=={'ok':True} and out.is_file(),(verb,reply))
    native=w/('stage-zero'+suffix)
    tool(cc,'rebuild-seed',native)
    small=w/('native-seed'+suffix)
    tool(native,'rebuild-seed',small)
    small2=w/('seed-repeat'+suffix)
    tool(small,'rebuild-seed',small2)
    check(small.read_bytes()==small2.read_bytes(),'seed fixed point')
    foreign_seed=w/('foreign-seed.elf' if win else 'foreign-seed.exe')
    tool(small,'rebuild-seed',foreign_seed,'--target',there)
    stack=w/('stack'+suffix)
    build(small,stack)
    fast=w/('optimized'+suffix)
    build(stack,fast)
    check(digest(fast)==expected,'native stack compiler')
    history=w/'history.exe'
    tool(cc,'rebuild-history',history)
    check(history.read_bytes()[:2]==b'MZ','checkpoint target')
    path=w/'host/history.gya'
    source=path.read_bytes()
    path.write_bytes(source+b'\ninvalid\n')
    failed=w/'bad-history.exe'
    reply=json.loads(run(cc,'rebuild-history','-o',failed,code=1))
    check(reply['code']=='S508' and not failed.exists(),reply)
    path.write_bytes(source)
    # A seed reads the next compiler's list instead of carrying its filenames.
    # Exercise more entries than the original 4 KiB argv workspace could hold.
    manifest=w/'platform/sources.txt'
    listing=manifest.read_bytes()
    before=w/'src/kernel_alloc.gy'
    renamed=w/'src/renamed-generic.gy'
    renamed.write_bytes(before.read_bytes())
    before.unlink()
    moved=listing.replace(b'src/kernel_alloc.gy',b'src/renamed-generic.gy')
    extra=[f'src/part_{i}.gy' for i in range(513)]
    for name in extra: (w/name).write_bytes(b'// manifest test\n')
    new_names=moved.rstrip(b'\n')+b'\n'+'\n'.join(extra).encode('ascii')
    manifest.write_bytes(new_names.replace(b'\n',b'\r\n'))
    shifted=w/('relocated'+suffix)
    build(cc,shifted)
    check(digest(shifted)==expected,'rename or comment-only units changed code')
    last=w/extra[-1]
    last.write_bytes(b'fn newly_listed()->i64{return 19;}\n')
    modified=w/('added'+suffix)
    build(shifted,modified)
    check(digest(modified)!=expected,'new function ignored')
    again=w/('added-again'+suffix)
    build(modified,again)
    check(digest(again)==digest(modified),'new function is not reproducible')
    last.write_bytes(b'fn newly_listed()->i64{return false;}\n')
    build(shifted,bad,code='S305')
    for invalid in (b'../outside.gy',b'src/../outside.gy',b'src/x\x00.gy',b'src/sub\\x.gy',
                    b'src/.gy',b'src/=',b'src/short.gy\r',b'src/x.gy extra'):
        manifest.write_bytes(moved.rstrip(b'\n')+b'\n'+invalid)
        build(cc,bad,code='S507')
    before.write_bytes(renamed.read_bytes())
    manifest.write_bytes(listing)
    # A compiler refusing to overwrite a source path must not truncate it.
    sentinel=w/('sentinel'+suffix)
    sentinel.write_bytes(b'preserve')
    refusal=json.loads(run(cc,'rebuild','-o',sentinel,code=1))
    check(not refusal['ok'] and sentinel.read_bytes()==b'preserve',refusal)
    print(json.dumps(dict(passed=passed,host=here,emptyPath=True,inputs=len(units),
    nativeGenerations=3,changedGenerations=2,seedSHA256=digest(small),foreignSeedSHA256=digest(foreign_seed),historySHA256=digest(history),hostSHA256=expected,crossSHA256=cross)))
