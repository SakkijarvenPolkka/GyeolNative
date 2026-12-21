"""Small Windows x64 assembler for the platform library. No assembler, SDK or packages.
This module runs while preparing the initial seed. It is absent from installed commands.
Each instruction below is encoded here; calls and references use signed RIP displacements.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from struct import pack, pack_into

A,C,D,B,SP,BP,SI,DI,R8,R9,R10,R11,R12,R13,R14,R15=range(16)
args=(C,D,R8,R9)
class cc:
    overflow,below,aboveEqual,equal,notEqual,belowEqual,above=0,2,3,4,5,6,7
    less,greaterEqual,lessEqual,greater=12,13,14,15

def align(n,step): return (n+step-1)//step*step
def modrm(mode,reg,rm): return (mode<<6) | ((reg&7)<<3) | (rm&7)
def small(n): return -128<=n<=127
def u16(n): return pack('<H',n&0xffff)
def u32(n): return pack('<I',n&0xffffffff)
def u64(n): return pack('<Q',n&0xffffffffffffffff)

@dataclass
class Frame:
    label:str
    start:int
    saved:list
    size:int
    prolog:int
    unwind:bytes
    end:int=0

class Assembler:
    def __init__(self):
        self.bytes=bytearray()
        self.symbols={}
        self.fixups=[]
        self.functions=[]
        self.data={}
        self.blobs={}
        self.system={}
        self.next=0
        self.prefix="@"
    @property
    def pos(self): return len(self.bytes)
    def emit(self,*octets): self.bytes.extend(octets)
    def int32(self,n): self.bytes.extend(u32(n))
    def unique(self):
        self.next+=1
        return self.prefix+str(self.next)
    @contextmanager
    def label_group(self,key):
        """Keep new diagnostic branches from renumbering unrelated host code."""
        if not key:
            yield
            return
        prior=self.prefix,self.next
        self.prefix,self.next='@'+key+'-',0
        try:
            yield
        finally:
            self.prefix,self.next=prior
    def mark(self,label):
        if label in self.symbols: raise ValueError('Duplicate symbol '+label)
        self.symbols[label]=self.pos
    def relative(self,label):
        self.fixups.append((self.pos,label))
        self.int32(0)
    def literal(self,text):
        # Group-local strings must not capture the number of a later literal.
        if self.prefix != '@' and text not in self.data:
            return self.blob(self.unique(),text.encode()+b'\0')
        if text not in self.data: self.data[text]=self.unique()
        return self.data[text]
    def blob(self,key,data):
        if key in self.blobs and self.blobs[key]!=data: raise ValueError(key)
        self.blobs[key]=data
        return key
    def wide(self,text):
        label='wide:'+text if self.prefix=='@' else self.unique()
        return self.blob(label,(text+'\0').encode('utf-16le'))
    def resolve(self,base,externals):
        code=self.bytes.copy()
        for i,label in self.fixups:
            dest=base+self.symbols[label] if label in self.symbols else externals[label]
            pack_into('<i',code,i,dest-base-i-4)
        return code
    def jump(self,label): self.emit(0xe9); self.relative(label)
    def jumpIf(self,cond,label): self.emit(0x0f,0x80+cond); self.relative(label)
    def call(self,label): self.emit(0xe8); self.relative(label)
    def imported(self,name):
        self.system[name]=None
        self.emit(0xff,0x15); self.relative('iat:'+name)
    def ripAddress(self,reg,label):
        self.rex(reg,0); self.emit(0x8d,modrm(0,reg,5)); self.relative(label)
    def ripLoad(self,reg,label):
        self.rex(reg,0); self.emit(0x8b,modrm(0,reg,5)); self.relative(label)
    def ripStore(self,label,reg):
        self.rex(reg,0); self.emit(0x89,modrm(0,reg,5)); self.relative(label)
    def rex(self,reg,rm,wide=True):
        b=0x40|(8 if wide else 0)|((reg>>3)<<2)|(rm>>3)
        if b!=0x40: self.emit(b)
    def rr(self,op,dest,src): self.rex(src,dest); self.emit(op,modrm(3,src,dest))
    def mov(self,dest,src):
        if dest!=src: self.rr(0x89,dest,src)
    def xor(self,dest,src): self.rr(0x31,dest,src)
    def add(self,dest,src): self.rr(0x01,dest,src)
    def sub(self,dest,src): self.rr(0x29,dest,src)
    def cmp(self,left,right): self.rr(0x39,left,right)
    def test(self,reg): self.rr(0x85,reg,reg)
    def mul(self,dest,src): self.rex(dest,src); self.emit(0x0f,0xaf,modrm(3,dest,src))
    def neg(self,reg): self.rex(3,reg); self.emit(0xf7,modrm(3,3,reg))
    def shiftRight(self,reg,n): self.rex(5,reg); self.emit(0xc1,modrm(3,5,reg),n)
    def divide(self,reg):
        self.emit(0x48,0x99)     # CQO before signed IDIV
        self.rex(7,reg); self.emit(0xf7,modrm(3,7,reg))
    def boolean(self,cond): self.emit(0x0f,0x90+cond,0xc0,0x0f,0xb6,0xc0)
    def imm(self,dest,value):
        if not value:
            self.rex(dest,dest,False); self.emit(0x31,modrm(3,dest,dest))
        elif 0<=value<=0xffffffff:
            self.rex(0,dest,False); self.emit(0xb8+(dest&7)); self.int32(value)
        else:
            self.rex(0,dest); self.emit(0xb8+(dest&7)); self.bytes.extend(u64(value))
    def arithmetic(self,group,dest,n):
        if not -2**31<=n<2**31: raise ValueError('imm32 out of range')
        self.rex(group,dest)
        self.emit(0x83 if small(n) else 0x81,modrm(3,group,dest))
        if small(n): self.emit(n&255)
        else: self.int32(n)
    def addI(self,dest,n): self.arithmetic(0,dest,n)
    def subI(self,dest,n): self.arithmetic(5,dest,n)
    def cmpI(self,dest,n): self.arithmetic(7,dest,n)
    def andI(self,dest,n): self.arithmetic(4,dest,n)
    def mulI(self,dest,n):
        self.rex(dest,dest); self.emit(0x6b if small(n) else 0x69,modrm(3,dest,dest))
        if small(n): self.emit(n&255)
        else: self.int32(n)
    def mem(self,opcodes,reg,base,disp=0,wide=True):
        self.rex(reg,base,wide)
        mode=1 if small(disp) else 2
        self.emit(*opcodes,modrm(mode,reg,base))
        if (base&7)==SP: self.emit(0x24)
        if mode==1: self.emit(disp&255)
        else: self.int32(disp)
    def load(self,dest,base,off=0): self.mem([0x8b],dest,base,off)
    def load32(self,dest,base,off=0): self.mem([0x8b],dest,base,off,False)
    def load16(self,dest,base,off=0): self.mem([0xf,0xb7],dest,base,off,False)
    def loadByte(self,dest,base,off=0): self.mem([0x0f,0xb6],dest,base,off,False)
    def store(self,base,off,src): self.mem([0x89],src,base,off)
    def store32(self,base,off,src): self.mem([0x89],src,base,off,False)
    def store16(self,base,off,src): self.emit(0x66); self.mem([0x89],src,base,off,False)
    def storeByte(self,base,off,src):
        if 4<=src<=7 and base<8: self.emit(0x40)
        self.mem([0x88],src,base,off,False)
    def lea(self,dest,base,off): self.mem([0x8d],dest,base,off)
    def begin(self,label,saved=(),slots=0):
        self.mark(label)
        start=self.pos
        unwind=[]
        assert len(set(saved))==len(saved) and all(r in (B,BP,SI,DI,R12,R13,R14,R15) for r in saved)
        for r in saved:
            if r>=8: self.emit(0x41)
            self.emit(0x50+(r&7))
            unwind[:0]=[self.pos-start,r<<4]
        size=32+slots*8
        if (size+len(saved)*8)%16!=8: size+=8
        if size>3968: raise ValueError('Frame larger than one stack page')
        self.subI(SP,size)
        if size<=128: unwind[:0]=[self.pos-start,((size//8-1)<<4)|2]
        else: unwind[:0]=[self.pos-start,1,(size//8)&255,size>>11]
        f=Frame(label,start,list(saved),size,self.pos-start,bytes(unwind))
        self.functions.append(f)
        return f
    def end(self,frame,returns=True):
        if returns:
            self.addI(SP,frame.size)
            for r in reversed(frame.saved):
                if r>=8: self.emit(0x41)
                self.emit(0x58+(r&7))
            self.emit(0xc3)
        else: self.emit(0xcc)
        frame.end=self.pos
    def arg(self,slot,value):
        assert slot>=4
        self.imm(A,value); self.store(SP,slot*8,A)
    def zero(self,reg,dest):
        self.test(reg); self.jumpIf(cc.equal,dest)
    def nonzero(self,reg,dest):
        self.test(reg); self.jumpIf(cc.notEqual,dest)
    def branch(self,reg,cond,value,dest):
        self.cmpI(reg,value); self.jumpIf(cond,dest)
