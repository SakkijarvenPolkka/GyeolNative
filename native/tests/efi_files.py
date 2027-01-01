"""Test the EFI application with a C firmware model and real sparse data files."""
from pathlib import Path
from tempfile import TemporaryDirectory
from struct import pack
import hashlib
import json
import platform
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from freestanding import efi
from variants import cc, root, invoke

examples=root/'examples/device'
units=[examples/('efi-'+name+'.gy') for name in ('services','files','data')]
sys.path.insert(0, str(examples))
import efi_pack


def run(work):
    image=work/'data.efi'
    invoke([cc,'check-many',*units,'--json','--target','uefi-x64'],work)
    invoke([cc,'build-many',*units,'--target','uefi-x64','-o',image],work)
    text=efi(image.read_bytes())
    report=dict(passed=2,efiBytes=image.stat().st_size,
                textSha256=hashlib.sha256(text).hexdigest(),hostedCalls=0,firmwareBoot=False)
    if sys.platform!='linux' or platform.machine()!='x86_64':
        return report
    # As in tests/boot.py for bare-x64, link the emitted text unchanged at
    # one symbol. Only the file and boot service providers are test doubles.
    (work/'text').write_bytes(text)
    (work/'entry.S').write_text('.text\n.p2align 4\n.globl app\napp: .incbin "text"\n'
                               '.section .note.GNU-stack,"",@progbits\n')
    program=work/'trial'
    subprocess.run(['cc','-std=c11','-O2','-Wall','-Wextra','-Werror',root/'tests/efi_files.c',
                    'entry.S','-o',program],cwd=work,check=True)

    def call(expected, fault='none', folder=work):
        p=invoke([program,fault],folder,1 if expected is None else 0)
        if expected is not None:
            assert p.stdout==expected,(fault,p.stdout[:60],expected[:60])
        report['passed']+=1
        report['hostedCalls']+=1

    payload=bytes((i*83+7)%256 for i in range(997))
    src=work/'asset'
    src.write_bytes(payload)
    for step in (1,71,len(payload),1<<32):
        folder=work/f'data{step}'
        n=efi_pack.pack(src,folder,69,180,step)
        assert n==(len(payload)+step-1)//step
        assert b''.join((folder/f'{i:X}.DAT').read_bytes() for i in range(n))==payload
        call(payload[69:249],'short',folder)
    for position,length,step in [(-1,1,1),(0,-1,1),(len(payload),1,1),(0,1,0)]:
        try:
            efi_pack.pack(src,work/'invalid',position,length,step)
        except ValueError:
            report['passed']+=1
        else:
            raise AssertionError('bad range accepted')
    assert not (work/'invalid').exists()
    index=work/'DATA.IDX'

    def request(sizes,start,expected):
        items=''.join(f'p{i}\0' for i in range(len(sizes))).encode('utf-16-le')
        index.write_bytes(pack('<5Q',sum(sizes),start,len(expected),len(sizes),sum(expected))+items)
        for i,size in enumerate(sizes):
            with (work/f'p{i}').open('wb') as f:
                f.truncate(size)
        pos=0
        for i,size in enumerate(sizes):
            a=max(pos,start)
            b=min(pos+size,start+len(expected))
            if a<b:
                with (work/f'p{i}').open('r+b') as f:
                    f.seek(a-pos)
                    f.write(expected[a-start:b-start])
            pos+=size

    # Both the physical offset within one file and the logical position
    # across unequal FAT-compatible files cross the unsigned DWORD edge.
    edge=1<<32
    greatest=0
    for sizes,start,length in [([edge+300],edge+9,104),([edge+30],edge-1,19),
                              ([edge-1,0,7,100],edge-3,59),
                              ([edge//2+3,edge//2-9,6,3,30],edge-12,26),
                              ([0,9,2,88,0],4,76),([13,0],13,0),([0],0,0)]:
        expected=payload[:length]
        request(sizes,start,expected)
        call(expected)
        call(expected,'short')
        greatest=max(greatest,sum(sizes))
    report['largestLogicalBytes']=greatest
    request([3,12],1,payload[:11])
    raw=index.read_bytes()
    for fault in ('no-fs','alloc','seek','read','stall','oversize','close','negative','huge'):
        call(None,fault)
    # A changed byte must make the sample's independent sum disagree.
    with (work/'p1').open('r+b') as f:
        f.write(bytes([payload[2]^1]))
    call(None)
    request([3,12],1,payload[:11])
    for changed in (raw[:-1],raw[:-2],raw+b'\0\0',raw[:40],raw[:40]+b'\0\0'+raw[42:],
                    raw[:40]+b'/\0'+raw[42:],raw[:40]+b'.\0'+raw[42:]):
        index.write_bytes(changed)
        call(None)
    for field,value in [(0,16),(1,5),(1,1<<63),(2,1<<63),(3,(1<<63)-1),(4,0)]:
        pos=8*field
        index.write_bytes(raw[:pos]+pack('<Q',value)+raw[pos+8:])
        call(None)
    index.write_bytes(raw)
    (work/'p1').unlink()
    call(None)
    return report


if __name__=='__main__':
    if not __debug__:
        raise SystemExit('run with assertions enabled')
    with TemporaryDirectory(dir=root/'build') as d:
        print(json.dumps(run(Path(d))))
