"""Bounded text files and explicit hardware features for extended x64 programs."""
from x64 import *
FLOOR=524288
POS=FLOOR+168

def file_services(a,linux):
    # One non-hidden basename in the working directory. No path traversal,
    # embedded NULs, device syntax, drive prefixes or directory separators.
    f=a.begin('file-name',[B,SI,DI,R12],6)
    a.mov(B,C); a.load32(SI,B); a.zero(SI,'bad-name'); a.branch(SI,cc.above,240,'bad-name')
    a.lea(DI,B,8); a.loadByte(A,DI); a.branch(A,cc.equal,46,'bad-name')
    a.branch(A,cc.equal,32,'bad-name')
    a.ripAddress(R12,'path-store'); a.imm(C,0)
    a.mark('path-loop'); a.loadByte(A,DI)
    a.branch(A,cc.below,32,'bad-name')
    for c in (34,42,47,58,60,62,63,92,124): a.branch(A,cc.equal,c,'bad-name')
    a.storeByte(R12,0,A); a.addI(DI,1); a.addI(R12,1); a.addI(C,1)
    a.cmp(C,SI); a.jumpIf(cc.below,'path-loop')
    a.branch(A,cc.equal,46,'bad-name'); a.branch(A,cc.equal,32,'bad-name')
    a.imm(A,0); a.storeByte(R12,0,A)
    # Reject reserved DOS device stems before touching the OS, on both hosts.
    a.ripAddress(DI,'path-store')
    a.imm(C,0); a.imm(R10,0)
    a.mark('stem'); a.loadByte(A,DI); a.zero(A,'check-stem')
    a.branch(A,cc.equal,46,'check-stem'); a.branch(A,cc.equal,32,'check-stem')
    a.branch(C,cc.aboveEqual,4,'normal-name')
    a.andI(A,223); a.mulI(R10,256); a.add(R10,A); a.addI(C,1); a.addI(DI,1); a.jump('stem')
    a.mark('check-stem')
    for name in (b'NUL',b'PRN',b'AUX',b'CON'):
        a.branch(R10,cc.equal,int.from_bytes(name,'big'),'bad-name')
    a.shiftRight(R10,8)
    for name in (b'COM',b'LPT'):
        a.branch(R10,cc.equal,int.from_bytes(name,'big'),'bad-name')
    a.mark('normal-name')
    if linux: a.ripAddress(A,'path-store')
    else:
        a.imm(C,65001); a.imm(D,8); a.ripAddress(R8,'path-store'); a.imm(R9,-1)
        a.lea(A,R8,256); a.store(SP,32,A); a.arg(5,241); a.imported('MultiByteToWideChar')
        a.zero(A,'bad-name'); a.ripAddress(A,'path-store'); a.addI(A,256)
    a.end(f)
    for writing in (False,True):
        f=a.begin('file-new' if writing else 'file-read',[B,SI,DI,R12,R13],28)
        a.mov(B,D); a.call('file-name')
        if linux:
            a.imm(DI,-100); a.mov(SI,A); a.imm(D,0xa00c1 if writing else 0xa0800)
            a.imm(R10,0o600); a.syscall(257)
            if writing: a.branch(A,cc.equal,-17,'file-exists')
            a.branch(A,cc.less,0,'bad-io'); a.mov(R12,A)
            a.mov(DI,A); a.lea(SI,SP,64); a.syscall(5); a.nonzero(A,'bad-io')
            a.load32(A,SP,88); a.andI(A,0xf000); a.branch(A,cc.notEqual,0x8000,'bad-io')
        else:
            a.mov(C,A); a.imm(D,0x40000000 if writing else 0x80000000)
            a.imm(R8,0 if writing else 1); a.imm(R9,0)
            a.arg(4,1 if writing else 3); a.arg(5,0x00200080); a.arg(6,0); a.imported('CreateFileW')
            if writing:
                a.branch(A,cc.notEqual,-1,'exclusive-success')
                a.imported('GetLastError'); a.branch(A,cc.equal,80,'file-exists')
                a.branch(A,cc.equal,183,'file-exists'); a.jump('bad-io'); a.mark('exclusive-success')
            else: a.branch(A,cc.equal,-1,'bad-io')
            a.mov(R12,A); a.mov(C,A); a.imported('GetFileType'); a.branch(A,cc.notEqual,1,'bad-io')
            a.mov(C,R12); a.lea(D,SP,64); a.imported('GetFileInformationByHandle'); a.zero(A,'bad-io')
            a.load32(A,SP,64); a.andI(A,0x410); a.nonzero(A,'bad-io')
        if writing:
            a.lea(SI,B,8); a.load32(R13,B)
            a.mark('body-write'); a.zero(R13,'written')
            if linux:
                a.mov(DI,R12); a.mov(D,R13); a.syscall(1)
                a.branch(A,cc.equal,-4,'body-write'); a.branch(A,cc.lessEqual,0,'bad-io')
            else:
                a.mov(C,R12); a.mov(D,SI); a.mov(R8,R13); a.lea(R9,SP,64); a.arg(4,0)
                a.imported('WriteFile'); a.zero(A,'bad-io'); a.load32(A,SP,64); a.zero(A,'bad-io')
            a.add(SI,A); a.sub(R13,A); a.jump('body-write')
            a.mark('written')
        else:
            a.mov(C,R12); a.ripAddress(D,'file-store'); a.call('read-all'); a.mov(B,A)
        if linux:
            a.mov(DI,R12); a.syscall(3); a.nonzero(A,'bad-io')
        else:
            a.mov(C,R12); a.imported('CloseHandle'); a.zero(A,'bad-io')
        if writing:
            a.imm(A,1); a.jump('write-success')
            a.mark('file-exists'); a.imm(A,0); a.mark('write-success')
        else:
            a.mov(C,B); a.call('copy-record')
        a.end(f)
    a.mark('bad-name'); a.load(C,R15,POS); a.call('fault-R018')
    a.mark('bad-io'); a.load(C,R15,POS); a.call('fault-R019')

def features(a):
    # CPUID is guaranteed in long mode. Query XCR0 only after OSXSAVE and
    # AVX are both confirmed, and require the kernel to preserve XMM and YMM.
    f=a.begin('feature',[B,SI,DI])
    a.mov(SI,C); a.imm(A,0); a.emit(0x0f,0xa2); a.mov(DI,A)
    a.branch(A,cc.below,1,'no-feature'); a.imm(A,1); a.emit(0x0f,0xa2)
    a.branch(SI,cc.notEqual,0,'higher')
    a.andI(D,1<<26); a.nonzero(D,'feature-present'); a.jump('no-feature')
    a.mark('higher'); a.branch(SI,cc.notEqual,1,'avx-test')
    a.andI(C,1<<19); a.nonzero(C,'feature-present'); a.jump('no-feature')
    a.mark('avx-test'); a.branch(DI,cc.below,7,'no-feature')
    a.andI(C,0x18000000); a.branch(C,cc.notEqual,0x18000000,'no-feature')
    a.imm(C,0); a.emit(0x0f,0x01,0xd0); a.andI(A,6); a.branch(A,cc.notEqual,6,'no-feature')
    a.imm(A,7); a.imm(C,0); a.emit(0x0f,0xa2); a.andI(B,32); a.zero(B,'no-feature')
    a.mark('feature-present'); a.imm(A,1); a.jump('result-feature')
    a.mark('no-feature'); a.imm(A,0); a.mark('result-feature'); a.end(f)

def services(a,linux,owners=False):
    from collection import OPS,collections,rewind
    from target import MEM
    f=a.begin('host')
    a.store(R15,POS,R9)
    services=('argc','argv','file-read','file-new','read-line','sse2','sse41','avx2',
                            'builder-start','builder-put','builder-join','builder-finish','write-no-lf')
    # Rewinding text does not imply ownership of a collection arena.
    # Preserve all ABI numbers, including the gap for absent operations.
    assert len(services)+len(OPS)==MEM.K_REWIND_SERVICE
    if owners: services+=OPS
    entries=list(enumerate(services))+[(MEM.K_REWIND_SERVICE,'rewind-temporaries')]
    if owners:
        entries.extend([(MEM.K_BYTES_NEW,'bytes-new'),(MEM.K_BYTES_GET,'bytes-get'),(MEM.K_BYTES_SET,'bytes-set')])
    for i,key in entries:
        nxt=a.unique(); a.branch(R10,cc.notEqual,i,nxt)
        if key=='argc': a.load(A,R15,FLOOR+184)
        elif key=='argv':
            a.load(D,R15,FLOOR+184); a.cmp(C,D); a.jumpIf(cc.aboveEqual,'bad-argv')
            a.ripAddress(D,'argv-table'); a.mulI(C,8); a.add(D,C); a.load(A,D)
        elif 5<=i<=7: a.imm(C,i-5); a.call('feature')
        else: a.call(key)
        a.jump('host-end'); a.mark(nxt)
    a.mark('bad-argv'); a.load(C,R15,POS); a.call('fault-R020')
    a.mark('host-end'); a.end(f)
    from builder import builders
    features(a); file_services(a,linux); builders(a)
    if owners: collections(a)
    else: rewind(a)
