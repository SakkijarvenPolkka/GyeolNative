"""Load the real data application with OVMF. Use --model for a local ABI test.

The launcher passes LoadImage a full device path on its own volume. It
reports each independently generated nonce and the status from StartImage.
The FAT volume is a new test directory for every boot. Only trusted images
compiled in this run enter it.
"""
from hashlib import sha256
from pathlib import Path
from random import Random
from struct import pack
from tempfile import TemporaryDirectory
import argparse
import json
import platform
import secrets
import shutil
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from boot import boot_efi
from efi_files import units, efi_pack
from freestanding import efi
from variants import cc, invoke, root


entry = """
@unsafe fn main(image:i64,system:i64)->i64 {
    let ctx=file_begin(image,system);
    if ctx==0 { return 1; }
    let boot=ptr(*i64,system+offsetof(SystemPrefix,bootServices))[0];
    let result=file_buffer(ctx,16);
    if result==0 { return 2; }
    if !start_child(ctx,boot,image,result) { return 3; }
    let nonce=ptr(*i64,result)[0];
    let status=ptr(*i64,result)[1];
    if !file_free(ctx,result) || !file_end(ctx) { return 4; }
    return report(nonce,status);
}
"""
# The launcher uses the same debug ports as the page allocator test.
qemu_report = """
@unsafe fn report(nonce:i64,status:i64)->i64 {
    for i in 0..8 {
        _=asm(x86_64,nonce>>>(i*8),0){byte 0xe6; byte 0xe9;};
    }
    for i in 0..8 {
        _=asm(x86_64,status>>>(i*8),0){byte 0xe6; byte 0xe9;};
    }
    return asm(x86_64,42,0){byte 0xe7; byte 0xf4;};
}
"""
model_report = 'fn report(nonce:i64,status:i64)->i64 { return status; }\n'


def compile_image(work, name, src):
    path=work/name
    invoke([cc,'check-many',*src,'--json','--target','uefi-x64'],work)
    invoke([cc,'build-many',*src,'--target','uefi-x64','-o',path],work)
    efi(path.read_bytes())
    return path


def launcher(work, model):
    source=work/('model.gy' if model else 'guest.gy')
    source.write_text(entry+(model_report if model else qemu_report),encoding='ascii')
    return compile_image(work,source.stem+'.efi',
                         [*units[:-1],root/'tests/efi_launcher.gy',source])


def model_driver(work, app):
    # Keep the child's machine code intact. The launcher returns its status
    # through the host ABI in this mode and never touches QEMU debug ports.
    proxy=launcher(work,True)
    assembly=['.text']
    for name,image in [('app',app),('launcher',proxy)]:
        (work/name).write_bytes(efi(image.read_bytes()))
        assembly.extend(['.p2align 4','.globl '+name,f'{name}: .incbin "{name}"'])
    assembly.append('.section .note.GNU-stack,"",@progbits\n')
    (work/'link.S').write_text('\n'.join(assembly),encoding='ascii')
    out=work/'model'
    subprocess.run(['cc','-std=c11','-O2','-Wall','-Wextra','-Werror','-DTEST_LAUNCH',
                    root/'tests/efi_files.c','link.S','-o',out],cwd=work,check=True)
    return out


def ticket(name, nonce):
    path=('\\'+name+'\0').encode('utf-16-le')
    return nonce+pack('<BBH',4,4,4+len(path))+path+pack('<BBH',127,255,4)


def wide_volume(disk, raw, start, length, high_only):
    # Reuse a physical file in the ordered index to cross the DWORD edge
    # with a small FAT volume. Only the suffix has the bytes expected at
    # the high position. A truncated offset would see zeros in the prefix.
    disk.mkdir()
    boundary=1<<32
    prefix=disk/'PREFIX.DAT'
    suffix=disk/'NEXT.DAT'
    extent=1<<24
    with prefix.open('xb') as f:
        f.seek(extent-len(raw))
        f.write(raw)
    suffix.write_bytes(raw[::-1])
    names=[prefix.name]*(boundary//extent)+[suffix.name]
    offset=boundary+start if high_only else boundary-start
    assert 0<start<length and start+length<len(raw)
    selected=(raw+raw[::-1])[len(raw)+offset-boundary:len(raw)+offset-boundary+length]
    assert len(selected)==length and sum(selected)>0
    header=pack('<5Q',boundary+len(raw),offset,length,len(names),sum(selected))
    (disk/'DATA.IDX').write_bytes(header+''.join(n+'\0' for n in names).encode('utf-16-le'))
    return len(names),offset,selected


def run(work, options):
    app=compile_image(work,'data.efi',units)
    driver=launcher(work,False)
    model=model_driver(work,app) if options.model else None
    report=dict(compiler=sha256(cc.read_bytes()).hexdigest(),
                appSha256=sha256(app.read_bytes()).hexdigest(),
                launcherSha256=sha256(driver.read_bytes()).hexdigest(),
                seed=options.seed,firmwareBoot=False,boots=[])
    if not model:
        report['ovmfSha256']=sha256((options.ovmf/'OVMF_CODE_4M.fd').read_bytes()).hexdigest()
        report['qemu']=subprocess.check_output(['qemu-system-x86_64','--version']).decode().splitlines()[0]
    rng=Random(options.seed)
    raw=rng.randbytes(rng.randrange(4096,8192))
    asset=work/'asset'
    asset.write_bytes(raw)
    part=rng.randrange(256,512)
    start=part-rng.randrange(1,part)
    length=2*part+rng.randrange(1,part)
    # In-range damage must fail. Damage in an unrequested part must not
    # affect the returned sum. Then vary layout and high-order offset bits.
    for case in ['clean','changed','outside','missing','single','cross32','above32']:
        directory=work/case
        directory.mkdir()
        disk=directory/'drive'
        chunk=len(raw) if case=='single' else part
        if case in ('cross32','above32'):
            count,offset,selected=wide_volume(disk,raw,start,length,case=='above32')
        else:
            count=efi_pack.pack(asset,disk,start,length,chunk)
            offset,selected=start,raw[start:start+length]
        name=f'{rng.getrandbits(32):08X}.EFI'
        shutil.copyfile(app,disk/name)
        nonce=secrets.token_bytes(8)
        (disk/'TASK').write_bytes(ticket(name,nonce))
        if case=='missing':
            (disk/'1.DAT').unlink()
        if case in ('changed','outside'):
            p=disk/('1.DAT' if case=='changed' else '0.DAT')
            with p.open('r+b') as f:
                first=f.read(1)[0]
                f.seek(0)
                f.write(bytes([first^1]))
        expected=(1<<63)+7 if case in ('changed','missing') else 0
        if model:
            data=invoke([model,'none'],disk,int(bool(expected))).stdout
            assert data[-8:]==pack('<Q',expected),(case,data[-8:])
            if not expected:
                assert data[:-8]==selected
        else:
            trace=directory/'status.bin'
            boot_efi(driver,directory,options.ovmf,options.share,
                     ['-smp','1','-debugcon','file:'+trace.name])
            assert trace.read_bytes()==nonce+pack('<Q',expected),(case,trace.read_bytes())
        report['boots'].append(dict(case=case,parts=count,offset=offset,length=length,
                                    nonce=nonce.hex() if not model else None,status=hex(expected)))
    report.update(passed=len(report['boots']),firmwareBoot=not options.model)
    return report


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--model',action='store_true',help='use C test doubles only')
    cli.add_argument('--ovmf',type=Path,default=Path('/usr/share/OVMF'))
    cli.add_argument('--share',type=Path,help='QEMU data directory')
    cli.add_argument('--seed',type=int,default=20270101)
    args=cli.parse_args()
    if not __debug__ or sys.platform!='linux' or platform.machine()!='x86_64':
        cli.error('run with assertions on Linux x86-64')
    if args.share:
        args.share=args.share.resolve()
    if not args.model and not shutil.which('qemu-system-x86_64'):
        cli.error('QEMU x86-64 is required to run a firmware boot')
    with TemporaryDirectory(dir=root/'build') as tmp:
        print(json.dumps(run(Path(tmp).resolve(),args)))
