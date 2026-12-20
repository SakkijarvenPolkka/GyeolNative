"""Direct x64 source for gyeol-history.exe. No shell, child process or network calls.
Assembler operands are (destination, source). B/SI/DI/R12-R15 are nonvolatile.
"""
from x64 import *
from pe import build

# Revision payloads have no pointers. The fixed directory is followed by raw bytes.
CAP=16*1024*1024
MAX_FILES=256
HEAD=1152
ROW=528
DATA=HEAD+ROW*MAX_FILES
LIMIT=CAP+DATA+32
MAGIC=int.from_bytes(b'GYREV013','little')
# .data is private, zero-initialized, RW and NX.
G={k:i*8 for i,k in enumerate(('argc','argv','envp','boot','previous','next','revision','hash-provider',
                              'changed','detail','missing','saved','parent','exporting','requested','verified','io-handle'))}
G.update({'buffer':512,'digest':256,'parent-hash':320,'wide':4096,'cwd':8192,'temp':12288,'other':16384,'fh-info':20480})
HELP="""gyeol-history 0.2.0-preview.13
  init
  commit MESSAGE [FILE ...]    explicit full list, or reuse last list
  status [FILE ...]            compare the complete chosen list
  diff [FILE ...]              first differing byte and size
  log | verify
  show REV FILE                raw file contents on stdout
  restore REV FILE NEW         create a new file, never overwrite
  export                       Git fast-import stream on stdout
Paths relative to this folder. No dot components, device names or reparse points.
Use trusted local workspaces. No automatic file discovery."""
ERR={
 'usage':'H001 invalid arguments, see --help',
 'unsafe':'H002 unsafe, reserved or too long relative path',
 'read':'H003 cannot read a regular file or snapshot',
 'exists':'H004 already exists or cannot create a new file',
 'bad':'H005 invalid revision, checksum or history chain',
 'limit':'H006 too many files, message too long or snapshot too large',
 'duplicate':'H007 repeated path',
 'empty':'H008 no tracked files or initial snapshot missing',
 'unknown':'H009 no such revision or tracked file',
 'memory':'H010 allocation failed',
 'hash':'H011 Windows SHA-256 provider failed',
 'write':'H012 write failed',
 'absent':'H013 run init in the project root first',
 'same':'H014 no changes',
 'out':'H015 stdout failed',
 'gap':'H016 non-contiguous history'
}
NE=cc.notEqual; EQ=cc.equal; HI=cc.above; LO=cc.below; GE=cc.aboveEqual
def immstore(a,dest,off,n):
    a.imm(A,n); a.store(dest,off,A)
def write_word(a,msg):
    a.ripAddress(C,a.literal(msg)); a.imm(D,len(msg.encode())); a.call('raw')
def say(a,fmt):
    a.ripAddress(C,a.literal(fmt)); a.imported('printf')
def same(a,x,y,cond,dest):
    a.cmp(x,y); a.jumpIf(cond,dest)
def enable_hash(a):
    a.ripAddress(C,'hash-provider')
    a.ripAddress(D,a.wide('SHA256')); a.imm(R8,0); a.imm(R9,0)
    a.imported('BCryptOpenAlgorithmProvider'); a.nonzero(A,'err-hash')
def digest(a,ptr,length):
    a.ripLoad(C,'hash-provider'); a.imm(D,0); a.imm(R8,0); a.mov(R9,ptr)
    a.store(SP,32,length); a.ripAddress(A,'digest'); a.store(SP,40,A)
    a.arg(6,32); a.imported('BCryptHash'); a.nonzero(A,'err-hash')

def utilities(a):
    f=a.begin('raw',[B,SI],6)
    a.mov(B,C); a.mov(SI,D); a.zero(SI,'raw-done')
    a.imm(C,-11); a.imported('GetStdHandle'); a.mov(C,A)
    a.mov(D,B); a.mov(R8,SI); a.lea(R9,SP,56); a.arg(4,0)
    a.imported('WriteFile'); a.zero(A,'err-out'); a.load32(A,SP,56)
    same(a,A,SI,NE,'err-out')
    a.mark('raw-done'); a.end(f)
    f=a.begin('print-z',[B],0)
    a.mov(B,C); a.imported('strlen'); a.mov(C,B); a.mov(D,A); a.call('raw'); a.end(f)

    # The CRT already split Unicode command-line arguments. No shell parsing.
    f=a.begin('arg-at')
    a.ripLoad(A,'argv'); a.mulI(C,8); a.add(A,C); a.load(A,A); a.end(f)
    # RCX UTF16 source, RDX UTF8 destination, R8 capacity, return byte length.
    f=a.begin('utf8',[],5)
    a.store(SP,32,D); a.store(SP,40,R8); a.mov(R8,C); a.imm(R9,-1)
    a.imm(C,65001); a.imm(D,0x80); a.arg(6,0); a.arg(7,0)
    a.imported('WideCharToMultiByte'); a.zero(A,'err-limit'); a.subI(A,1); a.end(f)
    # Validate a NUL-terminated component path in a bounded 512-byte slot.
    # Convert backslashes once at argument ingress. Stored names are canonical.
    f=a.begin('canon',[B],0); a.mov(B,C)
    a.mark('canon-next'); a.loadByte(A,B); a.zero(A,'canon-done')
    a.branch(A,NE,92,'canon-step'); a.imm(A,47); a.storeByte(B,0,A)
    a.mark('canon-step'); a.addI(B,1); a.jump('canon-next')
    a.mark('canon-done'); a.end(f)
    # RCX UTF-8 path. Return a UTF-16 path in 'wide'. Every component starts
    # with an alphanumeric, underscore, hyphen or non-ASCII character. Windows
    # device components are rejected before opening. Explicit list only.
    f=a.begin('path',[B,SI,DI,R12],8)
    a.store(SP,56,D); a.mov(B,C); a.mov(SI,C); a.mov(DI,C); a.addI(DI,512)
    a.mark('path-component'); a.mov(R12,SI)
    a.loadByte(A,SI); a.branch(A,EQ,46,'err-unsafe')
    a.mark('path-loop'); same(a,SI,DI,GE,'err-unsafe'); a.loadByte(A,SI)
    a.zero(A,'path-slash'); a.branch(A,EQ,47,'path-slash')
    a.branch(A,GE,128,'path-advance')
    for v in (45,46,95): a.branch(A,EQ,v,'path-advance')
    for lo,hi in [(48,57),(65,90),(97,122)]:
        a.branch(A,LO,lo,'err-unsafe'); a.branch(A,cc.belowEqual,hi,'path-advance')
    a.jump('err-unsafe'); a.mark('path-advance'); a.addI(SI,1); a.jump('path-loop')
    a.mark('path-slash'); same(a,R12,SI,EQ,'err-unsafe')
    a.loadByte(A,SI,-1); a.branch(A,EQ,46,'err-unsafe')
    # Tag the basename up to a dot. Uppercase ASCII is folded with bit 5.
    a.mov(R10,R12); a.imm(R11,0)
    a.mark('path-tag'); same(a,R10,SI,EQ,'path-check')
    a.loadByte(A,R10); a.branch(A,EQ,46,'path-check')
    a.mov(C,R10); a.sub(C,R12); a.branch(C,GE,4,'path-ok')
    a.arithmetic(1,A,32); a.mulI(R11,256); a.add(R11,A); a.addI(R10,1); a.jump('path-tag')
    a.mark('path-check')
    for word in ('con','prn','aux','nul','com','lpt'):
        if word=='com':
            # Also refuse COM0..9 and LPT0..9. Non-ASCII superscript aliases
            # are excluded below at the UTF-16 component boundary.
            a.mov(A,R11); a.andI(A,255); a.branch(A,LO,48,'path-ok'); a.branch(A,HI,57,'path-ok'); a.shiftRight(R11,8)
        a.branch(R11,EQ,int.from_bytes(word.encode(),'big'),'err-unsafe')
    a.mark('path-ok'); a.loadByte(A,SI); a.zero(A,'path-convert')
    a.addI(SI,1); same(a,SI,DI,GE,'err-unsafe'); a.jump('path-component')
    a.mark('path-convert')
    a.imm(C,65001); a.imm(D,8); a.mov(R8,B); a.imm(R9,-1)
    a.ripAddress(A,'wide'); a.store(SP,32,A); a.arg(5,512)
    a.imported('MultiByteToWideChar'); a.zero(A,'err-unsafe')
    a.ripAddress(SI,'wide')
    a.mark('path-wide-next'); a.load16(A,SI); a.zero(A,'path-end')
    for n in [0xb9,0xb2,0xb3]: a.branch(A,EQ,n,'err-unsafe')
    a.branch(A,NE,47,'path-wide-step')
    a.imm(A,0); a.store16(SI,0,A)
    a.load(A,SP,56); a.zero(A,'path-virtual')
    a.ripAddress(C,'wide'); a.call('guard-dir')
    a.mark('path-virtual')
    a.imm(A,92); a.store16(SI,0,A)
    a.mark('path-wide-step'); a.addI(SI,2); a.jump('path-wide-next')
    a.mark('path-end'); a.ripAddress(A,'wide'); a.end(f)

    # Keep each ancestor open without FILE_SHARE_DELETE until process exit.
    # Each directory is opened itself, not the target of a junction or link.
    f=a.begin('guard-dir',[B],8)
    a.imm(D,0x80); a.imm(R8,3); a.imm(R9,0)
    a.arg(4,3); a.arg(5,0x02200000); a.arg(6,0)
    a.imported('CreateFileW'); a.branch(A,EQ,-1,'err-unsafe')
    a.mov(B,A); a.mov(C,B); a.ripAddress(D,'fh-info'); a.imported('GetFileInformationByHandle')
    a.zero(A,'err-unsafe'); a.ripAddress(C,'fh-info'); a.load32(A,C)
    a.andI(A,0x410); a.branch(A,NE,0x10,'err-unsafe'); a.end(f)

    # Compare normalized UTF16 by ordinal Windows case folding.
    f=a.begin('equal-name',[B,SI],6)
    a.mov(B,D)
    for src,dst in [(C,'temp'),(B,'other')]:
        a.mov(R8,src); a.imm(C,65001); a.imm(D,8); a.imm(R9,-1)
        a.ripAddress(A,dst); a.store(SP,32,A); a.arg(5,512)
        a.imported('MultiByteToWideChar'); a.zero(A,'err-bad')
    a.ripAddress(C,'temp'); a.imm(D,-1); a.ripAddress(R8,'other'); a.imm(R9,-1)
    a.arg(4,1); a.imported('CompareStringOrdinal'); a.zero(A,'err-bad')
    a.cmpI(A,2); a.boolean(EQ); a.end(f)

def file_io(a):
    # RCX path (UTF16), RDX buffer, R8 remaining capacity. Return -1 only
    # for FILE_NOT_FOUND / PATH_NOT_FOUND. Refuse reparse points and devices.
    f=a.begin('read-file',[B,SI,DI,R12],8)
    a.mov(SI,D); a.mov(DI,R8)
    a.imm(D,0x80000000); a.imm(R8,1); a.imm(R9,0)
    a.arg(4,3); a.arg(5,0x00200080); a.arg(6,0)
    a.imported('CreateFileW'); a.branch(A,NE,-1,'read-open')
    a.imported('GetLastError'); a.branch(A,EQ,2,'read-missing'); a.branch(A,NE,3,'err-read')
    a.mark('read-missing'); a.imm(A,-1); a.jump('read-end')
    a.mark('read-open'); a.mov(B,A); a.mov(C,B); a.imported('GetFileType')
    a.branch(A,NE,1,'err-read')
    a.mov(C,B); a.ripAddress(D,'fh-info'); a.imported('GetFileInformationByHandle')
    a.zero(A,'err-read'); a.ripAddress(C,'fh-info'); a.load32(A,C)
    a.andI(A,0x410); a.nonzero(A,'err-unsafe')
    a.mov(C,B); a.lea(D,SP,64); a.imported('GetFileSizeEx'); a.zero(A,'err-read')
    a.load(R12,SP,64); same(a,R12,DI,HI,'err-limit')
    a.mov(C,B); a.mov(D,SI); a.mov(R8,R12); a.lea(R9,SP,72); a.arg(4,0)
    a.imported('ReadFile'); a.zero(A,'err-read')
    a.load32(A,SP,72); same(a,A,R12,NE,'err-read')
    a.mov(C,B); a.imported('CloseHandle'); a.zero(A,'err-read')
    a.mov(A,R12); a.mark('read-end'); a.end(f)

    # CREATE_NEW, exclusive handle. If a write fails, request deletion of
    # the newly created file on our own handle, never a path-based removal.
    f=a.begin('write-new',[B,SI,DI],8)
    a.mov(SI,D); a.mov(DI,R8); a.imm(D,0x40010000); a.imm(R8,0); a.imm(R9,0)
    a.arg(4,1); a.arg(5,0x00200080); a.arg(6,0)
    a.imported('CreateFileW'); a.branch(A,EQ,-1,'err-exists')
    a.mov(B,A); a.mov(C,B); a.imported('GetFileType'); a.branch(A,NE,1,'write-undo')
    a.mov(C,B); a.mov(D,SI); a.mov(R8,DI); a.lea(R9,SP,64); a.arg(4,0)
    a.imported('WriteFile'); a.zero(A,'write-undo'); a.load32(A,SP,64)
    same(a,A,DI,NE,'write-undo')
    a.mov(C,B); a.imported('FlushFileBuffers'); a.zero(A,'write-undo')
    a.mov(C,B); a.imported('CloseHandle'); a.zero(A,'err-write')
    a.jump('write-ok')
    a.mark('write-undo'); immstore(a,SP,64,1)
    a.mov(C,B); a.imm(D,4); a.lea(R8,SP,64); a.imm(R9,4); a.imported('SetFileInformationByHandle')
    a.mov(C,B); a.imported('CloseHandle'); a.jump('err-write')
    a.mark('write-ok'); a.end(f)

    # Numerical names are generated by the tool, never by repository data.
    f=a.begin('rev-path')
    a.mov(R9,C); a.ripAddress(C,'cwd'); a.imm(D,256)
    a.ripAddress(R8,a.wide('.gyeol-history\\%08u.gyr')); a.imported('_snwprintf')
    a.branch(A,HI,254,'err-limit'); a.ripAddress(A,'cwd'); a.end(f)

    # Count files so a hole cannot silently make a later revision disappear.
    f=a.begin('count-revs',[B,SI],0)
    a.imm(SI,0); a.ripAddress(C,a.wide('.gyeol-history\\*.gyr'))
    a.ripAddress(D,'buffer'); a.imported('FindFirstFileW')
    a.branch(A,NE,-1,'count-open'); a.imported('GetLastError')
    a.branch(A,NE,2,'err-read'); a.jump('count-end')
    a.mark('count-open'); a.mov(B,A)
    a.mark('count-next'); a.addI(SI,1); a.branch(SI,HI,99999999,'err-limit')
    a.mov(C,B); a.ripAddress(D,'buffer'); a.imported('FindNextFileW'); a.nonzero(A,'count-next')
    a.imported('GetLastError'); a.branch(A,NE,18,'err-read')
    a.mov(C,B); a.imported('FindClose'); a.zero(A,'err-read')
    a.mark('count-end'); a.mov(A,SI); a.end(f)

def records(a):
    # RCX revision, RDX name, R8 number of rows to search. Return row or NULL.
    f=a.begin('find',[B,SI,DI],0)
    a.lea(B,C,HEAD); a.mov(SI,D); a.mov(DI,R8)
    a.mark('find-next'); a.zero(DI,'find-none')
    a.lea(C,B,16); a.mov(D,SI); a.call('equal-name'); a.nonzero(A,'find-hit')
    a.addI(B,ROW); a.subI(DI,1); a.jump('find-next')
    a.mark('find-hit'); a.mov(A,B); a.jump('find-done')
    a.mark('find-none'); a.imm(A,0); a.mark('find-done'); a.end(f)
    # A message cannot insert a synthetic log line or export control record.
    f=a.begin('msg-check',[],6)
    a.zero(D,'err-bad'); a.branch(D,HI,1023,'err-bad')
    a.mov(R8,C); a.mov(R9,D)
    a.mark('msg-next'); a.loadByte(A,C); a.branch(A,LO,32,'err-bad'); a.branch(A,EQ,127,'err-bad')
    a.addI(C,1); a.subI(D,1); a.jumpIf(NE,'msg-next')
    a.loadByte(A,C); a.nonzero(A,'err-bad')
    a.imm(C,65001); a.imm(D,8); a.arg(4,0); a.arg(5,0)
    a.imported('MultiByteToWideChar'); a.zero(A,'err-bad'); a.end(f)
    f=a.begin('load-revision',[B,SI,DI,R12,R13,R14],10)
    a.mov(SI,C); a.ripLoad(B,'previous'); a.call('rev-path')
    a.mov(C,A); a.mov(D,B); a.imm(R8,LIMIT); a.call('read-file')
    a.branch(A,EQ,-1,'err-gap'); a.branch(A,LO,DATA+32,'err-bad')
    a.mov(DI,A); a.subI(DI,32)
    a.imm(A,MAGIC); a.load(C,B); same(a,A,C,NE,'err-bad')
    a.load(A,B,8); same(a,A,SI,NE,'err-bad')
    a.load(A,B,16); a.zero(A,'err-bad'); a.branch(A,HI,MAX_FILES,'err-bad')
    a.load(A,B,24); same(a,A,DI,NE,'err-bad')
    digest(a,B,DI)
    a.ripAddress(C,'digest'); a.mov(D,B); a.add(D,DI); a.imm(R8,32); a.imported('memcmp')
    a.nonzero(A,'err-bad')
    a.ripAddress(C,'parent-hash'); a.lea(D,B,40); a.imm(R8,32); a.imported('memcmp'); a.nonzero(A,'err-bad')
    a.ripAddress(C,'parent-hash'); a.ripAddress(D,'digest'); a.imm(R8,32); a.imported('memcpy')
    a.lea(C,B,80); a.load(D,B,72); a.call('msg-check')
    a.imm(R12,DATA); a.lea(R13,B,HEAD); a.imm(R14,0)
    a.mark('row-next')
    a.load(A,R13,8); same(a,A,R12,NE,'err-bad')
    a.load(A,R13); a.branch(A,HI,CAP,'err-bad')
    a.add(R12,A); same(a,R12,DI,HI,'err-bad')
    a.lea(C,R13,16); a.imm(D,0); a.call('path')
    a.mov(C,B); a.lea(D,R13,16); a.mov(R8,R14); a.call('find'); a.nonzero(A,'err-bad')
    a.addI(R13,ROW); a.addI(R14,1); a.load(A,B,16); same(a,R14,A,LO,'row-next')
    same(a,R12,DI,NE,'err-bad')
    a.end(f)

    # Walk the complete parent chain. Never trust offsets, lengths or path
    # components merely because the checksum matched.
    f=a.begin('walk',[B,SI,DI],2)
    a.mov(B,C); a.imm(SI,1); a.ripLoad(DI,'revision')
    a.ripAddress(C,'parent-hash'); a.imm(D,0); a.imm(R8,32); a.imported('memset')
    a.mark('walk-next'); same(a,SI,DI,HI,'walk-done')
    a.mov(C,SI); a.call('load-revision')
    a.branch(B,NE,1,'walk-no-log')
    a.ripLoad(A,'previous'); a.mov(D,SI); a.load(R8,A,16); a.lea(R9,A,80)
    say(a,'r%I64u files=%I64u %s\n')
    a.mark('walk-no-log')
    a.branch(B,NE,2,'walk-not-export')
    a.mov(C,SI); a.call('export-one')
    a.mark('walk-not-export')
    a.branch(B,NE,3,'walk-advance')
    a.ripLoad(A,'requested'); same(a,A,SI,EQ,'walk-done')
    a.mark('walk-advance'); a.addI(SI,1); a.jump('walk-next')
    a.mark('walk-done'); a.end(f)

def track(a):
    # RCX first argument index, RDX=1 when committing, else report missing.
    f=a.begin('gather',[B,SI,DI,R12,R13,R14,R15],12)
    a.mov(R15,C); a.store(SP,72,D); a.ripLoad(B,'next'); a.ripLoad(SI,'previous')
    a.ripLoad(R12,'argc'); a.sub(R12,R15); a.store(SP,64,R12)
    a.nonzero(R12,'gather-list')
    a.load(R12,SI,16); a.zero(R12,'err-empty')
    a.mark('gather-list'); a.branch(R12,HI,MAX_FILES,'err-limit')
    a.imm(R13,0); a.imm(R14,DATA); a.lea(DI,B,HEAD)
    a.mark('gather-next'); a.load(A,SP,64); a.zero(A,'gather-reuse')
    a.mov(C,R15); a.add(C,R13); a.call('arg-at')
    a.mov(C,A); a.lea(D,DI,16); a.imm(R8,512); a.call('utf8')
    a.lea(C,DI,16); a.call('canon'); a.jump('gather-name')
    a.mark('gather-reuse')
    a.mov(D,R13); a.mulI(D,ROW); a.add(D,SI); a.addI(D,HEAD+16)
    a.lea(C,DI,16); a.imm(R8,512); a.imported('memcpy')
    a.mark('gather-name')
    a.mov(C,B); a.lea(D,DI,16); a.mov(R8,R13); a.call('find'); a.nonzero(A,'err-duplicate')
    a.lea(C,DI,16); a.imm(D,1); a.call('path'); a.mov(C,A)
    a.mov(D,B); a.add(D,R14); a.imm(R8,DATA+CAP); a.sub(R8,R14)
    a.call('read-file'); a.branch(A,NE,-1,'gather-got')
    a.load(D,SP,72); a.nonzero(D,'err-read')
    a.store(DI,0,A); a.store(DI,8,R14); a.jump('gather-step')
    a.mark('gather-got'); a.store(DI,0,A); a.store(DI,8,R14); a.add(R14,A)
    a.mark('gather-step'); a.addI(DI,ROW); a.addI(R13,1); same(a,R13,R12,LO,'gather-next')
    a.store(B,16,R12); a.store(B,24,R14); a.end(f)

    # Return number of changes. A supplied list is the next entire snapshot.
    f=a.begin('compare',[B,SI,DI,R12,R13,R14,R15],8)
    a.ripLoad(B,'previous'); a.ripLoad(SI,'next')
    a.imm(R15,0); a.lea(DI,SI,HEAD); a.load(R12,SI,16)
    a.mark('compare-next')
    a.mov(C,B); a.lea(D,DI,16); a.load(R8,B,16); a.call('find')
    a.mov(R13,A); a.load(A,DI); a.branch(A,EQ,-1,'compare-missing')
    a.zero(R13,'compare-added')
    a.lea(C,R13,16); a.lea(D,DI,16); a.imported('strcmp'); a.nonzero(A,'compare-case')
    a.load(C,R13,8); a.add(C,B); a.load(D,DI,8); a.add(D,SI)
    a.load(R8,R13); a.load(A,DI); same(a,R8,A,NE,'compare-modified')
    a.imported('memcmp'); a.zero(A,'compare-step')
    a.mark('compare-modified')
    a.lea(D,DI,16); say(a,'M %s\n'); a.addI(R15,1)
    a.ripLoad(A,'detail'); a.zero(A,'compare-step')
    a.load(C,R13,8); a.add(C,B); a.load(D,DI,8); a.add(D,SI)
    a.load(R8,R13); a.load(R9,DI); a.imm(R14,0)
    a.mark('diff-scan'); same(a,R14,R8,GE,'diff-print'); same(a,R14,R9,GE,'diff-print')
    a.loadByte(R10,C); a.loadByte(R11,D); same(a,R10,R11,NE,'diff-print')
    a.addI(R14,1); a.addI(C,1); a.addI(D,1); a.jump('diff-scan')
    a.mark('diff-print'); a.mov(D,R14); say(a,'  byte=%I64u old=%I64u new=%I64u\n'); a.jump('compare-step')
    for label,prefix in [('added','A'),('missing','!'),('case','M')]:
        a.mark('compare-'+label); a.lea(D,DI,16); say(a,prefix+' %s\n'); a.addI(R15,1); a.jump('compare-step')
    a.mark('compare-step'); a.addI(DI,ROW); a.subI(R12,1); a.jumpIf(NE,'compare-next')
    a.lea(DI,B,HEAD); a.load(R12,B,16)
    a.mark('removed-next'); a.zero(R12,'compare-end')
    a.mov(C,SI); a.lea(D,DI,16); a.load(R8,SI,16); a.call('find'); a.nonzero(A,'removed-step')
    a.lea(D,DI,16); say(a,'D %s\n'); a.addI(R15,1)
    a.mark('removed-step'); a.addI(DI,ROW); a.subI(R12,1); a.jump('removed-next')
    a.mark('compare-end'); a.mov(A,R15); a.end(f)

    f=a.begin('commit',[B,SI,DI],9)
    a.ripLoad(B,'next'); a.ripLoad(SI,'revision'); a.addI(SI,1)
    a.branch(SI,HI,99999999,'err-limit')
    immstore(a,B,0,MAGIC); a.store(B,8,SI)
    # GetSystemTimeAsFileTime, 100 ns since 1601 -> seconds since 1970.
    a.lea(C,SP,72); a.imported('GetSystemTimeAsFileTime'); a.load(A,SP,72)
    a.imm(C,116444736000000000); a.sub(A,C); a.imm(C,10000000); a.divide(C); a.store(B,32,A)
    a.lea(C,B,40); a.ripAddress(D,'parent-hash'); a.imm(R8,32); a.imported('memcpy')
    a.imm(C,2); a.call('arg-at'); a.mov(C,A); a.lea(D,B,80); a.imm(R8,1024); a.call('utf8')
    a.store(B,72,A); a.lea(C,B,80); a.mov(D,A); a.call('msg-check')
    a.load(DI,B,24); digest(a,B,DI)
    a.mov(C,B); a.add(C,DI); a.ripAddress(D,'digest'); a.imm(R8,32); a.imported('memcpy')
    a.mov(C,SI); a.call('rev-path'); a.mov(C,A); a.mov(D,B); a.lea(R8,DI,32); a.call('write-new')
    a.mov(D,SI); a.load(R8,B,16); say(a,'committed r%I64u files=%I64u\n'); a.end(f)
