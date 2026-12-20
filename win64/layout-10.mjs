// Compact legacy targets are preserved for small programs. Ten more templates
// use the same ABI with consecutive 32-byte-aligned functions of measured size.
import assert from 'node:assert/strict';
import {Assembler,A,B,BP,C,D,SI,DI,SP,R8,R9,R10,R11,R12,R13,R14,args,cc} from '../bootstrap/x64.mjs';
import {makePE,textRoom} from './large-pe-10.mjs';
import {emitEntry} from '../bootstrap/runtime.mjs';
import {targets as previousTargets,instructions as previousOps,SLOT_COUNT,SHAPE_SIZE,
  SHAPES as OLD_SHAPES,OP_COUNT as PREVIOUS_OPS} from './layout-9.mjs';
export {SLOT_COUNT,SHAPE_SIZE};
export const MAX_IMAGE=textRoom+65536, SHAPES=250, OP_COUNT=1121;
export const MAX_FUNCS=256, MAX_BODY=65536, RAW_END=textRoom+1024;
export const POOL_SIZE=16384, ARRAY_SIZE=8192;
export const prologue=Buffer.from('535657415441554156554881ec200400004889cb4889d64c89c74d89cc','hex');
export const epilogue=Buffer.from('4881c4200400005d415e415d415c5f5e5bc3','hex');
const saved=[B,SI,DI,R12,R13,R14,BP];
export const FRAME_STEP=1056 + 8*saved.length + 8;
assert.equal(FRAME_STEP,1120);
// Compute a slice with (RSP - R15) * SCALE. The last frame still has
// 128 bytes of stack slack, with no need to grow the native call frame.
const SCALE=32, STACK_BUDGET=512*1024, WORK_BYTES=STACK_BUDGET*SCALE;
export const FRAME_WORDS=FRAME_STEP*SCALE/8;
const WORK_SLOT=32+(32+95)*8;    // final temporary, outside the depth budget
assert.equal(FRAME_WORDS,4480);
assert.equal(WORK_SLOT,1048);
assert.equal(STACK_BUDGET%FRAME_STEP,128);
assert.equal(WORK_BYTES,16*1024*1024);

// RCX packs the 1-based operator position as line * 10000000 + column.
// Given a 1 MiB source, at most seven digits are needed for either.
// Form one bounded message on the stack and write to standard error.
// No format-string interpretation or extra DLL dependency.
function emitFault(a,code='R001') {
  const messages={R001:' division by zero',R004:' call stack limit reached',R006:' code point index out of range',
    R007:' array index out of range',R008:' assertion failed'};
  const f=a.begin('fault-'+code,[],8);
  assert.ok(f.size>=96);
  const suffix=Buffer.from(messages[code]+'\n','ascii');
  const tail=Buffer.alloc(Math.ceil(suffix.length/8)*8);
  assert.ok(64+tail.length<=f.size);
  tail.set(suffix);
  for(let i=0;i<tail.length;i+=8){
    a.imm(R10,tail.readBigUInt64LE(i));
    a.store(SP,64+i,R10);
  }
  a.mov(A,C);
  a.imm(R10,10000000);
  a.divide(R10);
  a.mov(R8,A);                     // line
  a.mov(A,D);                      // column
  a.imm(R10,10);
  a.lea(R11,SP,64);                // start of suffix
  function prependDigits() {
    const loop=a.unique();
    a.mark(loop);
    a.divide(R10);
    a.addI(D,48);
    a.subI(R11,1);
    a.mem([0x88],D,R11,0,false);    // mov byte ptr [r11], dl
    a.test(A);
    a.jumpIf(cc.notEqual,loop);
  }
  prependDigits();
  a.subI(R11,1);
  a.imm(D,58);
  a.mem([0x88],D,R11,0,false);
  a.mov(A,R8);
  prependDigits();
  a.subI(R11,5);                   // cursor is at least rsp+44
  a.imm(D,Buffer.from(code).readUInt32LE());
  a.mem([0x89],D,R11,0,false);
  a.imm(D,32);
  a.mem([0x88],D,R11,4,false);
  a.imm(C,2);
  a.mov(D,R11);
  a.lea(R8,SP,64+suffix.length);
  a.sub(R8,R11);
  a.imported('_write');
  a.imm(C,2);
  a.imported('exit');
  a.end(f,false);
  return f.start;
}

// Add one read-only, non-executable data section at the next page. The
// base PE already has room for both headers. No absolute data reference
// is stored in the image. RIP-relative address generation works under ASLR.
function appendPoolHeader(bytes,table,opt,name,size,extra) {
  const count=bytes.readUInt16LE(opt-18);
  assert.ok(count===4 || count===5);
  assert.equal(bytes.readUInt32LE(opt+32),4096);
  assert.equal(bytes.readUInt32LE(opt+36),512);
  assert.equal(size%4096,0);
  assert.equal(extra%4096,0);
  assert.equal(bytes.length%512,0);
  const p=table+count*40;
  assert.ok(p+40<=bytes.readUInt32LE(opt+60));
  assert.ok(bytes.subarray(p,p+40).every(b=>b===0));
  const rva=bytes.readUInt32LE(opt+56);
  assert.equal(rva%4096,0);
  bytes.writeUInt16LE(count+1,opt-18);
  bytes.writeUInt32LE(rva+size,opt+56);
  bytes.writeUInt32LE(bytes.readUInt32LE(opt+8)+size,opt+8);
  bytes.write(name,p,'ascii');
  bytes.writeUInt32LE(size,p+8);
  bytes.writeUInt32LE(rva,p+12);
  bytes.writeUInt32LE(size,p+16);
  bytes.writeUInt32LE(bytes.length+extra,p+20);
  bytes.writeUInt32LE(0x40000040,p+36); // initialized data, read only
  // Cursor and branch patches use file offsets inside .text. Translate
  // the pool's RVA into that coordinate system for a disp32 calculation.
  return rva-bytes.readUInt32LE(table+12)+bytes.readUInt32LE(table+20);
}

// Windows maps this zero-filled, read/write, non-executable section.
// It occupies virtual address space only and has no raw file payload.
function appendWorkSection(bytes,table,opt) {
  const count=bytes.readUInt16LE(opt-18);
  assert.ok(count===5 || count===6);
  const p=table+count*40;
  assert.ok(p+40<=bytes.readUInt32LE(opt+60));
  assert.ok(bytes.subarray(p,p+40).every(v=>v===0));
  assert.equal(bytes.readUInt32LE(opt+12),0);
  const rva=bytes.readUInt32LE(opt+56);
  assert.equal(rva%4096,0);
  bytes.writeUInt16LE(count+1,opt-18);
  bytes.writeUInt32LE(WORK_BYTES,opt+12);
  bytes.writeUInt32LE(rva+WORK_BYTES,opt+56);
  bytes.write('.gwork',p,'ascii');
  bytes.writeUInt32LE(WORK_BYTES,p+8);
  bytes.writeUInt32LE(rva,p+12);
  bytes.writeUInt32LE(0xc0000080,p+36);
  return rva-bytes.readUInt32LE(table+12)+bytes.readUInt32LE(table+20);
}

function largeImage(arity,timed){
  const a=new Assembler();
  emitEntry(a,arity,timed);
  const traps=['R001','R004','R006','R007','R008'].map(code=>emitFault(a,code));
  while(a.pos%32) a.emit(0x90);
  const first=a.pos, helpers=a.functions.length;
  // Only the first entry point and the unwind records survive. The native
  // linker replaces begin/end RVAs and reduces the exception directory.
  for(let i=0;i<MAX_FUNCS;i++){
    const f=a.begin(i===0?'fn:main':'user'+i,saved,32+96);
    assert.equal(f.size+8*saved.length+8,FRAME_STEP);
    args.forEach((src,k)=>a.mov(saved[k],src));
    const mid=a.pos;
    a.end(f);
    assert.deepEqual(Buffer.from(a.bytes.slice(f.start,mid)),prologue);
    assert.deepEqual(Buffer.from(a.bytes.slice(mid)),epilogue);
  }
  const bytes=makePE(a,timed);
  bytes.write('GYEOL-S10\0',64,'ascii');
  const opt=bytes.readUInt32LE(60)+24, table=opt+240;
  assert.equal(opt,152);
  assert.equal(bytes.readUInt32LE(table+8),textRoom);
  const file=bytes.readUInt32LE(table+20);
  assert.equal(file,1024);
  assert.equal(bytes.readUInt32LE(table+60),RAW_END);
  assert.equal(bytes.readUInt32LE(opt+140),12*(helpers+MAX_FUNCS));
  const pdata=bytes.readUInt32LE(table+100)+12*helpers;
  assert.ok(pdata>RAW_END && pdata+12*MAX_FUNCS<=bytes.length);
  assert.equal(bytes.readUInt32LE(pdata),4096+first);
  assert.equal(bytes.readBigUInt64LE(opt+72),2097152n);
  assert.ok(bytes.includes(Buffer.from('4c8dbc240000f8ff','hex')));
  const fullSize=bytes.length+POOL_SIZE+ARRAY_SIZE;
  const bias=appendPoolHeader(bytes,table,opt,'.gstr',POOL_SIZE,0);
  const arrayBias=appendPoolHeader(bytes,table,opt,'.garr',ARRAY_SIZE,POOL_SIZE);
  const workBias=appendWorkSection(bytes,table,opt);
  assert.ok(fullSize<=MAX_IMAGE);
  const prefix=bytes.subarray(0,file+first),suffix=bytes.subarray(RAW_END);
  const fields={4:fullSize,8:prefix.length,132:bytes.length,136:bias,144:arrayBias,
    148:POOL_SIZE,152:bytes.length+POOL_SIZE,156:workBias,164:RAW_END,168:helpers,172:pdata};
  [104,116,128,140,160].forEach((off,k)=>fields[off]=traps[k]+file);
  return {prefix,suffix,fields};
}

export function targets(){
  assert.equal(OLD_SHAPES,240);
  assert.equal(SHAPE_SIZE,176);
  const old=previousTargets(),header=Buffer.alloc(SHAPES*SHAPE_SIZE);
  const boundary=OLD_SHAPES*SHAPE_SIZE;
  old.copy(header,0,0,boundary);
  for(let at=0;at<boundary;at+=SHAPE_SIZE){
    assert.equal(header.readUInt32LE(at+164),0);
    header.writeUInt32LE(header.readUInt32LE(at)+header.length-boundary,at);
  }
  const parts=[header,old.subarray(boundary)];
  let offset=header.length+old.length-boundary;
  for(let id=OLD_SHAPES;id<SHAPES;id++){
    const {fields,prefix,suffix}=largeImage((id%10)>>1,!!(id&1));
    fields[0]=offset;
    for(const [at,value] of Object.entries(fields))header.writeUInt32LE(value,id*SHAPE_SIZE+Number(at));
    parts.push(prefix,suffix);
    offset+=prefix.length+suffix.length;
  }
  return Buffer.concat(parts);
}

// Machine-specific optimizations. Each entry is a checked, fixed instruction
// sequence of at most 31 bytes. No instruction address is supplied by users.
export function instructions(){
  assert.equal(PREVIOUS_OPS,1089);
  const old=previousOps(),table=Buffer.alloc(OP_COUNT*32);
  old.copy(table);
  function op(id,fn){
    const a=new Assembler();
    fn(a);
    assert.ok(id>=PREVIOUS_OPS&&id<OP_COUNT&&a.pos>0&&a.pos<=31,id+' / '+a.pos);
    assert.equal(table[id*32],0);
    table[id*32]=a.pos;
    table.set(a.resolve(0,new Map()),id*32+1);
  }
  // SSE2 is part of the x64 baseline. R11 points at the header, RCX contains
  // N/4. The type checker selects these only when there is a full group.
  op(1089,a=>{
    a.mov(R11,A);a.load(C,A,0);a.shiftRight(C,2);
    a.emit(0x66,0x0f,0xef,0xc0,0x66,0x0f,0xef,0xdb); // pxor xmm0, xmm0 and xmm3, xmm3
  });
  op(1090,a=>{
    a.emit(0xf3,0x41,0x0f,0x6f,0x4b,0x08); // movdqu xmm1, [r11+8]
    a.emit(0xf3,0x41,0x0f,0x6f,0x53,0x18); // movdqu xmm2, [r11+24]
    a.emit(0x66,0x0f,0xd4,0xc1,0x66,0x0f,0xd4,0xda); // paddq
    a.addI(R11,32);a.emit(0x48,0xff,0xc9);
    assert.ok(a.pos+2<128);
    a.emit(0x75,(-a.pos-2)&255);          // jnz rel8 to the first load
  });
  for(let tail=0;tail<4;tail++)op(1091+tail,a=>{
    a.emit(0x66,0x0f,0xd4,0xc3);          // paddq xmm0, xmm3
    a.emit(0x66,0x0f,0x70,0xc8,0x4e);     // pshufd xmm1, xmm0, 0x4e
    a.emit(0x66,0x0f,0xd4,0xc1);          // paddq xmm0, xmm1
    a.emit(0x66,0x48,0x0f,0x7e,0xc0);     // movq rax, xmm0
    for(let i=1;i<=tail;i++)a.mem([0x03],A,R11,8*i);
  });
  // Signed division truncates toward zero. For powers of two add the low
  // bits of the sign mask before shifting, undo that bias for the remainder.
  const sar=(a,reg,k)=>{a.rex(7,reg);a.emit(0xc1,0xf8|(reg&7),k);};
  for(let k=1;k<=10;k++)for(let mod=0;mod<=1;mod++)op(1095+(k-1)*2+mod,a=>{
    a.mov(R10,A);sar(a,R10,63);a.arithmetic(4,R10,(1<<k)-1);
    a.add(A,R10);
    if(mod){a.arithmetic(4,A,(1<<k)-1);a.sub(A,R10);}
    else sar(a,A,k);
  });
  // For d in {3,5,10}, M=ceil(2^(64+s)/d) fits a positive signed i64.
  // Compute floor(x*M/2^(64+s)) plus the unsigned sign bit of x. R11
  // retains the original dividend until the optional remainder step.
  for(const [id,d,shift] of [[0,3,0],[1,5,1],[2,10,2]]){
    const divisor=BigInt(d),scale=1n<<BigInt(64+shift),m=(scale+divisor-1n)/divisor;
    const e=m*divisor-scale;
    assert.ok(m>0n&&m<(1n<<63n)&&e>0n&&e*(1n<<63n)<=scale);
    op(1115+id*2,a=>{
      a.mov(R11,A);a.imm(R10,m);
      a.emit(0x49,0xf7,0xea);              // imul r10 -> rdx:rax
      if(shift)sar(a,D,shift);
      a.mov(A,R11);a.shiftRight(A,63);a.add(A,D);
    });
    op(1116+id*2,a=>{
      a.mulI(A,d);a.sub(R11,A);a.mov(A,R11);
    });
  }
  assert.ok(table.subarray(0,old.length).equals(old));
  for(let k=PREVIOUS_OPS;k<OP_COUNT;k++)assert.ok(table[k*32]);
  return table;
}
