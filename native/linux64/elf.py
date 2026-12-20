"""Static, position-independent ELF64. No loader, GOT, CRT or shared library."""
from struct import pack,pack_into
from x64 import *
R, W, X = 4,2,1
PAGE=4096
TEXT=32768
def put32(buf,i,v): pack_into('<I',buf,i,v&0xffffffff)
def elf_header(entry,loads):
    # Linux interprets a static ET_DYN without PT_INTERP as directly executable.
    h=bytearray(PAGE)
    ident=b'\x7fELF'+bytes([2,1,1,0])+bytes(8)
    pack_into('<16sHHIQQQIHHHHHH',h,0,ident,3,62,1,entry,64,0,0,64,56,len(loads)+1,0,0,0)
    for i,(addr,off,filesz,memsz,flags) in enumerate(loads):
        assert addr%PAGE==off%PAGE and 0<=filesz<=memsz and flags in (R,R|X,R|W)
        pack_into('<IIQQQQQQ',h,64+i*56,1,flags,off,addr,addr,filesz,memsz,PAGE)
    pack_into('<IIQQQQQQ',h,64+len(loads)*56,0x6474e551,R|W,0,0,0,0,0,16)
    assert 64+(len(loads)+1)*56<=512
    return h

class Linux(Assembler):
    # Internal Gyeol calls use RCX, RDX, R8, R9, with the same 32-byte home
    # area and saved registers on both platforms. Only system calls differ.
    def imported(self,name):
        assert name in ('memcpy','memmove','memset','calloc')
        self.call('os:'+name)
    def syscall(self,n):
        self.imm(A,n); self.emit(0x0f,0x05)
    def literal_bytes(self,raw): return self.blob(self.unique(),raw)
    def string(self,r,name): self.ripAddress(r,self.literal(name))
    def message(self,value,fd=1):
        b=value.encode()
        self.ripAddress(C,self.literal_bytes(b)); self.imm(D,len(b)); self.imm(R8,fd); self.call('write')
    def quit(self,code): self.imm(DI,code); self.syscall(60); self.emit(0xcc)
    def data_section(self,start,external):
        raw=bytearray()
        for text,name in self.data.items():
            external[name]=start+len(raw); raw.extend(text.encode()+b'\0')
        for key,b in self.blobs.items():
            raw.extend(bytes((-len(raw))%8))
            external[key]=start+len(raw); raw.extend(b)
        return raw

def memory(a):
    # REP MOVSB is non-overlapping for memcpy. In the packed image writer
    # memmove always compacts from a higher address to a lower address.
    for name in ['memcpy','memmove','memset']:
        f=a.begin('os:'+name,[SI,DI])
        a.mov(DI,C); a.mov(SI,D); a.mov(C,R8)
        if name=='memset': a.mov(A,D); a.emit(0xf3,0xaa)
        else: a.emit(0xf3,0xa4)
        a.end(f)
def output(a):
    # RCX bytes, RDX size, R8 file descriptor. Loop on EINTR or a short write.
    f=a.begin('write',[SI,DI])
    a.mov(SI,C); a.mov(DI,R8)
    a.mark('write-next'); a.zero(D,'write-done')
    a.syscall(1); a.branch(A,cc.equal,-4,'write-next')
    a.branch(A,cc.lessEqual,0,'write-error')
    a.add(SI,A); a.sub(D,A); a.jump('write-next')
    a.mark('write-done'); a.end(f)
    decimal(a)

def decimal(a):
    # Integer rendering uses a non-positive dividend for INT64_MIN.
    f=a.begin('decimal',[B,SI,DI],6)
    a.mov(A,C); a.mov(B,C); a.lea(SI,SP,72); a.imm(DI,0); a.imm(R10,10)
    a.test(A); a.jumpIf(cc.less,'negative'); a.neg(A)
    a.mark('negative'); a.divide(R10); a.neg(D); a.addI(D,48); a.subI(SI,1)
    a.storeByte(SI,0,D); a.addI(DI,1); a.nonzero(A,'negative')
    a.test(B); a.jumpIf(cc.greaterEqual,'positive')
    a.imm(A,45); a.subI(SI,1); a.storeByte(SI,0,A); a.addI(DI,1)
    a.mark('positive'); a.mov(C,SI); a.mov(D,DI); a.call('write'); a.end(f)

def load_object(a,core,lib,bridge,exports):
    """Link precisely the generated compiler object, with fixed host imports."""
    from platform13 import word,core_layout
    n,entries,lower,traps=core_layout(core)
    raw=bytearray(word(core,408))
    def jmp(off,dest):
        raw[off]=0xe9
        put32(raw,off+1,dest-bridge-off-5)
    for i in range(n):
        p=entries+i*12
        first=word(core,p)-4096; last=word(core,p+4)-4096
        assert lower<=first<last<=len(raw) and first%32==0
        lower=last
        if i in lib:
            jmp(first,PAGE+a.symbols['gate:'+lib[i]])
        else:
            raw[first:last]=core[1024+first:1024+last]
            if i in exports: jmp(list(exports).index(i)*8,bridge+first)
    for off in traps: jmp(off,PAGE+a.symbols['internal-fault'])
    return raw
