"""Compare the hosted endian module with Python's byte conversion primitives."""
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import cc,host,invoke,root,suffix

library=root/'stdlib/endian.gy'
example=root/'examples/endian.gy'
minimum=-(1<<63)
maximum=(1<<63)-1

# Keep bytes outside the inner view readable in the owner. Echo the full
# owner to detect writes, including writes outside the selected range.
probe="""import endian;
fn show(r:Result)->unit {
    if is_ok(r) { print(value_or(r,0)); } else { print(error_or(r,"")); }
}
fn main(length:i64, offset:i64, width:i64, value:i64)->unit {
    let data = stdin_bytes();
    let inner = byte_slice(data,1,array_len(data)-1);
    let view:[]u8 = byte_slice(inner,0,length);
    show(endian.byteswap(value,width));
    show(endian.read_unaligned(view,offset,width,false));
    show(endian.read_unaligned(view,offset,width,true));
    write_bytes(data);
}
"""

def expected(view,offset,width,value):
    if width not in (1,2,4,8): return ['width']*3
    low=value.to_bytes(8,'little',signed=True)[:width]
    swap=int.from_bytes(low,'big',signed=width==8)
    if offset<0 or offset+width>len(view): return [str(swap),'bounds','bounds']
    field=view[offset:offset+width]
    return [str(swap)]+[str(int.from_bytes(field,order,signed=width==8))
                        for order in ('little','big')]

def observe(exe,data,length,offset,width,value):
    args=[exe,str(length),str(offset),str(width),str(value)]
    *lines,echo=invoke(args,work,raw=data).stdout.split(b'\n',3)
    assert len(lines)==3 and echo==data,(args,echo,data)
    return [x.rstrip(b'\r').decode('ascii') for x in lines]

def build(name,source,lib=library,target=host):
    exe=work/(name+suffix)
    invoke([cc,'dev','check-many',source,lib,'--json','--target',target],work)
    invoke([cc,'dev','build-many','-o',exe,source,lib,'--target',target],work)
    return exe

with TemporaryDirectory(prefix='endian-',dir=root/'build') as folder:
    work=Path(folder)
    for target in ('linux-x64','windows-x64'):
        exe=build(target,example,target=target)
        if target==host: assert invoke([exe],work).stdout.strip()==b'42'
        else: assert exe.read_bytes().startswith(b'MZ' if target=='windows-x64' else b'\x7fELF')
    source=work/'probe.gy'
    source.write_bytes(probe.encode())
    program=build('probe',source)
    rng=Random(46)
    cases=[]
    for width in (1,2,4,8):
        for offset in range(8):
            # Exact fit, then truncate the same view by one byte.
            payload=bytes(rng.randrange(256) for _ in range(16))
            value=rng.randint(minimum,maximum)
            for length in (offset+width,offset+width-1):
                cases.append((payload,length,offset,width,value))
        for value in (minimum,maximum,-1,0,1,0x123456789abcdef):
            payload=value.to_bytes(8,'big',signed=True)
            cases.append((payload,8,0,width,value))
            cases.append((payload[::-1],8,0,width,value))
        for offset in (minimum,-1,0,1,8,maximum):
            for length in (0,8):
                cases.append((bytes(range(8)),length,offset,width,-2))
    for width in (minimum,-1,0,3,5,6,7,9,maximum):
        for offset in (0,maximum):
            cases.append((bytes(range(16)),16,offset,width,maximum))
    for case in cases:
        payload,length,offset,width,value=case
        data=b'\xaa'+payload+b'\xbb'
        actual=observe(program,data,length,offset,width,value)
        want=expected(payload[:length],offset,width,value)
        assert actual==want,(case,actual,want)

    # Compile wrong implementations and require a concrete disagreement.
    original=library.read_text('utf8')
    bad=work/'wrong.gy'
    witness=bytes.fromhex('aa1234bb')
    want=expected(witness[1:3],0,2,0x1234)
    assert want==['13330','13330','4660']
    for name,old,new,index in [('identity','return Ok(bits);','return Ok(value);',0),
                                ('order','if big_endian','if !big_endian',1)]:
        bad.write_bytes(original.replace(old,new,1).encode())
        wrong=observe(build(name,source,bad),witness,2,0,2,0x1234)
        assert wrong[index]=='4660' and wrong[index]!=want[index],(name,wrong,want)

    # A bare integer cannot stand in for a bounded view. Check the exact
    # half-open UTF-8 location and that failed builds publish nothing.
    invalid=probe.replace('read_unaligned(view,','read_unaligned(123,',1)
    raw=('// 잘못된 입력\n'+invalid).encode()
    source.write_bytes(raw)
    lo=raw.index(b'123')
    dest=work/('invalid'+suffix)
    for args in (['check-many',source,library,'--json'],['build-many','-o',dest,source,library]):
        err=json.loads(invoke([cc,'dev',*args],work,1).stdout)
        assert err['code']=='S305' and err['expected']=='[]u8' and err['actual']=='i64',err
        assert err['fileIndex']==1 and err['span']==dict(start=lo,end=lo+3),err
        assert not dest.exists()

    # This source library defines no contracted exports.
    dest=work/'invalid-export'
    for target in ('linux-x64','windows-x64'):
        for verb in ('check','object','header','proof'):
            args=['check','--export',library,'--json'] if verb=='check' else [verb,library,'-o',dest]
            err=json.loads(invoke([cc,'dev',*args,'--target',target],work,1).stdout)
            assert err['code']=='S350' and not dest.exists(),err
    print(json.dumps(dict(host=host,passed=len(cases)+14,oracleCases=len(cases),
                          counterexamples=2,rejectedExports=8)))
