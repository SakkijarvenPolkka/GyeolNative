// This module builds trusted instruction encodings and the target's ABI.
// The native compiler selects from these records without loading any files.
import assert from 'node:assert/strict';
import { Assembler, A, B, BP, SI, DI, SP, R10, R12, R13, R14, args, cc } from '../bootstrap/x64.mjs';
import { makePE } from '../bootstrap/pe.mjs';
import { emitEntry } from '../bootstrap/runtime.mjs';

export const MAX_IMAGE = 65536;
export const SLOT_COUNT = 8;
export const SLOT_SIZE = 4096;
export const SHAPE_SIZE = 128;
export const OP_COUNT = 1060;
const saved = [B, SI, DI, R12, R13, R14, BP];
const localOffset = i => 32 + 8 * i;
const tempOffset = i => 32 + 8 * (32 + i);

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
  const bytes = makePE(a, timed);
  bytes.write('GYEOL-S2-1\0', 64, 'ascii');
  assert.ok(bytes.length <= MAX_IMAGE);
  const section = bytes.readUInt32LE(60) + 24 + 240;
  const file = bytes.readUInt32LE(section + 20);
  return {bytes, slots:slots.map(s => [s.entry+file, s.start+file, s.epilogue+file])};
}

export function targets() {
  // Ten target layouts (argc 0..4, plain or timed). Each record contains the
  // blob offset and length followed by 8 sets of entry/body/epilogue offsets.
  const header = Buffer.alloc(10 * SHAPE_SIZE);
  let offset = header.length;
  const chunks = [header];
  for (let id = 0; id < 10; id++) {
    const {bytes, slots} = image(id >> 1, (id & 1) === 1);
    const record = id * SHAPE_SIZE;
    header.writeUInt32LE(offset, record);
    header.writeUInt32LE(bytes.length, record+4);
    for (const [i, values] of slots.entries()) {
      values.forEach((value,j) => header.writeUInt32LE(value,record+8+i*12+j*4));
      assert.ok(bytes.subarray(values[1],values[2]).every(b=>b===0x90));
    }
    chunks.push(bytes);
    offset += bytes.length;
  }
  return Buffer.concat(chunks);
}

export function instructions() {
  const table = Buffer.alloc(OP_COUNT * 32);
  function record(id, encode) {
    const a = new Assembler();
    encode(a);
    assert.ok(id >= 0 && id < OP_COUNT && !table[id*32]);
    assert.ok(a.pos > 0 && a.pos < 32);
    table[id*32] = a.pos;
    table.set(a.bytes, id*32+1);
  }
  record(0, a=>a.imm(A, 0x1122334455667788n));
  record(1, a=>a.imm(R10, 0x1122334455667788n));
  record(2, a=>a.neg(A));
  record(3, a=>{a.test(A); a.bool(cc.equal);});
  record(4, a=>a.add(A,R10));
  record(5, a=>a.sub(A,R10));
  record(6, a=>a.mul(A,R10));
  const conditions = [cc.equal, cc.notEqual, cc.less, cc.lessEqual, cc.greater, cc.greaterEqual];
  conditions.forEach((cond, i) => record(7+i, a=>{ a.cmp(A,R10); a.bool(cond); }));
  // The last four bytes of a branch are signed PC-relative displacements.
  record(13, a=>a.jump('pending'));
  record(14, a=>{a.test(A); a.jumpIf(cc.equal,'pending');});
  record(15, a=>{a.test(A); a.jumpIf(cc.notEqual,'pending');});
  record(16, a=>a.call('pending'));
  record(17, a=>a.imm(A,0));
  record(18, a=>a.imm(A,1));
  for (let i=0;i<32;i++) {
    const src = saved[i];
    record(32+i, a=>src===undefined ? a.load(A,SP,localOffset(i)) : a.mov(A,src));
    record(64+i, a=>src===undefined ? a.store(SP,localOffset(i),A) : a.mov(src,A));
    record(96+i, a=>src===undefined ? a.load(R10,SP,localOffset(i)) : a.mov(R10,src));
  }
  for (let i=0;i<96;i++) {
    record(128+i, a=>a.store(SP,tempOffset(i),A));
    record(224+i, a=>{a.mov(R10,A); a.load(A,SP,tempOffset(i));});
    for(let arg=0;arg<4;arg++) {
      record(320+96*arg+i, a=>a.load(args[arg],SP,tempOffset(i)));
    }
  }
  // Register-register arithmetic and loop tests avoid helper temporaries.
  for (const [i, dest] of saved.entries()) {
    for (const [j, src] of saved.entries()) {
      const pair = i*7+j;
      record(704+pair, a=>a.add(dest,src));
      record(753+pair, a=>a.sub(dest,src));
      record(802+pair, a=>a.mul(dest,src));
      record(851+pair, a=>a.cmp(dest,src));
    }
    record(900+i, a=>a.addI(dest,1));
    record(907+i, a=>a.subI(dest,1));
    record(920+i, a=>a.add(dest,A));
  }
  conditions.forEach((cond,i) => record(914+i,a=>a.jumpIf(cond,'pending')));
  record(927, a=>a.emit(0x90)); // align hot loop entries after their initial jump
  for (let j=0;j<4;j++) {
    for (let i=0;i<32;i++) {
      record(928 + j*32 + i, a=>i<saved.length
        ? a.mov(args[j],saved[i]) : a.load(args[j],SP,localOffset(i)));
    }
    record(1056+j, a=>a.mov(args[j],A));
  }
  return table;
}
