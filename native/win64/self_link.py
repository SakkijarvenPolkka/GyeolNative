"""Windows-specific bridge between the Gyeol compiler core and the native CLI.

The only compiler input for rebuild is the declared source list. The platform
object contains no language frontend. It must match the digest pinned by the
running compiler. New output is never executed from this process.
"""
from x64 import *
from target import *

GLOBALS={'ctx':0,'input':8,'size':16,'self':24,'workspace':32,'library-size':40,
         'provider':48,'fingerprint':64,'linux':104,'sources':128}

def target_args(a):
    # An explicit trailing target selector belongs only to build/build-many.
    a.branch(SI,cc.below,7,'no-target')
    a.load(C,B,8); a.ripAddress(D,a.wide('build')); a.imported('wcscmp'); a.zero(A,'target-arg')
    a.load(C,B,8); a.ripAddress(D,a.wide('build-many')); a.imported('wcscmp'); a.nonzero(A,'no-target')
    a.mark('target-arg')
    a.mov(A,SI); a.mulI(A,8); a.add(A,B); a.store(SP,584,A); a.load(C,A,-16)
    a.ripAddress(D,a.wide('--target')); a.imported('wcscmp'); a.nonzero(A,'no-target')
    a.subI(SI,2); a.load(A,SP,584); a.load(C,A,-8)
    a.ripAddress(D,a.wide('windows-x64')); a.imported('wcscmp'); a.zero(A,'no-target')
    a.load(A,SP,584); a.load(C,A,-8); a.ripAddress(D,a.wide('linux-x64'))
    a.imported('wcscmp'); a.nonzero(A,'usage')
    a.imm(A,1); a.ripStore('linux',A)
    a.mark('no-target')

def rebuild_args(a):
    target_args(a)
    # Form an in-process argument array for the existing build-many reader.
    # The ordinary command does not obtain access to platform APIs.
    a.load(C,B,8); a.ripAddress(D,a.wide('rebuild')); a.imported('wcscmp')
    a.nonzero(A,'ordinary-command')
    a.branch(SI,cc.notEqual,4,'usage')
    a.load(C,B,16); a.ripAddress(D,a.wide('-o')); a.imported('wcscmp')
    a.nonzero(A,'usage'); a.imm(A,1); a.ripStore('self',A)
    a.load(A,B,24); a.ripAddress(B,'sources'); a.store(B,24,A)
    for i,unit in enumerate(UNITS,4):
        a.ripAddress(A,a.wide(unit.replace('/','\\'))); a.store(B,8*i,A)
    a.imm(SI,len(UNITS)+4)
    a.imm(A,4); a.store(SP,528,A); a.load(A,B,24); a.jump('have-output')
    a.mark('ordinary-command')

def require_abi(a):
    a.ripLoad(A,'self'); a.zero(A,'ordinary-source')
    # The ABI unit is the first physical file, with a synthetic LF after it.
    a.load(A,R14,ARENA+(MEM.A_UNITS+MEM.W_UNITS)*8)
    a.branch(A,cc.notEqual,len(ABI)+1,'abi-error')
    a.mov(C,R12); a.ripAddress(D,'abi-source'); a.imm(R8,len(ABI))
    a.imported('memcmp'); a.nonzero(A,'abi-error')
    a.mark('ordinary-source')
    a.ripLoad(A,'linux'); a.zero(A,'parse-native')
    a.load(D,R14,24); a.add(A,D); a.store(R14,ARENA+MEM.C_ELF_MODE*8,A)
    a.imm(A,0); a.store(R14,24,A)
    a.mark('parse-native')

def link_if_needed(a):
    from program import template
    a.ripLoad(A,'linux'); a.zero(A,'pe-output')
    a.imm(C,1); a.imm(D,MAX_IMAGE); a.imported('calloc'); a.zero(A,'link-error')
    a.ripStore('workspace',A); a.mov(C,A)
    from extended import select_elf_template
    select_elf_template(a)
    a.jump('link-guest')
    a.mark('pe-output')
    a.ripLoad(A,'self'); a.zero(A,'ordinary-target')
    a.call('load-platform'); a.zero(A,'link-error')
    a.mark('link-guest'); a.call('fn:link_self')
    a.branch(A,cc.above,MAX_IMAGE,'link-error')
    a.ripLoad(D,'library-size'); a.cmp(A,D); a.jumpIf(cc.belowEqual,'link-error')
    a.load(C,R14,48); a.nonzero(C,'link-error')
    a.store(R14,16,A); a.mov(R8,A); a.lea(C,R14,64); a.ripLoad(D,'workspace')
    a.imported('memcpy')
    a.mark('ordinary-target')

def bridges(a):
    # Guest functions use R12-R14 as ordinary nonvolatile locals. Each
    # platform gate restores the host's inputs while preserving guest values.
    # R15 is the stack floor shared by all calls.
    for n,name in enumerate(EXPORTS.values()):
        a.mark('fn:'+name)
        if n==0:
            for key,r in (('input',R12),('size',R13),('ctx',R14)): a.ripStore(key,r)
        a.jump('guest:'+name)
    for slot,name in HOST.items():
        f=a.begin('gate:'+name,[R12,R13,R14],0)
        a.ripLoad(R14,'ctx')
        if name=='peek': a.ripLoad(R12,'input'); a.ripLoad(R13,'size')
        a.call('fn:'+name); a.end(f)
    # Ordinarily unreachable compiler arithmetic faults are deterministic.
    f=a.begin('internal-fault')
    a.ripAddress(C,a.literal('{"ok":false,"code":"S501"}\n')); a.imported('printf')
    a.imm(C,1); a.imported('exit'); a.end(f,False)

def platform_io(a):
    f=a.begin('load-platform',[B,SI,DI],10)
    a.imm(C,1); a.imm(D,MAX_IMAGE); a.imported('calloc'); a.zero(A,'pl-bad')
    a.mov(B,A); a.ripStore('workspace',B)
    a.ripAddress(C,a.wide('platform\\windows-x64.gyl'))
    a.imm(D,0x80000000); a.imm(R8,1); a.imm(R9,0); a.arg(4,3); a.arg(5,0x00200080); a.arg(6,0)
    a.imported('CreateFileW'); a.branch(A,cc.equal,-1,'pl-bad')
    a.mov(SI,A); a.mov(C,SI); a.imported('GetFileType'); a.branch(A,cc.notEqual,1,'pl-close')
    a.mov(C,SI); a.lea(D,SP,64); a.imported('GetFileSizeEx'); a.zero(A,'pl-close')
    a.load(DI,SP,64); a.branch(DI,cc.below,1024,'pl-close'); a.branch(DI,cc.above,3145728,'pl-close')
    a.ripStore('library-size',DI)
    a.mov(C,SI); a.mov(D,B); a.mov(R8,DI); a.lea(R9,SP,72); a.arg(4,0)
    a.imported('ReadFile'); a.zero(A,'pl-close')
    a.load32(A,SP,72); a.cmp(A,DI); a.jumpIf(cc.notEqual,'pl-close')
    a.mov(C,SI); a.imported('CloseHandle'); a.zero(A,'pl-bad')
    # Hash the complete target library, including all fixed relocations.
    a.ripAddress(C,'provider'); a.ripAddress(D,a.wide('SHA256'))
    a.imm(R8,0); a.imm(R9,0); a.imported('BCryptOpenAlgorithmProvider'); a.nonzero(A,'pl-bad')
    a.ripLoad(C,'provider'); a.imm(D,0); a.imm(R8,0); a.mov(R9,B)
    a.store(SP,32,DI); a.ripAddress(A,'fingerprint'); a.store(SP,40,A); a.arg(6,32)
    a.imported('BCryptHash'); a.nonzero(A,'pl-bad')
    a.ripAddress(C,'fingerprint'); a.ripAddress(D,'platform-sha256'); a.imm(R8,32)
    a.imported('memcmp'); a.nonzero(A,'pl-bad')
    a.lea(C,B,80); a.ripAddress(D,'fingerprint'); a.imm(R8,32); a.imported('memcpy')
    a.imm(A,1); a.jump('pl-done')
    a.mark('pl-close'); a.mov(C,SI); a.imported('CloseHandle')
    a.mark('pl-bad'); a.imm(A,0); a.mark('pl-done'); a.end(f)

def link_services(a):
    # Internal ABI only. No user source can bind these names to machine code.
    for name in ('object_at','output_at','write_word','move_code'):
        f=a.begin('fn:'+name)
        bad=a.unique(); done=a.unique()
        if name=='object_at':
            a.load(R10,R14,16); a.branch(R10,cc.below,4,bad); a.subI(R10,4)
            a.cmp(C,R10); a.jumpIf(cc.above,bad); a.add(C,R14); a.load32(A,C,64)
        else:
            a.ripLoad(R10,'workspace'); a.zero(R10,bad)
            a.branch(C,cc.above,MAX_IMAGE-4,bad)
            if name=='move_code':
                a.branch(D,cc.below,HEADER_END,bad); a.branch(D,cc.above,MAX_IMAGE,bad)
                a.branch(R8,cc.above,MAX_BODY+128,bad)
                a.ripLoad(R11,'library-size'); a.cmp(C,R11); a.jumpIf(cc.below,bad)
                a.mov(A,C); a.add(A,R8); a.branch(A,cc.above,MAX_IMAGE,bad)
                a.mov(A,D); a.add(A,R8); a.load(R11,R14,16); a.cmp(A,R11); a.jumpIf(cc.above,bad)
                a.add(C,R10); a.add(D,R14); a.addI(D,64); a.imported('memcpy'); a.imm(A,0)
            else:
                a.add(C,R10)
                if name=='output_at': a.load32(A,C)
                else: a.store32(C,0,D); a.imm(A,0)
        a.jump(done); a.mark(bad); a.imm(A,-1); a.store(R14,48,A)
        a.mark(done); a.end(f)
