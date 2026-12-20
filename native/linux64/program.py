"""Freestanding Linux x86-64 runtime. Only read, write, clock_gettime and exit.
All user data is in distinct read-only or RW/NX ranges. No PE headers are used
by the loader. This module emits a universal entry and small typed ABI gates.
"""
from elf import *
from target import read_tables,SOURCE_MAX
from text import strings
from struct import unpack_from
from functools import lru_cache

FLOOR=524288
SILENT=FLOOR+136
POS=FLOOR+168
CACHE=FLOOR+160
M=1<<20
def entry(a):
    # The initial process stack is already 16-byte aligned. Reserve home
    # space plus the scratch/cache entries used by shared UTF-8 operations.
    a.mark('start'); a.mov(B,SP); a.subI(SP,256)
    a.lea(R15,SP,-FLOOR); a.imm(A,0)
    for off in range(64,192,8): a.store(SP,off,A)
    a.ripAddress(A,'slab'); a.store(SP,144,A)
    a.ripAddress(SI,'options')
    a.load32(R12,SI,0); a.load(A,B); a.subI(A,1)
    a.cmp(A,R12); a.jumpIf(cc.notEqual,'argc-error')
    a.load32(A,SI,4); a.zero(A,'numbers')
    a.load(C,B,16); a.call('text-arg'); a.store(SP,64,A); a.jump('invoke')
    a.mark('numbers')
    for i in range(4):
        a.branch(R12,cc.belowEqual,i,'invoke')
        a.load(C,B,16+i*8); a.call('number'); a.store(SP,64+i*8,A)
    a.mark('invoke')
    def main():
        for i,reg in enumerate(args): a.load(reg,SP,64+i*8)
        a.call('user-main')
    a.load32(A,SI,12); a.zero(A,'measure')
    a.imm(A,1); a.store(SP,136,A); main()
    a.imm(A,0); a.store(SP,136,A); a.store(SP,152,A)
    a.call('now'); a.store(SP,96,A)
    a.mark('measure'); main(); a.store(SP,104,A)
    a.load32(A,SI,12); a.zero(A,'result')
    a.call('now'); a.load(C,SP,96); a.sub(A,C); a.store(SP,112,A)
    a.mark('result'); a.load32(A,SI,8); a.nonzero(A,'timing')
    a.load(C,SP,104); a.call('print-int')
    a.mark('timing'); a.load32(A,SI,12); a.zero(A,'complete')
    a.load(C,SP,112); a.imm(R8,1); a.call('decimal'); a.message(' 1000000000\n')
    a.mark('complete'); a.quit(0)
    for key,msg in [('argc-error','R002 wrong argument count'),('number-error','R003 expected signed i64'),
                    ('arg-error','R009 invalid UTF-8 argument'),('clock-error','R005 clock unavailable')]:
        a.mark(key); a.message(msg+'\n',2); a.quit(2)
    a.mark('write-error'); a.quit(2)
    f=a.begin('now',[DI,SI],4)
    a.imm(DI,1); a.lea(SI,SP,32); a.syscall(228); a.nonzero(A,'clock-error')
    a.load(A,SP,32); a.mulI(A,1000000000); a.load(D,SP,40); a.add(A,D); a.end(f)
    f=a.begin('number',[B,SI,DI])
    a.mov(B,C); a.imm(SI,0); a.imm(DI,0)
    a.loadByte(A,B); a.branch(A,cc.notEqual,45,'digits')
    a.addI(B,1); a.imm(DI,1)
    a.mark('digits'); a.loadByte(A,B); a.subI(A,48); a.branch(A,cc.above,9,'number-error')
    a.imm(R10,-922337203685477580); a.cmp(SI,R10); a.jumpIf(cc.less,'number-error')
    a.jumpIf(cc.notEqual,'accumulate')
    a.lea(R11,DI,7); a.cmp(A,R11); a.jumpIf(cc.above,'number-error')
    a.mark('accumulate'); a.mulI(SI,10); a.sub(SI,A); a.addI(B,1); a.loadByte(A,B); a.nonzero(A,'digits')
    a.mov(A,SI); a.nonzero(DI,'num-finish'); a.neg(A)
    a.mark('num-finish'); a.end(f)

def diagnostics(a):
    names={'R001':'division by zero','R004':'call stack limit reached','R006':'code point index out of range',
           'R007':'array index out of range','R008':'assertion failed','R011':'expected redirected input',
           'R012':'text byte limit exceeded','R013':'invalid UTF-8 on stdin','R014':'text storage exhausted',
           'R015':'invalid scalar range','R016':'stream read failed','R017':'invalid Unicode scalar'}
    # Compiler passes [file * 10^14 +] line * 10^7 + byte-column in RCX.
    for code,msg in names.items():
        a.mark('fault-'+code); a.mov(B,C); a.message(code+' ',2)
        a.ripAddress(R12,a.literal_bytes((' '+msg+'\n').encode())); a.imm(R13,len(msg)+2)
        a.jump('source-error')
    a.mark('source-error'); a.mov(A,B); a.imm(R10,100000000000000); a.divide(R10)
    a.mov(B,D); a.zero(A,'error-line'); a.mov(C,A); a.imm(R8,2); a.call('decimal'); a.message(':',2)
    a.mark('error-line'); a.mov(A,B); a.imm(R10,10000000); a.divide(R10)
    a.mov(B,D); a.mov(C,A); a.imm(R8,2); a.call('decimal'); a.message(':',2)
    a.mov(C,B); a.imm(R8,2); a.call('decimal')
    a.mov(C,R12); a.mov(D,R13); a.imm(R8,2); a.call('write'); a.quit(2)

def io(a):
    for ty in ['int','bool','str']:
        f=a.begin('print-'+ty)
        end=a.unique()
        a.load(A,R15,SILENT); a.nonzero(A,end)
        if ty=='int':
            a.imm(R8,1); a.call('decimal')
        elif ty=='bool':
            a.zero(C,'print-false'); a.message('true'); a.jump('bool-done')
            a.mark('print-false'); a.message('false'); a.mark('bool-done')
        else:
            a.load32(D,C,0); a.addI(C,8); a.imm(R8,1); a.call('write')
        a.message('\n'); a.mark(end); a.end(f)
    f=a.begin('equal',[SI,DI])
    a.mov(SI,C); a.mov(DI,D); a.load32(C,SI); a.load32(D,DI); a.imm(A,0)
    a.cmp(C,D); a.jumpIf(cc.notEqual,'eq-end')
    a.addI(SI,8); a.addI(DI,8); a.cmp(C,C); a.emit(0xf3,0xa6); a.boolean(cc.equal)
    a.mark('eq-end'); a.end(f)
    f=a.begin('os:calloc')
    # Only the scalar boundary cache invokes this. The general string arena
    # starts at its fixed BSS address, and is never moved.
    a.branch(D,cc.notEqual,4,'alloc-error'); a.branch(C,cc.above,SOURCE_MAX,'alloc-error')
    a.ripAddress(A,'index-store'); a.jump('alloc-end')
    a.mark('alloc-error'); a.imm(A,0); a.mark('alloc-end'); a.end(f)
    f=a.begin('stdin-text',[B,SI,DI])
    a.load(A,R15,CACHE); a.nonzero(A,'input-end')
    a.ripAddress(B,'stdin-store'); a.imm(DI,0); a.lea(SI,B,8)
    a.mark('input-next'); a.lea(D,B,8+SOURCE_MAX+1); a.sub(D,SI); a.syscall(0)
    a.branch(A,cc.equal,-4,'input-next'); a.branch(A,cc.less,0,'input-bad')
    a.zero(A,'input-end-bytes'); a.add(SI,A); a.mov(A,SI); a.sub(A,B)
    a.branch(A,cc.above,SOURCE_MAX+8,'input-over'); a.jump('input-next')
    a.mark('input-end-bytes'); a.sub(SI,B); a.subI(SI,8); a.store32(B,0,SI)
    a.mov(C,B); a.call('decode'); a.zero(A,'input-invalid'); a.store(R15,CACHE,A)
    a.jump('input-end')
    for label,code in [('input-over','R012'),('input-invalid','R013'),('input-bad','R016')]:
        a.mark(label); a.load(C,R15,POS); a.call('fault-'+code)
    a.mark('input-end'); a.end(f)
    f=a.begin('text-arg',[B,SI,DI])
    a.ripAddress(B,'argv-store'); a.imm(DI,0); a.lea(SI,B,8)
    a.mark('arg-next'); a.loadByte(A,C); a.zero(A,'arg-last')
    a.branch(DI,cc.aboveEqual,SOURCE_MAX,'arg-error')
    a.storeByte(SI,0,A); a.addI(C,1); a.addI(SI,1); a.addI(DI,1); a.jump('arg-next')
    a.mark('arg-last'); a.store32(B,0,DI); a.mov(C,B); a.call('decode'); a.zero(A,'arg-error')
    a.end(f)

def utf8(a):
    # Read one scalar with a bounded number of continuation bytes. Reject
    # overlong encodings, UTF-16 surrogate values and values above U+10FFFF.
    f=a.begin('decode',[B,SI,DI,R12,R13,R14])
    a.mov(B,C); a.lea(SI,B,8); a.load32(DI,B,0); a.add(DI,SI); a.mov(R12,DI)
    a.imm(R13,0)
    a.mark('decode-next'); a.cmp(SI,DI); a.jumpIf(cc.equal,'decode-ok')
    a.loadByte(A,SI); a.addI(SI,1); a.branch(A,cc.below,128,'decoded')
    a.branch(A,cc.below,194,'bad-char')
    for width,maxbyte,mask,minimum in [(1,224,31,128),(2,240,15,2048),(3,245,7,65536)]:
        nxt=a.unique()
        a.branch(A,cc.aboveEqual,maxbyte,nxt); a.andI(A,mask)
        a.imm(R14,width); a.imm(R10,minimum); a.jump('decode-more'); a.mark(nxt)
    a.jump('bad-char')
    a.mark('decode-more'); a.cmp(SI,DI); a.jumpIf(cc.aboveEqual,'bad-char')
    a.loadByte(D,SI); a.addI(SI,1); a.subI(D,128); a.branch(D,cc.above,63,'bad-char')
    a.mulI(A,64); a.add(A,D); a.subI(R14,1); a.jumpIf(cc.notEqual,'decode-more')
    a.cmp(A,R10); a.jumpIf(cc.below,'bad-char'); a.branch(A,cc.above,0x10ffff,'bad-char')
    a.branch(A,cc.below,0xd800,'decoded'); a.branch(A,cc.belowEqual,0xdfff,'bad-char')
    a.mark('decoded'); a.store32(R12,0,A); a.addI(R12,4); a.addI(R13,1); a.jump('decode-next')
    a.mark('bad-char'); a.imm(A,0); a.jump('decode-return')
    a.mark('decode-ok'); a.store32(B,4,R13); a.mov(A,B)
    a.mark('decode-return'); a.end(f)

    f=a.begin('char-text',[B,SI,DI])
    a.mov(B,C); a.branch(B,cc.above,0x10ffff,'encode-bad')
    a.branch(B,cc.below,0xd800,'choose-width'); a.branch(B,cc.belowEqual,0xdfff,'encode-bad')
    a.mark('choose-width')
    for w,top,prefix in [(1,128,0),(2,2048,192),(3,65536,224),(4,1114112,240)]:
        nxt=a.unique(); a.branch(B,cc.aboveEqual,top,nxt); a.imm(SI,w); a.imm(DI,prefix)
        a.jump('encoding'); a.mark(nxt)
    a.mark('encode-bad'); a.load(C,R15,POS); a.call('fault-R017')
    a.mark('encoding'); a.mov(C,SI); a.imm(D,1); a.call('allocate-text')
    a.lea(R10,A,8); a.add(R10,SI); a.store32(R10,0,B)
    a.mark('encode-step'); a.subI(SI,1); a.jumpIf(cc.equal,'encode-last')
    a.mov(D,B); a.andI(D,63); a.addI(D,128); a.subI(R10,1); a.storeByte(R10,0,D)
    a.shiftRight(B,6); a.jump('encode-step')
    a.mark('encode-last'); a.add(B,DI); a.storeByte(A,8,B); a.end(f)

@lru_cache(maxsize=1)
def template():
    layout,_=read_tables(); shape=unpack_from('<44I',layout,274*176)
    first=shape[2]-1024
    ro=TEXT+shape[34]-1024
    work=TEXT+shape[39]-1024
    assert ro%PAGE==0 and work==ro+24576 and first%32==0
    a=Linux(); entry(a); memory(a); output(a); diagnostics(a); io(a); utf8(a); strings(a)
    ext={'user-main':TEXT+first,'options':516,'slab':work+16*M,'index-store':work+48*M,
         'stdin-store':work+52*M,'argv-store':work+58*M}
    constants=a.data_section(PAGE+a.pos,ext)
    kernel=a.resolve(PAGE,ext)+constants
    assert PAGE+len(kernel)<=TEXT
    h=elf_header(PAGE,[(0,0,PAGE,PAGE,R),(PAGE,PAGE,0,0,R|X),
                         (ro,0,24576,24576,R),(work,0,0,64*M,R|W)])
    put32(h,512,first)
    out=h+kernel+bytearray(TEXT+first-PAGE-len(kernel))
    labels={5:'equal',8:'print-int',11:'print-bool',14:'print-str',17:'dynamic-text',
            26:'fault-R001',29:'fault-R004',32:'fault-R006',35:'fault-R007',40:'fault-R008'}
    for key,label in labels.items():
        pos=TEXT+shape[key]-1024
        assert TEXT<=pos<=TEXT+first-5 and out[pos:pos+5]==bytes(5)
        out[pos]=0xe9; put32(out,pos+1,PAGE+a.symbols[label]-pos-5)
    return bytes(out)
