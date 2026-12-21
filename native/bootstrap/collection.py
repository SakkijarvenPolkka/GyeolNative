"""Checked x64 collection operations for applications that declare owners.

Descriptors are private 40-byte frame records. They hold length, capacity,
payload, UTF-8 key mode and aggregate width in words. Scalar values and
immutable string references occupy one word. Aggregates own snapshots.
Only the collection template reserves this area. A timed invocation rewinds
the arena and every newly allocated hash table clears its occupancy words.
"""
from x64 import *
from target import MEM

FLOOR = 524288
USED = MEM.K_OWNER_CURSOR_OFFSET
POSITION = FLOOR + 168
BYTES = 32 << 20
MAX_VECTOR = 1 << 20
MAX_BUCKETS = 1 << 18
ENTRY = 24
ERRORS = {'R022':'collection capacity exceeded',
          'R023':'collection storage exhausted',
          'R024':'map key not found',
          'R025':'map probe limit reached'}
# service in r10, source location in r9, arguments in rcx, rdx and r8.
# Corresponds to words 117..128 in platform/words.txt.
OPS = ('owner-length','vector-get','vector-pop','vector-push','vector-set',
       'vector-clear','owner-length','table-get','table-default','table-has',
       'table-put','table-clear')

def byte_slices(a):
    # Activation-owned, aligned storage. Check the full-width size before
    # adding the private header or rounding. A reused page is never exposed.
    f=a.begin('bytes-new',[B,SI,DI])
    a.branch(C,cc.above,BYTES-8,'collection-storage')
    a.mov(SI,C); a.addI(C,15); a.andI(C,-8); a.call('owner-allocate')
    a.mov(B,A); a.store(B,0,SI); a.lea(DI,B,8)
    a.mov(C,SI); a.imm(A,0); a.emit(0xf3,0xaa)
    a.mov(A,B); a.end(f)
    for name in ('bytes-get','bytes-set'):
        f=a.begin(name)
        a.load(A,C); a.cmp(D,A); a.jumpIf(cc.aboveEqual,'collection-index')
        a.add(C,D)
        if name=='bytes-get':
            a.loadByte(A,C,8)
        else:
            a.branch(R8,cc.above,255,'collection-index')
            a.mov(A,R8); a.storeByte(C,8,A)
        a.end(f)

def storage(a):
    f=a.begin('owner-allocate')
    # Only checked internal capacities reach this point. No size is
    # supplied by the program, so offset + request cannot wrap.
    a.load(D,R15,USED)
    a.add(C,D)
    a.branch(C,cc.above,BYTES,'collection-storage')
    a.store(R15,USED,C)
    a.ripAddress(A,'collection-store')
    a.add(A,D)
    a.end(f)
    f=a.begin('owner-length')
    a.load(A,C)
    a.end(f)

    f=a.begin('owner-value',[B,SI,DI])
    # C is the non-escaping descriptor. D holds an already evaluated
    # scalar or a complete fixed-size value under the regular Gyeol ABI.
    a.mov(A,D); a.load32(B,C,32); a.zero(B,'owner-ready')
    a.branch(B,cc.above,2049,'collection-storage')
    a.load(A,D); a.load32(R8,C,36); a.cmp(A,R8); a.jumpIf(cc.notEqual,'collection-storage')
    a.mov(SI,D); a.mulI(B,8); a.mov(C,B); a.call('owner-allocate')
    a.mov(DI,A); a.mov(C,A); a.mov(D,SI); a.mov(R8,B); a.imported('memcpy'); a.mov(A,DI)
    a.mark('owner-ready')
    a.end(f)

    # Save just [byte count, scalar count, bytes] on first insert. Keys
    # never become language values. Lookup and rehash only use byte counts.
    # This lets an integer histogram outlive its temporary UTF-8 input.
    f=a.begin('table-save-key',[B,SI,DI])
    a.mov(A,D); a.load(B,C,24); a.zero(B,'table-key-done')
    a.mov(SI,D); a.load32(B,SI); a.branch(B,cc.above,1<<20,'collection-storage')
    a.addI(B,15); a.andI(B,-8); a.mov(C,B); a.call('owner-allocate')
    a.mov(DI,A); a.mov(C,A); a.mov(D,SI); a.load32(R8,SI); a.addI(R8,8)
    a.imported('memcpy'); a.mov(A,DI)
    a.mark('table-key-done'); a.end(f)

def rewind(a):
    from text import SLOTS,ROW,CURSOR_START,CURSOR_COUNT,CURSOR_ROW
    f=a.begin('rewind-temporaries')
    # RCX comes from a compiler-owned slot in this activation. Never
    # expose a cursor or a release service as a source-level intrinsic.
    a.load(D,R15,MEM.K_TEXT_CURSOR_OFFSET); a.cmp(C,D); a.jumpIf(cc.equal,'rewind-done')
    a.jumpIf(cc.above,'rewind-invalid')
    a.store(R15,MEM.K_TEXT_CURSOR_OFFSET,C); a.load(R8,R15,FLOOR+144)
    a.add(C,R8); a.add(D,R8); a.imm(A,0)
    # Only invalidate references in the discarded interval. Long-lived
    # inputs can keep their checkpoint pages and independent cursors.
    # Both cache miss paths reset all metadata on a vacant pointer.
    a.store(R15,FLOOR+176,A); a.store(R15,FLOOR+192,A)
    for start,count,width in [(0,SLOTS,ROW),(CURSOR_START,CURSOR_COUNT,CURSOR_ROW)]:
        visit,advance=a.unique(),a.unique()
        a.ripAddress(R9,'text-cache')
        if start: a.addI(R9,start)
        a.imm(R10,count)
        a.mark(visit); a.load(R11,R9)
        a.cmp(R11,C); a.jumpIf(cc.below,advance)
        a.cmp(R11,D); a.jumpIf(cc.aboveEqual,advance)
        a.store(R9,0,A)
        a.mark(advance); a.addI(R9,width); a.subI(R10,1); a.jumpIf(cc.notEqual,visit)
    a.mark('rewind-done'); a.end(f)
    a.mark('rewind-invalid'); a.load(C,R15,POSITION); a.call('fault-R014'); a.emit(0xcc)

def vectors(a):
    for name in ('vector-get','vector-set','vector-pop'):
        f=a.begin(name,[B,SI] if name=='vector-set' else [])
        a.load(A,C)
        if name=='vector-pop':
            a.zero(A,'collection-index')
            a.subI(A,1)
            a.store(C,0,A)
            a.mov(D,A)
        else:
            a.cmp(D,A)
            a.jumpIf(cc.aboveEqual,'collection-index') # unsigned also rejects negative
        a.load(A,C,16)
        if name=='vector-set':
            a.mov(B,A); a.mov(SI,D); a.mov(D,R8); a.call('owner-value')
            a.emit(0x48,0x89,0x04,0xf3) # mov [rbx + rsi*8],rax
        else:
            a.emit(0x48,0x8b,0x04,0xd0) # mov rax,[rax + rdx*8]
        a.end(f)
    f=a.begin('vector-clear')
    a.imm(A,0)
    a.store(C,0,A)
    a.end(f)
    f=a.begin('vector-push',[B,SI,DI,R12])
    a.mov(B,C)
    a.mov(SI,D)
    a.load(DI,B)
    a.load(R12,B,8)
    a.cmp(DI,R12)
    a.jumpIf(cc.below,'vector-space')
    a.branch(R12,cc.aboveEqual,MAX_VECTOR,'collection-capacity')
    a.nonzero(R12,'vector-grow')
    a.imm(R12,4)
    a.mark('vector-grow')
    a.add(R12,R12)
    a.mov(C,R12)
    a.mulI(C,8)
    a.call('owner-allocate')
    a.load(D,B,16)
    a.store(B,16,A)
    a.store(B,8,R12)
    a.zero(DI,'vector-space')
    a.mov(C,A)
    a.mov(R8,DI)
    a.mulI(R8,8)
    a.imported('memcpy')
    a.mark('vector-space')
    a.mov(C,B); a.mov(D,SI); a.call('owner-value'); a.mov(SI,A)
    a.load(A,B,16)
    a.emit(0x48,0x89,0x34,0xf8) # mov [rax + rdi*8],rsi
    a.addI(DI,1)
    a.store(B,0,DI)
    a.end(f)

def maps(a):
    # Slot layout is [occupied, key, value]. All signed i64 bit patterns
    # are legal keys. No sentinel value is reserved. Only slot flags need
    # clearing before reuse. The table has no tombstones or deletion.
    f=a.begin('table-zero')
    a.zero(D,'table-empty')
    a.imm(A,0)
    a.mark('table-reset')
    a.store(C,0,A)
    a.addI(C,ENTRY)
    a.subI(D,1)
    a.jumpIf(cc.notEqual,'table-reset')
    a.mark('table-empty')
    a.end(f)
    f=a.begin('table-clear')
    a.imm(A,0)
    a.store(C,0,A)
    a.load(D,C,8)
    a.load(C,C,16)
    a.call('table-zero')
    a.end(f)

    # Return a matching slot, the first free slot or null for zero capacity.
    # Power-of-two linear probing covers every slot exactly once. The table
    # never exceeds 75 percent occupancy. Bound the walk independently.
    f=a.begin('table-find',[B,SI,DI,R12])
    a.load(R8,C,8)
    a.imm(A,0)
    a.zero(R8,'table-found')
    a.load(B,C,24)
    a.load(C,C,16)
    a.lea(R9,R8,-1)
    a.zero(B,'integer-key')
    # Mix precisely the counted UTF-8 bytes. Empty and embedded NUL
    # bytes are valid. Equality always rechecks length and payload.
    a.imm(R10,5381); a.load32(SI,D); a.lea(DI,D,8)
    a.zero(SI,'table-probe')
    a.mark('key-byte')
    a.loadByte(A,DI); a.mulI(R10,33); a.xor(R10,A)
    a.addI(DI,1); a.subI(SI,1); a.jumpIf(cc.notEqual,'key-byte')
    a.jump('table-probe')
    a.mark('integer-key')
    a.mov(R10,D)
    a.shiftRight(R10,32)
    a.xor(R10,D)
    a.imm(R11,0x9e3779b97f4a7c15)
    a.mul(R10,R11)
    a.shiftRight(R10,32)
    a.mark('table-probe')
    a.rr(0x21,R10,R9) # and r10,r9
    a.mov(A,R10)
    a.mulI(A,ENTRY)
    a.add(A,C)
    a.load(R11,A)
    a.zero(R11,'table-found')
    a.load(R11,A,8)
    a.cmp(D,R11)
    a.jumpIf(cc.equal,'table-found')
    a.zero(B,'table-next')
    a.load32(SI,D); a.load32(DI,R11)
    a.cmp(SI,DI); a.jumpIf(cc.notEqual,'table-next')
    a.zero(SI,'table-found')
    a.lea(DI,D,8); a.addI(R11,8)
    a.mark('key-compare')
    a.loadByte(R12,DI); a.loadByte(B,R11)
    a.cmp(B,R12); a.jumpIf(cc.notEqual,'key-different')
    a.addI(DI,1); a.addI(R11,1); a.subI(SI,1)
    a.jumpIf(cc.notEqual,'key-compare'); a.jump('table-found')
    a.mark('key-different'); a.imm(B,1)
    a.mark('table-next')
    a.addI(R10,1)
    a.subI(R8,1)
    a.jumpIf(cc.notEqual,'table-probe')
    a.jump('collection-probe')
    a.mark('table-found')
    a.end(f)

    f=a.begin('table-grow',[B,SI,DI,R12])
    a.mov(B,C)
    a.load(SI,B,16)
    a.load(DI,B,8)
    a.branch(DI,cc.aboveEqual,MAX_BUCKETS,'collection-capacity')
    a.mov(R12,DI)
    a.nonzero(R12,'table-double')
    a.imm(R12,4)
    a.mark('table-double')
    a.add(R12,R12)
    a.mov(C,R12)
    a.mulI(C,ENTRY)
    a.call('owner-allocate')
    a.store(B,8,R12)
    a.store(B,16,A)
    a.mov(C,A)
    a.mov(D,R12)
    a.call('table-zero')
    a.zero(DI,'table-expanded')
    a.mark('table-rehash')
    a.load(A,SI)
    a.zero(A,'table-advance')
    a.mov(C,B)
    a.load(D,SI,8)
    a.call('table-find')
    a.load(D,SI,8)
    a.store(A,8,D)
    a.load(R11,SI,16)
    a.store(A,16,R11)
    a.imm(R11,1)
    a.store(A,0,R11)
    a.mark('table-advance')
    a.addI(SI,ENTRY)
    a.subI(DI,1)
    a.jumpIf(cc.notEqual,'table-rehash')
    a.mark('table-expanded')
    a.end(f)

    f=a.begin('table-put',[B,SI,DI])
    a.mov(B,C)
    a.mov(SI,D)
    a.mov(DI,R8)
    a.call('table-find')
    a.zero(A,'table-need')
    a.load(R10,A)
    a.nonzero(R10,'table-update') # overwrites never grow a full table
    a.load(R10,B)
    a.load(R11,B,8)
    a.shiftRight(R11,2)
    a.mulI(R11,3)
    a.cmp(R10,R11)
    a.jumpIf(cc.below,'table-insert')
    a.mark('table-need')
    a.mov(C,B)
    a.call('table-grow')
    a.mov(C,B)
    a.mov(D,SI)
    a.call('table-find')
    a.mark('table-insert')
    a.mov(D,SI); a.mov(SI,A); a.mov(C,B); a.call('table-save-key')
    a.store(SI,8,A); a.mov(A,SI)
    a.imm(R10,1)
    a.store(A,0,R10)
    a.load(R10,B)
    a.addI(R10,1)
    a.store(B,0,R10)
    a.mark('table-update')
    a.mov(SI,A); a.mov(C,B); a.mov(D,DI); a.call('owner-value'); a.store(SI,16,A)
    a.end(f)

    for op in ('table-get','table-default','table-has'):
        f=a.begin(op,[SI])
        missing=a.unique()
        done=a.unique()
        if op=='table-default': a.mov(SI,R8)
        a.call('table-find')
        a.zero(A,missing)
        a.load(R11,A)
        a.zero(R11,missing)
        if op=='table-has': a.imm(A,1)
        else: a.load(A,A,16)
        a.jump(done)
        a.mark(missing)
        if op=='table-get': a.jump('collection-key')
        elif op=='table-has': a.imm(A,0)
        else: a.mov(A,SI)
        a.mark(done)
        a.end(f)

def collections(a):
    byte_slices(a)
    storage(a)
    rewind(a)
    vectors(a)
    maps(a)
    for label,code in [('index','R007'),('capacity','R022'),('storage','R023'),
                       ('key','R024'),('probe','R025')]:
        a.mark('collection-'+label)
        a.load(C,R15,POSITION)
        a.call('fault-'+code)
        a.emit(0xcc)
