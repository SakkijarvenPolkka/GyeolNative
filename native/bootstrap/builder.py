"""Append-only UTF-8 builder. Mutable descriptors never leave their frame.
Backing bytes and immutable results share the same bounded 32 MiB arena.
"""
from x64 import *
FLOOR=524288

def builders(a):
    f=a.begin('builder-start')
    a.imm(A,0)
    for off in (0,8,16,24,32): a.store(C,off,A)
    a.mov(A,C); a.end(f)
    # [byte length, capacity, payload, put count, scalar count].
    f=a.begin('builder-put',[B,SI,DI,R12,R13,R14])
    a.mov(B,C); a.mov(SI,D)
    a.load(R12,B,0); a.load32(R13,SI,0); a.mov(DI,R12); a.add(DI,R13)
    a.branch(DI,cc.above,1<<20,'builder-large')
    a.load(R14,B,8); a.cmp(DI,R14); a.jumpIf(cc.belowEqual,'builder-have')
    a.nonzero(R14,'builder-grow'); a.imm(R14,64)
    a.mark('builder-grow'); a.cmp(R14,DI); a.jumpIf(cc.aboveEqual,'builder-allocate')
    a.add(R14,R14); a.jump('builder-grow')
    a.mark('builder-allocate')
    a.load(C,R15,FLOOR+152); a.mov(D,C); a.add(D,R14)
    a.branch(D,cc.above,32<<20,'builder-full')
    a.store(R15,FLOOR+152,D); a.load(A,R15,FLOOR+144); a.add(C,A)
    a.load(D,B,16); a.store(B,8,R14); a.store(B,16,C)
    a.zero(R12,'builder-have'); a.mov(R8,R12); a.imported('memcpy')
    a.mark('builder-have')
    a.zero(R13,'builder-stored'); a.load(C,B,16); a.add(C,R12)
    a.lea(D,SI,8); a.mov(R8,R13); a.imported('memcpy')
    a.mark('builder-stored'); a.store(B,0,DI)
    a.load(A,B,24); a.addI(A,1); a.store(B,24,A)
    a.load32(A,SI,4); a.load(C,B,32); a.add(A,C); a.store(B,32,A)
    a.mov(A,B); a.end(f)
    f=a.begin('builder-join',[B,SI])
    a.mov(B,C); a.mov(SI,R8); a.load(A,B,24); a.zero(A,'builder-first')
    a.call('builder-put')
    a.mark('builder-first'); a.mov(C,B); a.mov(D,SI); a.call('builder-put'); a.end(f)
    f=a.begin('builder-finish',[B,SI])
    a.mov(B,C); a.load(C,B,0); a.load(D,B,32); a.call('allocate-text'); a.mov(SI,A)
    a.load(R8,B,0); a.zero(R8,'builder-decode')
    a.lea(C,SI,8); a.load(D,B,16); a.imported('memcpy')
    a.mark('builder-decode'); a.mov(C,SI); a.call('decode'); a.zero(A,'input-invalid')
    a.end(f)
    f=a.begin('write-no-lf')
    a.load(A,R15,FLOOR+136); a.nonzero(A,'write-muted')
    a.load32(D,C); a.addI(C,8); a.imm(R8,1); a.call('write')
    a.mark('write-muted'); a.imm(A,0); a.end(f)
    for label,err in [('builder-large','R012'),('builder-full','R014')]:
        a.mark(label); a.load(C,R15,FLOOR+168); a.call('fault-'+err); a.emit(0xcc)
