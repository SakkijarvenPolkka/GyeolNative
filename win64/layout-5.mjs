// Four runtime layouts per main arity and timing mode. Pack the unchanged
// eight function slots once. Empty literal storage is never embedded here.
import assert from 'node:assert/strict';
import {Assembler,A,B,BP,C,D,SI,DI,SP,R8,R10,R11,R12,R13,R14,R15,args,cc} from '../bootstrap/x64.mjs';
import {makePE} from '../bootstrap/pe.mjs';
import {emitEntry} from '../bootstrap/runtime.mjs';
import {SLOT_SIZE} from './layout-2.mjs';
import {targets as previousTargets,instructions as previousOps,MAX_IMAGE,SLOT_COUNT,SHAPE_SIZE as OLD_SIZE,
        SHAPES as OLD_SHAPES,OP_COUNT as PREVIOUS_OPS} from './layout-4.mjs';
export {MAX_IMAGE,SLOT_COUNT};
export const SHAPE_SIZE=144, SHAPES=40, OP_COUNT=1069, POOL_SIZE=16384;
const saved=[B,SI,DI,R12,R13,R14,BP];
export const FRAME_STEP=1056 + 8*saved.length + 8;
assert.equal(FRAME_STEP,1120);

// RCX packs the 1-based operator position as line * 100000 + column.
// Given a 65536-byte source, at most five digits are needed for either.
// Form one bounded message on the stack and write to standard error.
// No format-string interpretation or extra DLL dependency.
function emitFault(a,code='R001') {
  const messages={R001:' division by zero',R004:' call stack limit reached',R006:' code point index out of range'};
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
  a.imm(R10,100000);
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
  a.subI(R11,5);                   // cursor is at least rsp+48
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
// base PE already has room for its header. No absolute pointer to a string
// is stored in the image. RIP-relative address generation works under ASLR.
function appendPoolHeader(bytes,table,opt) {
  const count=bytes.readUInt16LE(opt-18);
  assert.equal(count,4);
  assert.equal(bytes.readUInt32LE(opt+32),4096);
  assert.equal(bytes.readUInt32LE(opt+36),512);
  assert.equal(POOL_SIZE%4096,0);
  assert.equal(bytes.length%512,0);
  const p=table+count*40;
  assert.ok(p+40<=bytes.readUInt32LE(opt+60));
  assert.ok(bytes.subarray(p,p+40).every(b=>b===0));
  const rva=bytes.readUInt32LE(opt+56);
  assert.equal(rva%4096,0);
  bytes.writeUInt16LE(count+1,opt-18);
  bytes.writeUInt32LE(rva+POOL_SIZE,opt+56);
  bytes.writeUInt32LE(bytes.readUInt32LE(opt+8)+POOL_SIZE,opt+8);
  bytes.write('.gstr',p,'ascii');
  bytes.writeUInt32LE(POOL_SIZE,p+8);
  bytes.writeUInt32LE(rva,p+12);
  bytes.writeUInt32LE(POOL_SIZE,p+16);
  bytes.writeUInt32LE(bytes.length,p+20);
  bytes.writeUInt32LE(0x40000040,p+36); // initialized data, read only
  // Cursor and branch patches use file offsets inside .text. Translate
  // the pool's RVA into that coordinate system for a disp32 calculation.
  return rva-bytes.readUInt32LE(table+12)+bytes.readUInt32LE(table+20);
}

function image(arity, timed, guarded, strings) {
  const a = new Assembler();
  emitEntry(a, arity, timed);
  const slots = [];
  for (let i = 0; i < SLOT_COUNT; i++) {
    const fn = a.begin(i === 0 ? 'fn:main' : 'user' + i, saved, 32 + 96);
    assert.equal(fn.size+8*saved.length+8,FRAME_STEP);
    // Only declared parameter slots are ever read. A callee preserves these
    // nonvolatile registers even across calls to other user functions.
    args.forEach((src, index) => a.mov(saved[index], src));
    const start = a.pos;
    a.emit(...Array(SLOT_SIZE).fill(0x90));
    const epilogue = a.pos;
    a.end(fn);
    slots.push({entry: fn.start, start, epilogue});
  }
  const zero=emitFault(a);
  const limit=guarded?emitFault(a,'R004'):0;
  const bounds=strings?emitFault(a,'R006'):0;
  const bytes = makePE(a, timed);
  bytes.write(strings?'GYEOL-S5-1\0':guarded?'GYEOL-S4-1\0':'GYEOL-S3-1\0',64,'ascii');
  const opt=bytes.readUInt32LE(60)+24;
  assert.equal(bytes.readBigUInt64LE(opt+72),2097152n);
  assert.equal(bytes.readBigUInt64LE(opt+80),4096n);
  // emitEntry sets the protected floor once, after creating the entry frame.
  assert.ok(bytes.includes(Buffer.from('4c8dbc240000f8ff','hex')));
  assert.ok(bytes.length + (strings ? POOL_SIZE : 0) <= MAX_IMAGE);
  const section = bytes.readUInt32LE(60) + 24 + 240;
  const file = bytes.readUInt32LE(section + 20);
  const bias=strings?appendPoolHeader(bytes,section,opt):0;
  return {bytes, zero:zero+file, limit:guarded?limit+file:0, bounds:strings?bounds+file:0, bias,
    slots:slots.map(s => [s.entry+file, s.start+file, s.epilogue+file])};
}

export function targets(){
  const header=Buffer.alloc(SHAPES*SHAPE_SIZE);
  const chunks=[header];
  const old=previousTargets();
  let offset=header.length, shared=null;
  for(let id=0;id<SHAPES;id++){
    const guarded=(id%20)>=10,strings=id>=20;
    const {bytes,zero,limit,slots,bias,bounds}=image((id%10)>>1,!!(id&1),guarded,strings);
    const record=id*SHAPE_SIZE;
    if(!strings){
      const earlier=id*OLD_SIZE,start=old.readUInt32LE(earlier),size=old.readUInt32LE(earlier+4);
      const begin=old.readUInt32LE(earlier+8),end=old.readUInt32LE(earlier+104);
      const block=OLD_SHAPES*OLD_SIZE;
      const restored=Buffer.concat([old.subarray(start,start+begin),old.subarray(block,block+end-begin),
        old.subarray(start+begin,start+begin+size-end)]);
      assert.ok(bytes.equals(restored),'Previous target drift, shape '+id);
    }
    const begin=slots[0][0],block=bytes.subarray(begin,zero);
    if(!shared){
      shared=block;
      chunks.push(shared);
      offset+=shared.length;
    }
    assert.ok(block.equals(shared));
    const prefix=bytes.subarray(0,begin),suffix=bytes.subarray(zero);
    assert.ok(Buffer.concat([prefix,shared,suffix]).equals(bytes));
    header.writeUInt32LE(offset,record);
    header.writeUInt32LE(bytes.length+(strings?POOL_SIZE:0),record+4);
    slots.forEach(([entry,body,end],i)=>{
      const at=record+8+i*12;
      header.writeUInt32LE(entry,at);
      header.writeUInt32LE(body,at+4);
      header.writeUInt32LE(end,at+8);
      assert.equal(end-body,SLOT_SIZE);
      assert.ok(bytes.subarray(body,end).every(b=>b===0x90));
    });
    header.writeUInt32LE(zero,record+104);
    header.writeUInt32LE(limit,record+116);
    header.writeUInt32LE(bounds,record+128);
    header.writeUInt32LE(bytes.length,record+132);
    header.writeUInt32LE(bias,record+136);
    chunks.push(prefix,suffix);
    offset+=prefix.length+suffix.length;
  }
  return Buffer.concat(chunks);
}

export function instructions(){
  assert.equal(PREVIOUS_OPS,1064);
  const table=Buffer.alloc(OP_COUNT*32);
  previousOps().copy(table);
  function record(id,fn) {
    const a=new Assembler();
    fn(a);
    assert.ok(a.pos>0 && a.pos<32);
    table[id*32]=a.pos;
    table.set(a.bytes,id*32+1);
  }
  // The host patches this seven-byte LEA with a checked pool offset.
  record(1064,a=>a.ripAddress(A,'record'));
  assert.equal(table[1064*32],7);
  record(1065,a=>a.load32(A,A,0));  // byte_len
  record(1066,a=>a.load32(A,A,4));  // codepoint_count
  record(1067,a=>{
    a.load32(R11,A,4);
    a.cmp(R10,R11);
    a.jumpIf(cc.below,'in-range'); // unsigned, negative indices are rejected
  });
  record(1068,a=>{
    a.load32(R11,A,0);
    a.add(A,R11);
    a.mulI(R10,4);
    a.add(A,R10);
    a.load32(A,A,8);               // u32 scalar -> zero-extended i64
  });
  return table;
}
