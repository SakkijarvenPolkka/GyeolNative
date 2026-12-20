// Two runtime layouts per main arity and timing mode. The eight fixed
// function slots are identical across all 20 layouts; store them once.
import assert from 'node:assert/strict';
import {Assembler,A,B,BP,C,D,SI,DI,SP,R8,R10,R11,R12,R13,R14,R15,args,cc} from '../bootstrap/x64.mjs';
import {makePE} from '../bootstrap/pe.mjs';
import {emitEntry} from '../bootstrap/runtime.mjs';
import {SLOT_SIZE} from './layout-2.mjs';
import {targets as previousTargets,instructions as previousOps,MAX_IMAGE,SLOT_COUNT,SHAPE_SIZE,
        OP_COUNT as PREVIOUS_OPS} from './layout-3.mjs';
export {MAX_IMAGE,SLOT_COUNT,SHAPE_SIZE};
export const OP_COUNT=1064;
export const SHAPES=20;
const saved=[B,SI,DI,R12,R13,R14,BP];
export const FRAME_STEP=1056 + 8*saved.length + 8;
assert.equal(FRAME_STEP,1120);

// RCX packs the 1-based operator position as line * 100000 + column.
// Given a 65536-byte source, at most five digits are needed for either.
// Form one bounded message on the stack and write to standard error.
// No format-string interpretation or extra DLL dependency.
function emitFault(a,limit=false) {
  const f=a.begin(limit?'stack-limit':'division-zero',[],8);
  assert.ok(f.size>=96);
  const suffix=Buffer.from(limit?' call stack limit reached\n':' division by zero\n','ascii');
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
  a.imm(D,Buffer.from(limit?'R004':'R001').readUInt32LE());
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

function image(arity, timed, guarded) {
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
  const limit=guarded?emitFault(a,true):0;
  const bytes = makePE(a, timed);
  bytes.write(guarded?'GYEOL-S4-1\0':'GYEOL-S3-1\0',64,'ascii');
  const opt=bytes.readUInt32LE(60)+24;
  assert.equal(bytes.readBigUInt64LE(opt+72),2097152n);
  assert.equal(bytes.readBigUInt64LE(opt+80),4096n);
  // emitEntry sets the protected floor once, after creating the entry frame.
  assert.ok(bytes.includes(Buffer.from('4c8dbc240000f8ff','hex')));
  assert.ok(bytes.length <= MAX_IMAGE);
  const section = bytes.readUInt32LE(60) + 24 + 240;
  const file = bytes.readUInt32LE(section + 20);
  return {bytes, zero:zero+file, limit:guarded?limit+file:0, slots:slots.map(s => [s.entry+file, s.start+file, s.epilogue+file])};
}

export function targets(){
  const header=Buffer.alloc(SHAPES*SHAPE_SIZE);
  const chunks=[header];
  const old=previousTargets();
  let offset=header.length, shared=null;
  for(let id=0;id<SHAPES;id++){
    const guarded=id>=10;
    const {bytes,zero,limit,slots}=image((id%10)>>1,!!(id&1),guarded);
    const record=id*SHAPE_SIZE;
    if(!guarded){
      const start=old.readUInt32LE(record),size=old.readUInt32LE(record+4);
      assert.ok(bytes.equals(old.subarray(start,start+size)),'Acyclic layout drift');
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
    header.writeUInt32LE(bytes.length,record+4);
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
    chunks.push(prefix,suffix);
    offset+=prefix.length+suffix.length;
  }
  return Buffer.concat(chunks);
}

export function instructions(){
  assert.equal(PREVIOUS_OPS,1063);
  const table=Buffer.alloc(OP_COUNT*32);
  previousOps().copy(table);
  const guard=new Assembler();
  // RSP never changes inside generated user code except for real calls.
  // Compare the prospective callee's lowest RSP before CALL pushes anything.
  guard.lea(R11,SP,-FRAME_STEP);
  guard.cmp(R11,R15);
  guard.jumpIf(cc.aboveEqual,'allowed');
  assert.ok(guard.pos<32);
  table[1063*32]=guard.pos;
  table.set(guard.bytes,1063*32+1);
  return table;
}
