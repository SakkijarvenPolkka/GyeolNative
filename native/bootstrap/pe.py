"""Deterministic PE32+ writer. RIP-relative code, NX, ASLR, unwind metadata."""
from struct import pack_into
from x64 import align,u16,u32,u64
BASE=0x140000000
TEXT=4096
FILE=512
HEADER=1024
PAGE=4096
class Data:
    def __init__(self,rva):
        self.rva=rva
        self.raw=bytearray()
    def put(self,data,boundary=1):
        off=align(len(self.raw),boundary)
        self.raw.extend(bytes(off-len(self.raw)))
        self.raw.extend(data)
        return self.rva+off
    def string(self,text,hint=False):
        return self.put((b'\0\0' if hint else b'')+text.encode()+b'\0',2 if hint else 1)
    def set(self,rva,b): self.raw[rva-self.rva:rva-self.rva+len(b)]=b

CRT=set('''__wgetmainargs printf _write exit calloc free memcpy wcscmp _wcsicmp wcslen
_snwprintf _wspawnv memcmp memset memmove fflush strlen strcmp strncmp strncpy _snprintf
_wtoi64 time qsort fwrite sprintf strchr strrchr memcpy_s'''.split())
def library(name):
    if name in CRT: return 'msvcrt.dll'
    if name.startswith('BCrypt'): return 'bcrypt.dll'
    return 'KERNEL32.dll'

def imports(a,data,external,directories):
    libs={}
    for name in sorted(a.system):
        libs.setdefault(library(name),[]).append(name)
    size=20*(len(libs)+1)
    descriptors=data.put(bytes(size),4)
    n=sum((len(names)+1)*8 for names in libs.values())
    lookup=data.put(bytes(n),8)
    iat=data.put(bytes(n),8)
    k=0
    for i,(dll,names) in enumerate(libs.items()):
        data.set(descriptors+20*i,u32(lookup+k)+bytes(8)+u32(data.string(dll))+u32(iat+k))
        for name in names:
            ptr=u64(data.string(name,True))
            data.set(lookup+k,ptr); data.set(iat+k,ptr)
            external['iat:'+name]=iat+k
            k+=8
        k+=8
    directories[1]=(descriptors,size)
    directories[12]=(iat,n)

def build(a,marker,bss=0,global_offsets=None,extra=None):
    # A harmless preferred-base pointer ensures even a fully PIC program has
    # a real relocation directory for the Windows loader. It is never called.
    external={}
    dirs={}
    data=Data(align(TEXT+a.pos,PAGE))
    anchor=data.put(u64(BASE+TEXT),8)
    reloc=u32(anchor)+u32(12)+u16(0xa000)+bytes(2)
    imports(a,data,external,dirs)
    for text,name in a.data.items(): external[name]=data.string(text)
    for name,raw in a.blobs.items(): external[name]=data.put(raw,8)
    pdata=bytearray()
    last=0
    for f in a.functions:
        assert last<=f.start<f.end<=a.pos
        last=f.end
        info=bytes([1,f.prolog,len(f.unwind)//2,0])+f.unwind
        info+=bytes((-len(info))%4)
        unwind=data.put(info,4)
        pdata+=u32(TEXT+f.start)+u32(TEXT+f.end)+u32(unwind)
    if extra: extra['prepare'](a,data,external,dirs,pdata)
    prva=align(data.rva+len(data.raw),PAGE)
    unwind_size=(extra or {}).get('unwind_size',len(pdata))
    assert unwind_size>=len(pdata)
    rrva=align(prva+unwind_size,PAGE)
    brva=rrva+PAGE
    for key,off in (global_offsets or {}).items():
        assert 0<=off<=bss-8
        external[key]=brva+off
    dirs.setdefault(3,(prva,len(pdata)))
    dirs[5]=(rrva,len(reloc))
    sections=[
        ('.text',TEXT,a.resolve(TEXT,external),0x60000020,0),
        ('.rdata',data.rva,data.raw,0x40000040,0),
        ('.pdata',prva,pdata,0x40000040,unwind_size),
        ('.reloc',rrva,reloc,0x42000040,0)]
    if bss: sections.append(('.data',brva,b'',0xc0000080,bss))
    if extra: sections.extend(extra['sections'])
    header=bytearray(HEADER)
    def w16(pos,n): pack_into('<H',header,pos,n)
    def w32(pos,n): pack_into('<I',header,pos,n)
    def w64(pos,n): pack_into('<Q',header,pos,n)
    assert len(marker)<48 and 392+40*len(sections)<=HEADER
    header[0:2]=b'MZ'
    header[64:64+len(marker)]=marker.encode('ascii')
    w32(60,128)
    header[128:132]=b'PE\0\0'
    w16(132,0x8664); w16(134,len(sections)); w16(148,240); w16(150,0x22)
    p=152
    w16(p,0x20b); header[p+2]=1
    w32(p+16,TEXT+a.symbols['entry']); w32(p+20,TEXT); w64(p+24,BASE)
    w32(p+32,PAGE); w32(p+36,FILE)
    w16(p+40,6); w16(p+48,6); w32(p+60,HEADER)
    w16(p+68,3); w16(p+70,0x8160)
    w64(p+72,2*1024*1024); w64(p+80,PAGE); w64(p+88,1024*1024); w64(p+96,PAGE)
    w32(p+108,16)
    for i,(rva,sz) in dirs.items():
        w32(p+112+8*i,rva); w32(p+116+8*i,sz)
    body=bytearray()
    end=PAGE; code=init=zero=0
    for i,(name,rva,raw,flags,virtual) in enumerate(sections):
        length=virtual or len(raw)
        assert rva>=end and rva%PAGE==0 and len(name)<=8
        sz=align(len(raw),FILE)
        off=392+i*40
        header[off:off+len(name)]=name.encode()
        w32(off+8,length); w32(off+12,rva); w32(off+16,sz)
        w32(off+20,HEADER+len(body) if sz else 0); w32(off+36,flags)
        if flags&0x20: code+=sz
        if flags&0x40: init+=sz
        if flags&0x80: zero+=length
        body.extend(raw); body.extend(bytes(sz-len(raw)))
        end=align(rva+length,PAGE)
    w32(p+4,code); w32(p+8,init); w32(p+12,zero); w32(p+56,end)
    if extra: extra['finish'](header,body,external,prva)
    return bytes(header+body)
