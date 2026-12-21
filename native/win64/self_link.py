"""Optional reference assembly of the transition host and its private ABI."""
from x64 import *
from target import *

GLOBALS={'ctx':0,'input':8,'size':16,'self':24,'workspace':32,'library-size':40,
         'provider':48,'fingerprint':64,'linux':104,'sources':128}

def target_args(a):
    # An explicit trailing target selector belongs only to build/build-many.
    a.branch(SI,cc.below,6,'no-target')
    a.load(C,B,8); a.ripAddress(D,a.wide('rebuild')); a.imported('wcscmp'); a.zero(A,'target-arg')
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
    # The first read of rebuild only opens the source manifest.
    # The ordinary command does not obtain access to platform APIs.
    a.load(C,B,8); a.ripAddress(D,a.wide('rebuild')); a.imported('wcscmp')
    a.nonzero(A,'ordinary-command')
    a.branch(SI,cc.notEqual,4,'usage')
    a.load(C,B,16); a.ripAddress(D,a.wide('-o')); a.imported('wcscmp')
    a.nonzero(A,'usage'); a.imm(A,1); a.ripStore('self',A)
    a.ripLoad(C,'linux'); a.add(A,C); a.store(R14,ARENA+MEM.C_HOST_KIND*8,A)
    a.load(A,B,24); a.ripAddress(B,'sources'); a.store(B,24,A)
    a.ripAddress(A,a.wide('platform/sources.txt')); a.store(B,32,A)
    a.imm(SI,5)
    a.imm(A,4); a.store(SP,528,A); a.load(A,B,24); a.jump('have-output')
    a.mark('ordinary-command')

def compiler_manifest(a,linux):
    # The native frontend returns the size of the validated list, including
    # the five fixed target inputs. Its names stay in the still-empty image
    # until the last source has been loaded. No synthetic argv allocation.
    a.imm(A,-1); a.store(R14,ARENA+8*MEM.C_HOST_KIND,A)
    a.call('fn:parse_program')
    a.branch(A,cc.lessEqual,len(INPUTS),'abi-error')
    a.branch(A,cc.above,MEM.N_UNITS,'abi-error'); a.mov(SI,A)
    a.load(A,R14,48); a.nonzero(A,'io')
    a.lea(C,R14,64); a.mov(D,R12); a.mov(R8,R13); a.imported('memcpy')
    a.mov(C,R14); a.add(C,R13); a.imm(A,0); a.storeByte(C,64,A)

def compiler_path(a,linux):
    # A = zero-based input index. C receives a path in host encoding.
    # Never index a user-controlled argv with the compiler file count.
    a.load(R10,R14,ARENA+8*MEM.C_UNIT_COUNT); a.subI(R10,len(INPUTS))
    a.cmp(A,R10); a.jumpIf(cc.below,'compiler-unit-path')
    a.sub(A,R10)
    for i,name in enumerate(INPUTS):
        if linux: a.string(C,name)
        else: a.ripAddress(C,a.wide(name))
        a.branch(A,cc.equal,i,'compiler-path-ready')
    a.jump('abi-error')
    a.mark('compiler-unit-path')
    a.mov(C,A); a.mulI(C,MEM.W_UNITS); a.addI(C,MEM.A_UNITS); a.call('fn:get')
    a.branch(A,cc.aboveEqual,SOURCE_CAP,'abi-error')
    a.lea(R9,R14,64); a.add(R9,A); a.lea(C,R14,UNWIND_BUFFER); a.mov(R8,C)
    a.imm(R10,4096)
    a.mark('compiler-path-char')
    a.loadByte(A,R9); a.branch(A,cc.belowEqual,13,'compiler-path-end')
    if linux: a.storeByte(R8,0,A)
    else: a.store16(R8,0,A)
    a.addI(R8,1 if linux else 2); a.addI(R9,1); a.subI(R10,1)
    a.jumpIf(cc.notEqual,'compiler-path-char'); a.jump('abi-error')
    a.mark('compiler-path-end')
    a.imm(A,0); a.store16(R8,0,A)
    a.mark('compiler-path-ready')

def compiler_boundary(a):
    a.load(C,R14,ARENA+8*MEM.C_UNIT_COUNT); a.subI(C,len(INPUTS))
    a.store(R14,ARENA+8*MEM.C_UNIT_COUNT,C)
    a.mulI(C,MEM.W_UNITS); a.addI(C,MEM.A_UNITS); a.call('fn:get')
    a.store(R14,ARENA+8*MEM.C_HOST_SOURCE,A)

def require_abi(a):
    a.ripLoad(A,'self'); a.zero(A,'ordinary-source')
    # The ABI unit is the first physical file, with a synthetic LF after it.
    a.imm(C,MEM.A_UNITS+MEM.W_UNITS); a.call('fn:get')
    a.branch(A,cc.notEqual,len(ABI)+1,'abi-error')
    a.mov(C,R12); a.ripAddress(D,'abi-source'); a.imm(R8,len(ABI))
    a.imported('memcmp'); a.nonzero(A,'abi-error')
    compiler_boundary(a)
    a.jump('parse-native')
    a.mark('ordinary-source')
    a.ripLoad(A,'linux'); a.zero(A,'parse-native')
    a.load(D,R14,24); a.add(A,D); a.store(R14,ARENA+MEM.C_ELF_MODE*8,A)
    a.imm(A,0); a.store(R14,24,A)
    a.mark('parse-native')

def link_if_needed(a):
    from program import template
    a.ripLoad(A,'self'); a.nonzero(A,'source-link')
    a.ripLoad(A,'linux'); a.zero(A,'ordinary-target')
    a.imm(C,1); a.imm(D,MAX_IMAGE); a.imported('calloc'); a.zero(A,'link-error')
    a.ripStore('workspace',A); a.mov(C,A)
    from extended import select_elf_template
    select_elf_template(a)
    a.jump('link-guest')
    a.mark('source-link')
    a.ripStore('size',R13)
    a.imm(C,1); a.imm(D,MAX_IMAGE); a.imported('calloc'); a.zero(A,'link-error')
    a.ripStore('workspace',A)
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
            a.load(A,R14,ARENA+MEM.C_HOST_SOURCE*8); a.zero(A,'full-source')
            a.ripStore('size',A); a.mark('full-source')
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
