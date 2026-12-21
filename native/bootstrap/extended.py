"""Shared typed ABI for x64 applications using argv, streams and local files.

Code is generated offline. Only the entry points, memory ranges and system
services differ between the Windows and Linux variants. No dynamic loader
or language runtime is added to ordinary programs.
"""
from x64 import *
from target import PACKED_RANGES,PROLOGUE,EPILOGUE,RAW_END,MAX_IMAGE,POOL,ARRAY,LEGACY_ROWS,LAYOUT_ROWS,ROW_BYTES
from functools import lru_cache
from struct import pack_into
from elf import Linux,elf_header,put32,PAGE,TEXT,R,W,X
from text import strings,CACHE_BYTES
import pe,program,elf,collection
M=1<<20
FLOOR=524288
POS=FLOOR+168
NARGS=FLOOR+184
FIRST=24576
GLOBALS={'slab':16*M,'index-store':48*M,'stdin-store':52*M,'argv-store':58*M,
         'file-store':75*M,'path-store':81*M,'argv-table':82*M,'input-chunk':83*M,'text-cache':83*M+65536}
WORK_BYTES=84*M
OPTIONS=768
ERRORS={
    'R001':'division by zero','R004':'call stack limit reached','R006':'code point index out of range',
    'R007':'array index out of range','R008':'assertion failed','R011':'expected redirected input',
    'R012':'text byte limit exceeded','R013':'invalid UTF-8 input','R014':'text storage exhausted',
    'R015':'invalid scalar range','R016':'stream read failed','R017':'invalid Unicode scalar',
    'R018':'expected an ordinary local file name','R019':'local file operation failed',
    'R020':'argument index out of range','R021':'incompatible stream access'}
class Windows(Assembler):
    def literal_bytes(self,raw): return self.blob(self.unique(),raw)
    def message(self,value,fd=1):
        raw=value.replace('\n','\r\n').encode()
        self.ripAddress(C,self.literal_bytes(raw)); self.imm(D,len(raw)); self.imm(R8,fd); self.call('write')
    def quit(self,code): self.imm(C,code); self.imported('ExitProcess'); self.emit(0xcc)

def startup(a,linux,owners):
    if linux:
        a.mark('entry'); a.mov(B,SP); a.subI(SP,384)
        a.load(R12,B); a.addI(B,16)
    else:
        f=a.begin('entry',[B,SI,DI,R12,R13,R14,R15],44)
        a.imm(A,0); a.store(SP,288,A); a.lea(A,SP,288); a.store(SP,32,A)
        a.lea(C,SP,264); a.lea(D,SP,272); a.lea(R8,SP,280); a.imm(R9,0)
        a.imported('__wgetmainargs'); a.nonzero(A,'argc-error')
        a.load32(R12,SP,264); a.load(B,SP,272); a.addI(B,8)
    a.lea(R15,SP,-FLOOR); a.imm(A,0)
    for off in range(64,256,8): a.store(SP,off,A)
    a.ripAddress(A,'slab'); a.store(SP,144,A)
    a.ripAddress(SI,'options')
    a.subI(R12,1); a.branch(R12,cc.above,64,'argc-error'); a.store(SP,184,R12)
    a.load32(A,SI,16); a.nonzero(A,'argc-ok')
    a.load32(A,SI,0); a.cmp(A,R12); a.jumpIf(cc.notEqual,'argc-error')
    a.mark('argc-ok'); a.ripAddress(R13,'argv-store'); a.ripAddress(R14,'argv-table'); a.imm(DI,0)
    a.mark('decode-args'); a.cmp(DI,R12); a.jumpIf(cc.aboveEqual,'ready')
    # Keep room for a maximal 1 MiB argument and the scalar array.
    a.ripAddress(A,'argv-store'); a.addI(A,11*M); a.cmp(R13,A); a.jumpIf(cc.above,'arg-error')
    a.load(C,B); a.mov(D,R13); a.call('read-argument'); a.store(R14,0,R13)
    a.load32(A,SI,16); a.nonzero(A,'next-argument')
    a.mov(A,R13); a.load32(C,SI,4); a.nonzero(C,'save-arg')
    a.mov(C,R13); a.call('parse-number')
    a.mark('save-arg'); a.mov(C,DI); a.mulI(C,8); a.add(C,SP); a.store(C,64,A)
    a.mark('next-argument'); a.load32(A,R13,0); a.load32(C,R13,4)
    a.mulI(C,4); a.add(R13,A); a.add(R13,C); a.addI(R13,8)
    a.addI(DI,1); a.addI(B,8); a.addI(R14,8); a.jump('decode-args')
    def main():
        for i,r in enumerate(args): a.load(r,SP,64+i*8)
        a.call('user-main')
    a.mark('ready'); a.load32(A,SI,12); a.zero(A,'measure')
    a.imm(A,1); a.store(SP,136,A); main()
    a.imm(A,0); a.store(SP,136,A); a.store(SP,152,A)
    if owners: a.store(SP,collection.USED-FLOOR,A)
    # Reset the scalar offset cache. It can refer to a reused text record.
    a.store(SP,160+16,A); a.store(SP,192,A)
    a.ripAddress(C,'text-cache'); a.imm(D,CACHE_BYTES)
    a.mark('reset-text-index'); a.store(C,0,A); a.addI(C,8); a.subI(D,8)
    a.jumpIf(cc.notEqual,'reset-text-index')
    if not linux:
        a.lea(C,SP,120); a.imported('QueryPerformanceFrequency'); a.zero(A,'clock-error')
    a.call('now'); a.store(SP,96,A)
    a.mark('measure'); main(); a.store(SP,104,A)
    a.load32(A,SI,12); a.zero(A,'result')
    a.call('now'); a.load(C,SP,96); a.sub(A,C); a.store(SP,112,A)
    a.mark('result'); a.load32(A,SI,8); a.nonzero(A,'timing')
    a.load(C,SP,104); a.call('print-int')
    a.mark('timing'); a.load32(A,SI,12); a.zero(A,'complete')
    a.load(C,SP,112); a.imm(R8,1); a.call('decimal'); a.message(' ')
    if linux: a.imm(C,1000000000)
    else: a.load(C,SP,120)
    a.call('print-int')
    a.mark('complete'); a.quit(0)
    for label,msg in [('argc-error','R002 wrong argument count'),('arg-error','R009 invalid Unicode argument'),
                      ('number-error','R003 expected signed i64'),('clock-error','R005 clock unavailable')]:
        a.mark(label); a.message(msg+'\n',2); a.quit(2)
    a.mark('write-error'); a.quit(2)
    if not linux: a.end(f,False)
    f=a.begin('now',[SI,DI],4)
    if linux:
        a.imm(DI,1); a.lea(SI,SP,32); a.syscall(228); a.nonzero(A,'clock-error')
        a.load(A,SP,32); a.mulI(A,1000000000); a.load(C,SP,40); a.add(A,C)
    else:
        a.lea(C,SP,32); a.imported('QueryPerformanceCounter'); a.zero(A,'clock-error'); a.load(A,SP,32)
    a.end(f)
    f=a.begin('read-argument',[B,SI,DI],5)
    a.mov(B,D); a.mov(SI,C)
    if linux:
        a.lea(DI,B,8)
        a.mark('argv-bytes'); a.loadByte(A,SI); a.zero(A,'argv-done')
        a.lea(R10,B,M+8); a.cmp(DI,R10); a.jumpIf(cc.aboveEqual,'arg-error')
        a.storeByte(DI,0,A); a.addI(SI,1); a.addI(DI,1); a.jump('argv-bytes')
        a.mark('argv-done'); a.sub(DI,B); a.subI(DI,8); a.mov(A,DI)
    else:
        a.imm(C,65001); a.imm(D,128); a.mov(R8,SI); a.imm(R9,-1)
        a.lea(A,B,8); a.store(SP,32,A); a.arg(5,M+1); a.arg(6,0); a.arg(7,0)
        a.imported('WideCharToMultiByte'); a.zero(A,'arg-error'); a.subI(A,1)
    a.store32(B,0,A); a.mov(C,B); a.call('decode'); a.zero(A,'arg-error'); a.end(f)
    f=a.begin('parse-number',[B,SI,DI])
    a.mov(B,C); a.load32(R8,B); a.addI(B,8); a.add(R8,B); a.imm(SI,0); a.imm(DI,0)
    a.cmp(B,R8); a.jumpIf(cc.equal,'number-error')
    a.loadByte(A,B); a.branch(A,cc.notEqual,45,'digits')
    a.addI(B,1); a.imm(DI,1); a.cmp(B,R8); a.jumpIf(cc.equal,'number-error')
    a.mark('digits'); a.loadByte(A,B); a.subI(A,48); a.branch(A,cc.above,9,'number-error')
    a.imm(R10,-922337203685477580); a.cmp(SI,R10); a.jumpIf(cc.less,'number-error')
    a.jumpIf(cc.notEqual,'accumulate'); a.lea(R11,DI,7); a.cmp(A,R11); a.jumpIf(cc.above,'number-error')
    a.mark('accumulate'); a.mulI(SI,10); a.sub(SI,A); a.addI(B,1); a.cmp(B,R8); a.jumpIf(cc.below,'digits')
    a.mov(A,SI); a.nonzero(DI,'num-finish'); a.neg(A)
    a.mark('num-finish'); a.end(f)

def diagnostics(a,owners):
    # Non-returning branches use an ordinary aligned frame before system calls.
    errors=ERRORS | collection.ERRORS if owners else ERRORS
    for code,msg in errors.items():
        f=a.begin('fault-'+code,[B,SI,DI])
        a.mov(B,C); a.message(code+' ',2)
        a.mov(A,B); a.imm(R10,100000000000000); a.divide(R10)
        line=a.unique(); a.mov(B,D); a.zero(A,line)
        a.mov(C,A); a.imm(R8,2); a.call('decimal'); a.message(':',2)
        a.mark(line); a.mov(A,B); a.imm(R10,10000000); a.divide(R10)
        a.mov(B,D); a.mov(C,A); a.imm(R8,2); a.call('decimal'); a.message(':',2)
        a.mov(C,B); a.imm(R8,2); a.call('decimal'); a.message(' '+msg+'\n',2)
        a.quit(2); a.end(f,False)

def output(a,linux):
    if linux: elf.memory(a); elf.output(a)
    else:
        f=a.begin('write',[B,SI,DI],3)
        a.mov(SI,C); a.mov(DI,D); a.mov(C,R8); a.neg(C); a.subI(C,10)
        a.imported('GetStdHandle'); a.mov(B,A)
        a.mark('write-next'); a.zero(DI,'write-done')
        a.mov(C,B); a.mov(D,SI); a.mov(R8,DI); a.lea(R9,SP,40); a.arg(4,0)
        a.imported('WriteFile'); a.zero(A,'write-error'); a.load32(A,SP,40); a.zero(A,'write-error')
        a.add(SI,A); a.sub(DI,A); a.jump('write-next')
        a.mark('write-done'); a.end(f)
        elf.decimal(a)
    for ty in ['int','bool','str']:
        f=a.begin('print-'+ty); end=a.unique()
        a.load(A,R15,FLOOR+136); a.nonzero(A,end)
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
    if linux:
        f=a.begin('os:calloc')
        a.branch(D,cc.notEqual,4,'alloc-error'); a.branch(C,cc.above,M,'alloc-error')
        a.ripAddress(A,'index-store'); a.jump('alloc-end')
        a.mark('alloc-error'); a.imm(A,0); a.mark('alloc-end'); a.end(f)

def input_services(a,linux):
    # read-some(handle,buffer,capacity) -> nonnegative short count or -1.
    f=a.begin('read-some',[DI,SI],4)
    if linux:
        a.mov(DI,C); a.mov(SI,D); a.mov(D,R8)
        a.mark('read-retry'); a.syscall(0); a.branch(A,cc.equal,-4,'read-retry')
    else:
        a.lea(R9,SP,40); a.arg(4,0); a.imported('ReadFile'); a.nonzero(A,'read-done')
        a.imported('GetLastError'); a.branch(A,cc.notEqual,109,'read-failed')
        a.imm(A,0); a.jump('read-end')
        a.mark('read-failed'); a.imm(A,-1); a.jump('read-end')
        a.mark('read-done'); a.load32(A,SP,40); a.mark('read-end')
    a.end(f)
    f=a.begin('stdin-handle',[],2)
    if linux: a.imm(A,0)
    else:
        a.imm(C,-10); a.imported('GetStdHandle'); a.store(SP,32,A)
        a.mov(C,A); a.lea(D,SP,40); a.imported('GetConsoleMode'); a.zero(A,'redirected')
        a.load(C,R15,POS); a.call('fault-R011'); a.mark('redirected'); a.load(A,SP,32)
    a.end(f)
    f=a.begin('read-all',[B,SI,DI,R12])
    a.mov(DI,C); a.mov(B,D); a.lea(SI,B,8); a.imm(R12,0)
    a.mark('more-input'); a.mov(C,DI); a.mov(D,SI); a.imm(R8,M+1); a.sub(R8,R12); a.call('read-some')
    a.branch(A,cc.less,0,'input-bad'); a.zero(A,'input-eof')
    a.add(R12,A); a.branch(R12,cc.above,M,'input-over')
    a.add(SI,A); a.jump('more-input')
    a.mark('input-eof'); a.store32(B,0,R12); a.mov(C,B); a.call('decode'); a.zero(A,'input-invalid')
    a.end(f)
    f=a.begin('stdin-text')
    a.load(A,R15,FLOOR+160); a.nonzero(A,'stdin-end')
    a.load(A,R15,FLOOR+200); a.nonzero(A,'stream-conflict')
    a.call('stdin-handle'); a.mov(C,A); a.ripAddress(D,'stdin-store'); a.call('read-all')
    a.store(R15,FLOOR+160,A); a.mark('stdin-end'); a.end(f)
    f=a.begin('copy-record',[B,SI,DI])
    a.mov(B,C); a.load32(C,B,0); a.load32(D,B,4); a.lea(SI,C,8); a.mulI(D,4); a.add(SI,D)
    a.load32(D,B,4); a.call('allocate-text')
    a.mov(DI,A); a.mov(C,A); a.mov(D,B); a.mov(R8,SI); a.imported('memcpy'); a.mov(A,DI); a.end(f)
    # Stream exact LF-terminated lines (including the LF). Empty str is EOF.
    # A fixed 4 KiB input block, <= 1 MiB per record, 32 MiB cumulative arena.
    f=a.begin('read-line',[B,SI,DI,R12,R13])
    a.load(A,R15,FLOOR+160); a.nonzero(A,'stream-conflict')
    a.imm(A,1); a.store(R15,FLOOR+200,A)
    a.ripAddress(B,'file-store'); a.lea(SI,B,8); a.ripAddress(DI,'input-chunk')
    a.load(R12,R15,FLOOR+208); a.load(R13,R15,FLOOR+216)
    a.mark('line-loop'); a.cmp(R12,R13); a.jumpIf(cc.below,'line-byte')
    a.load(A,R15,FLOOR+224); a.nonzero(A,'line-eof')
    a.call('stdin-handle'); a.mov(C,A); a.mov(D,DI); a.imm(R8,4096); a.call('read-some')
    a.branch(A,cc.less,0,'input-bad'); a.mov(R13,A); a.imm(R12,0); a.nonzero(A,'line-byte')
    a.imm(A,1); a.store(R15,FLOOR+224,A); a.jump('line-eof')
    a.mark('line-byte'); a.lea(A,B,M+8); a.cmp(SI,A); a.jumpIf(cc.aboveEqual,'input-over')
    a.mov(C,DI); a.add(C,R12); a.loadByte(A,C); a.addI(R12,1)
    a.storeByte(SI,0,A); a.addI(SI,1); a.branch(A,cc.notEqual,10,'line-loop')
    a.mark('line-eof'); a.store(R15,FLOOR+208,R12); a.store(R15,FLOOR+216,R13)
    a.sub(SI,B); a.subI(SI,8); a.store32(B,0,SI); a.mov(C,B); a.call('decode')
    a.zero(A,'input-invalid'); a.mov(C,B); a.call('copy-record'); a.end(f)
    for label,code in [('input-over','R012'),('input-invalid','R013'),('input-bad','R016'),
                       ('stream-conflict','R021')]:
        a.mark(label); a.load(C,R15,POS); a.call('fault-'+code); a.emit(0xcc)

def program_code(linux,owners=False):
    from localio import services
    a=Linux() if linux else Windows()
    startup(a,linux,owners); diagnostics(a,owners); output(a,linux); input_services(a,linux)
    program.utf8(a); strings(a,indexed=True); services(a,linux,owners)
    assert a.pos<FIRST
    return a

LABELS={5:'equal',8:'print-int',11:'print-bool',14:'print-str',17:'dynamic-text',
        20:'host',26:'fault-R001',29:'fault-R004',32:'fault-R006',35:'fault-R007',40:'fault-R008'}

@lru_cache(maxsize=2)
def windows_template(owners=False):
    a=program_code(False,owners)
    space=WORK_BYTES + (collection.BYTES if owners else 0)
    # The normal linker will shrink file size and exception directory after
    # lowering. Constant sections retain fixed addresses across both passes.
    helpers=len(a.functions)
    a.bytes.extend(bytes([144])*(4*M-a.pos))
    a.symbols['user-main']=FIRST
    frame=Assembler()
    f=frame.begin('user',[B,SI,DI,R12,R13,R14,BP],128)
    for dst,src in zip(f.saved,args): frame.mov(dst,src)
    frame.end(f)
    assert frame.bytes==PROLOGUE+EPILOGUE
    extra=dict(sections=[])
    def prepare(asm,data,ext,dirs,pdata):
        ext['options']=OPTIONS
        info=bytes([1,f.prolog,len(f.unwind)//2,0])+f.unwind
        uw=data.put(info+bytes((-len(info))%4),4)
        # Keep the pool RVA independent of the count. The placeholder
        # supplies the common unwind RVA, the linker sizes the file table.
        extra['unwind_size']=12*(helpers+PACKED_RANGES)
        pdata.extend(bytes(8)+u32(uw))
        rva=align(align(data.rva+len(data.raw),PAGE)+extra['unwind_size'],PAGE)+PAGE
        extra['sections']=[('.gstr',rva,bytes(POOL),0x40000040,0),
            ('.garr',rva+POOL,bytes(ARRAY),0x40000040,0),
            ('.gwork',rva+POOL+ARRAY,b'',0xc0000080,space)]
        if owners: ext['collection-store']=rva+POOL+ARRAY+WORK_BYTES
        for key,off in GLOBALS.items(): ext[key]=rva+POOL+ARRAY+off
    def finish(h,body,ext,prva):
        # Only the extended application format uses these slots.
        assert h[OPTIONS:OPTIONS+24]==bytes(24)
    extra.update(prepare=prepare,finish=finish)
    image=pe.build(a,'GYEOL-EXT14',extra=extra)
    def word(p): return int.from_bytes(image[p:p+4],'little')
    assert len(image)<=MAX_IMAGE and word(452)==RAW_END
    assert word(292)==12*(helpers+1) and word(572)==len(image)-POOL-ARRAY
    shape=[0]*44
    shape[1]=len(image); shape[2]=1024+FIRST
    shape[33]=word(572); shape[34]=word(564)-3072
    shape[36]=word(604)-3072; shape[37]=POOL; shape[38]=word(612)
    shape[39]=word(644)-3072; shape[41]=RAW_END; shape[42]=helpers
    shape[43]=word(492)+12*helpers
    for k,label in LABELS.items(): shape[k]=1024+a.symbols[label]
    return shape,image[:shape[2]]+image[RAW_END:]

def extend_layout(layout):
    # Two timer selectors for each of shape 149 (ordinary extended I/O)
    # and shape 150 (private collection storage). No collection code or
    # extra reserved bytes in any previously supported program.
    old=LEGACY_ROWS*ROW_BYTES
    extra=(LAYOUT_ROWS-LEGACY_ROWS)*ROW_BYTES
    assert extra==4*ROW_BYTES
    out=bytearray(layout[:old])+bytearray(extra)+layout[old:]
    for i in range(LEGACY_ROWS):
        off=ROW_BYTES*i; put32(out,off,int.from_bytes(out[off:off+4],'little')+extra)
    for owner in (False,True):
        shape,raw=windows_template(owner)
        for i in range(2):
            start=old+ROW_BYTES*(2*int(owner)+i)
            for j,v in enumerate(shape): put32(out,start+4*j,v if j else len(out))
        out.extend(raw)
    shared=int.from_bytes(layout[:4],'little')
    assert out[old+extra:shared+extra]==layout[old:shared]
    return out

@lru_cache(maxsize=2)
def linux_template(owners=False):
    shape,_=windows_template(owners)
    ro=TEXT+shape[34]-1024; work=TEXT+shape[39]-1024
    assert work==ro+24576 and ro%4096==0
    a=program_code(True,owners)
    space=WORK_BYTES + (collection.BYTES if owners else 0)
    ext={'options':516,'user-main':TEXT+FIRST}
    ext.update({k:work+v for k,v in GLOBALS.items()})
    if owners: ext['collection-store']=work+WORK_BYTES
    data=a.data_section(PAGE+a.pos,ext)
    raw=a.resolve(PAGE,ext)+data
    assert PAGE+len(raw)<=TEXT
    h=elf_header(PAGE,[(0,0,PAGE,PAGE,R),(PAGE,PAGE,0,0,R|X),
                         (ro,0,24576,24576,R),(work,0,0,space,R|W)])
    put32(h,512,FIRST)
    out=h+raw+bytearray(TEXT+FIRST-PAGE-len(raw))
    for k,label in LABELS.items():
        pos=TEXT+shape[k]-1024
        assert TEXT<=pos<=TEXT+FIRST-5 and out[pos:pos+5]==bytes(5)
        out[pos]=0xe9; put32(out,pos+1,PAGE+a.symbols[label]-pos-5)
    return bytes(out)

def select_elf_template(a):
    # Only a program that requested extended system services uses this ABI.
    from target import ARENA
    old=program.template(); new=linux_template(False); owned=linux_template(True)
    regular=a.unique(); extended=a.unique(); ready=a.unique()
    a.load(A,R14,ARENA+70*8); a.zero(A,regular)
    a.branch(A,cc.notEqual,2,extended)
    a.ripAddress(D,a.blob('collection-elf-runtime',owned)); a.imm(R8,len(owned)); a.jump(ready)
    a.mark(extended)
    a.ripAddress(D,a.blob('extended-elf-runtime',new)); a.imm(R8,len(new)); a.jump(ready)
    a.mark(regular); a.ripAddress(D,a.blob('elf-runtime',old)); a.imm(R8,len(old))
    a.mark(ready); a.imported('memcpy')
