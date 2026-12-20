"""Windows library assembly and reference linker. No Node, Git, C toolchain or SDK."""
from hashlib import sha256
from struct import unpack_from,pack_into
from x64 import *
from pe import build,TEXT
from target import *
from cli import cli
from runtime import runtime
from self_link import GLOBALS,bridges,link_services,platform_io

def word(data,offset):
    return unpack_from('<I',data,offset)[0]

def dword(data,offset,n): pack_into('<I',data,offset,n&0xffffffff)

def platform():
    a=Assembler()
    embed(a); cli(a); runtime(a); bridges(a); platform_io(a); link_services(a)
    # Compiler functions have a common frame; obtain it from the same ABI
    # definition and verify each ABI byte before creating a single unwind item.
    probe=Assembler()
    f=probe.begin('check',[B,SI,DI,R12,R13,R14,BP],128)
    for dest,src in zip(f.saved,args): probe.mov(dest,src)
    assert probe.bytes==PROLOGUE
    probe.end(f)
    assert probe.bytes==PROLOGUE+EPILOGUE
    def prepare(asm,data,external,dirs,pdata):
        external['platform-sha256']=80
        for n,name in enumerate(EXPORTS.values()): external['guest:'+name]=CORE_RVA+n*8
        info=bytes([1,f.prolog,len(f.unwind)//2,0])+f.unwind
        external['compiler-unwind']=data.put(info+bytes((-len(info))%4),4)
        assert len(pdata)==12*len(a.functions)
        pdata.extend(bytes(256*12))
    def finish(header,body,external,prva):
        # GYLIB013 has no language frontend and no executable entry header.
        # Private metadata in the free header region describes the ABI slots.
        header[0:8]=b'GYLIB013'
        assert word(header,600)==0 and word(header,604)==CORE_RVA
        # PE sections occupy consecutive aligned RVA ranges. Reserve the
        # gap before the fixed core address as zero-filled, NX .data.
        reserve=CORE_RVA-word(header,564)
        assert reserve>=4096 and reserve%4096==0
        dword(header,560,reserve)
        dword(header,164,reserve)
        for i,n in enumerate((len(a.functions),external['compiler-unwind'],len(header)+len(body),
                              CORE_RVA,TEXT+a.symbols['internal-fault'],13)):
            dword(header,640+4*i,n)
        for slot,name in HOST.items(): dword(header,704+slot*4,TEXT+a.symbols['gate:'+name])
    extra=dict(prepare=prepare,finish=finish,sections=[('.core',CORE_RVA,b'',0x60000020,0)])
    return build(a,'GYEOL-SELF13',4096,GLOBALS,extra)

def link(lib,obj):
    """Independent initial port of src/link.gy for the first generation only."""
    assert lib[:8]==b'GYLIB013' and word(lib,660)==13 and word(lib,648)==len(lib)
    assert word(obj,412)==1024 and word(obj,404)==4096
    length=word(obj,408)
    assert 3072<=length<=1048576 and length%512==0
    raw=len(lib); rva=word(lib,652)
    assert raw<=3145728 and rva==CORE_RVA
    image=bytearray(lib)+bytearray(length)
    image[:8]=b'MZ'+bytes(6)
    image[80:112]=sha256(lib).digest()
    total=word(lib,640)
    out=word(lib,492)+total*12
    first_entry=word(obj,492)+120
    n=word(obj,292)//12-10
    assert 28<=n<=256
    def jump(at,target):
        image[raw+at]=0xe9
        dword(image,raw+at+1,target-rva-at-5)
    for index in range(n):
        fr,to,unwind=unpack_from('<III',obj,first_entry+index*12)
        first=fr-4096; last=to-4096
        assert 2528<=first<last<=length and first%32==0
        code=obj[1024+first:1024+last]
        assert code.startswith(PROLOGUE) and code.endswith(EPILOGUE)
        if index in HOST:
            jump(first,word(lib,704+index*4))
        else:
            image[raw+first:raw+last]=code
            pack_into('<III',image,out,rva+first,rva+last,word(lib,644))
            total+=1; out+=12
            if index in EXPORTS: jump(list(EXPORTS).index(index)*8,rva+first)
    for trap in [1093,1365]: jump(trap,word(lib,656))
    for off,value in [(156,word(lib,156)+length),(208,rva+align(length,4096)),(292,total*12),
                      (600,length),(608,length),(612,raw)]:
        dword(image,off,value)
    return bytes(image)
