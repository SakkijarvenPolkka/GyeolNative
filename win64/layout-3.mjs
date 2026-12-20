// Keep the preview.2 ABI, function slots and instruction encodings.
// The error helper is after user code, so loop alignment is unchanged.
import assert from 'node:assert/strict';
import {Assembler,A,B,BP,C,D,SI,DI,SP,R8,R10,R11,R12,R13,R14,args,cc} from '../bootstrap/x64.mjs';
import {makePE} from '../bootstrap/pe.mjs';
import {emitEntry} from '../bootstrap/runtime.mjs';
import {instructions as original, MAX_IMAGE, SLOT_COUNT, SLOT_SIZE, SHAPE_SIZE, OP_COUNT as OLD_COUNT}
  from './layout-2.mjs';
export {MAX_IMAGE, SLOT_COUNT, SHAPE_SIZE};
export const OP_COUNT=1063;
const saved=[B,SI,DI,R12,R13,R14,BP];

// RCX packs the 1-based operator position as line * 100000 + column.
// Given a 65536-byte source, at most five digits are needed for either.
// Form one bounded message on the stack and write to standard error.
// No format-string interpretation or extra DLL dependency.
function emitZero(a) {
  const f=a.begin('division-zero',[],8);
  assert.ok(f.size>=96);
  const suffix=Buffer.from(' division by zero\n','ascii');
  const tail=Buffer.alloc(24);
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
  a.imm(D,Buffer.from('R001').readUInt32LE());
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

function image(arity, timed) {
  const a = new Assembler();
  emitEntry(a, arity, timed);
  const slots = [];
  for (let i = 0; i < SLOT_COUNT; i++) {
    const fn = a.begin(i === 0 ? 'fn:main' : 'user' + i, saved, 32 + 96);
    // Only declared parameter slots are ever read. A callee preserves these
    // nonvolatile registers even across calls to other user functions.
    args.forEach((src, index) => a.mov(saved[index], src));
    const start = a.pos;
    a.emit(...Array(SLOT_SIZE).fill(0x90));
    const epilogue = a.pos;
    a.end(fn);
    slots.push({entry: fn.start, start, epilogue});
  }
  const zero = emitZero(a);
  const bytes = makePE(a, timed);
  bytes.write('GYEOL-S3-1\0', 64, 'ascii');
  assert.ok(bytes.length <= MAX_IMAGE);
  const section = bytes.readUInt32LE(60) + 24 + 240;
  const file = bytes.readUInt32LE(section + 20);
  return {bytes, zero:zero+file, slots:slots.map(s => [s.entry+file, s.start+file, s.epilogue+file])};
}

export function targets() {
  // Ten target layouts (argc 0..4, plain or timed). Each record contains the
  // blob offset and length followed by 8 sets of entry/body/epilogue offsets.
  const header = Buffer.alloc(10 * SHAPE_SIZE);
  let offset = header.length;
  const chunks = [header];
  for (let id = 0; id < 10; id++) {
    const {bytes, zero, slots} = image(id >> 1, (id & 1) === 1);
    const record = id * SHAPE_SIZE;
    header.writeUInt32LE(offset, record);
    header.writeUInt32LE(bytes.length, record+4);
    for (const [i, values] of slots.entries()) {
      values.forEach((value,j) => header.writeUInt32LE(value,record+8+i*12+j*4));
      assert.ok(bytes.subarray(values[1],values[2]).every(b=>b===0x90));
    }
    header.writeUInt32LE(zero, record+8+SLOT_COUNT*12);
    chunks.push(bytes);
    offset += bytes.length;
  }
  return Buffer.concat(chunks);
}

export function instructions(){
  assert.equal(OLD_COUNT,1060);
  const records=Buffer.alloc(OP_COUNT*32);
  original().copy(records);
  function add(id,bytes){
    assert.ok(id>=OLD_COUNT && id<OP_COUNT && bytes.length>0 && bytes.length<32);
    records[id*32]=bytes.length;
    records.set(bytes,id*32+1);
  }
  const test=new Assembler();
  test.test(R10);
  test.jumpIf(cc.notEqual,'nonzero');
  add(1060,test.bytes);             // branch displacement filled at emission
  for(const rem of [false,true]){
    const a=new Assembler();
    a.cmpI(R10,-1);
    a.jumpIf(cc.notEqual,'normal');
    // IDIV traps on MIN / -1. Negation wraps and the remainder is zero.
    if(rem)a.imm(A,0);else a.neg(A);
    a.jump('done');
    a.mark('normal');
    a.divide(R10);
    if(rem)a.mov(A,D);
    a.mark('done');
    add(rem?1062:1061,a.resolve(0,new Map()));
  }
  return records;
}
