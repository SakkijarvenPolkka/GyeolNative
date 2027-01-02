"""Validate emitted bytes, ABI adapters, scalar oracles and fail-closed contracts."""
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import json,struct,subprocess,sys
root=Path(__file__).resolve().parents[1]
win=sys.platform=='win32'
cc=root/'build'/('gyeol.exe' if win else 'gyeol-linux-x64')
target='windows-x64' if win else 'linux-x64'
other='linux-x64' if win else 'windows-x64'
leaf=bytes.fromhex('660fd9c1660fd9c2c3')
scalar=bytes.fromhex('31c029f70f43c7c3')
count=0
def invoke(*args,code=0):
    global count
    p=subprocess.run(args,cwd=work,input=b'',capture_output=True,timeout=30)
    assert p.returncode==code,(args,p.returncode,p.stdout[:256],p.stderr[:256])
    assert not p.stderr
    count+=1
    return p.stdout
def make(s,expect=None,system=target):
    src=work/'current.gy'
    src.write_text(s,encoding='utf8',newline='\n')
    out=work/('app'+str(count)+('.exe' if system=='windows-x64' else '.elf'))
    result=json.loads(invoke(cc,'dev','build',src,'-o',out,'--target',system,code=int(expect is not None)))
    if expect:
        assert result.get('code')==expect and result['column']>0 and not out.exists(),(s[:600],result,expect)
        return
    assert result=={'ok': True, 'certified': False, 'mode': 'development'} and out.exists()
    return out
def locate(path,pattern):
    data=path.read_bytes()
    i=data.index(pattern)
    assert data.count(pattern)==1
    # A direct relative CALL, not a byte string in the pool.
    calls=[j for j in range(max(0,i-512),i-4) if data[j]==232 and j+5+struct.unpack_from('<i',data,j+1)[0]==i]
    assert len(calls)==1 and data[i-18:i]==bytes.fromhex('4881c4200400005d415e415d415c5f5e5bc3')
    if data[:2]==b'MZ':
        n=struct.unpack_from('<I',data,292)[0]//12
        base=struct.unpack_from('<I',data,492)[0]
        entries=[struct.unpack_from('<III',data,base+j*12) for j in range(n)]
        assert any(end==i+3072 for begin,end,_ in entries)
        assert all(not(begin<=i+3072<end) for begin,end,_ in entries)
    else:
        assert 32768<=i<i+len(pattern)<=4096+struct.unpack_from('<Q',data,64+56+32)[0]
    return {'offset':i,'caller':calls[0],'bytes':pattern.hex(),'image':sha256(data).hexdigest()}
def example(name): return (root/'examples'/(name+'.gy')).read_text('utf8')
def checksum():
    state=42
    total=0
    for _ in range(1000000):
        state=state*48271%2147483647; a=state%65536
        state=state*48271%2147483647; b=state%65536
        state=state*48271%2147483647; c=state%65536
        total+=max(0,a-b-c)
    return total
with TemporaryDirectory(prefix='kernels-',dir=root/'build') as tmp:
    work=Path(tmp)
    source=example('damage')
    versions=[example(n) for n in ('damage','damage_asm','damage_bytes')]
    # The indexed read in main embeds a runtime-error line number. Keep
    # that source coordinate equal before asserting whole-image identity.
    lines=max(v.count('\n') for v in versions)
    versions=[v.replace('fn main','\n'*(lines-v.count('\n'))+'fn main') for v in versions]
    forms=["kernel u16x8 { return sub_sat(sub_sat(a, b), c); }","asm u16x8 {\n        psubusw xmm0, xmm1\n        psubusw xmm0, xmm2\n        ret\n    }","machine x86_64 { 66 0F D9 C1 66 0F D9 C2 C3 }"]
    simple=["kernel u32 { return sub_sat(a,b); }","asm u32 { xor eax,eax; sub edi,esi; cmovae eax,edi; ret; }","machine x86_64 { 31 C0 29 F7 0F 43 C7 C3 }"]
    stats={}
    want=checksum()
    bench=(root/'bench'/'lanes.gy').read_text('utf8')
    for system in (target,other):
        vectors=[make(s,system=system) for s in versions]
        # Emitted bytes may depend on source coordinates only on trapping paths.
        stats[system]=[locate(v,leaf) for v in vectors]
        assert len({s['image'] for s in stats[system]})==1
        singles=[make(example('sub32').replace(simple[0],form),system=system) for form in simple]
        assert len({locate(v,scalar)['image'] for v in singles})==1
        if system!=target: continue
        for v in vectors:
            assert list(map(int,invoke(v).split()))==[0,0,0,60,65534,1,5000,2]
        for v in singles:
            for a,b in [(0,0),(0,1),(1,0),(12,10),(10,30),(-1,0),(2**32,1),(-2**63,2**63-1)]:
                assert int(invoke(v,str(a),str(b)))==max(0,(a&0xffffffff)-(b&0xffffffff))
        for version in versions:
            p=make(version.split('fn main')[0]+bench)
            assert int(invoke(p,'125000'))==want
    packed=source.split('fn main')[0].replace('[i64;8]','[i64;2]')
    p=make(packed+'fn main()->unit{let r:[i64;2]=damage([-1,0],[1,1],[1,2]);print(r[0]);print(r[1]);}')
    assert list(map(int,invoke(p).split()))==[-3,0]
    p=make(source.replace(forms[0],'kernel u16x8 { return add_sat(sub_sat(a, b), sub_sat(a, c)); }').replace('max_bytes: 9','max_bytes: 64'))
    assert list(map(int,invoke(p).split()))==[0,0,19,160,65535,40001,55000,11]
    raw=versions[2]
    for old,new,expect in [
        ('max_bytes: 9','max_bytes: 8','S324'),('max_stack: 0','max_stack: -1','S323'),
        ('max_stack: 0','max_bytes: 0','S323'),('max_bytes','max_bytez','S323'),
        ('target: x86_64','target: arm64','S324'),('D9 C1','D9 C7','S321'),
        ('D9 C1','D9 C4','S321'),('D9 C1','D9 01','S322'),('66 0F','FF 0F','S322'),
        ('D9 C1','D9 f','S322'),('C2 C3','C2','S322'),('C2 C3','C2 C3 C3','S322'),
        ('C2 C3','C2 0F 05 C3','S322'),('c:[i64;8]','c:[i64;7]','S320')]:
        assert old in raw
        make(raw.replace(old,new),expect)
    for old,new,expect in [('xmm1','xmm4','S321'),('xmm2','xmm6','S321'),('psubusw','padd','S322')]:
        make(versions[1].replace(old,new),expect)
    # Declaration validation now precedes main. Keep a separate type
    # error at a call to a well-formed kernel.
    make(raw.split('fn main')[0]+'fn main()->unit{let x=damage([1],[2],[3]);}', 'S305')
    make(raw.split('fn main')[0].replace('c:[i64;8]','c:[i64;7]')+'fn main()->i64{return 0;}','S320')
    make('@machine_contract { max_bytes: 4 } fn main()->i64 {return 1;}','S324')
    make(example('sub32').replace('max_bytes: 8','require_simd:true'),'S324')
    make(example('sub32').replace(simple[0],'machine x86_64 { 0F 43 C7 C3 }'),'S321')
    make(example('sub32').replace(simple[0],'machine x86_64 { C3 }'),'S321')
    print(json.dumps(dict(passed=count,host=target,lanesPerForm=1000000,checksum=want,
          forms=3,code={name:items[0] for name,items in stats.items()})))
