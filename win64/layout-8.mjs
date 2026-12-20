// Keep the existing 120 PE layouts and extend only the trusted instruction
// table. Outputs that do not use array_replace keep the previous ABI.
import assert from 'node:assert/strict';
import {Assembler,A,R8,R9,R10} from '../bootstrap/x64.mjs';
import {OP_COUNT as previousCount,instructions as previousOps} from './layout-7.mjs';
export {MAX_IMAGE,SLOT_COUNT,SHAPE_SIZE,SHAPES,POOL_SIZE,ARRAY_SIZE,FRAME_STEP,FRAME_WORDS,targets}
  from './layout-7.mjs';
export const OP_COUNT=1084;

export function instructions(){
  assert.equal(previousCount,1082);
  const old=previousOps();
  assert.equal(old.length,previousCount*32);
  const table=Buffer.alloc(OP_COUNT*32);
  old.copy(table);
  function record(id,fn){
    const a=new Assembler();
    fn(a);
    assert.ok(id>=previousCount && id<OP_COUNT && a.pos>0 && a.pos<32);
    table[id*32]=a.pos;
    table.set(a.resolve(0,new Map()),id*32+1);
  }
  // At the end of argument evaluation RAX=index, R10=value. Both R8
  // and R9 survive the non-calling checked copy loop (ops 1075,1,1077,1078).
  record(1082,a=>{
    a.mov(R8,R10);
    a.mov(R9,A);
  });
  record(1083,a=>{
    // MOV qword ptr [RAX + R9*8 + 8],R8. REX.WRX, SIB scale=8.
    // RAX points only at a fresh, already copied writable record.
    // An unsigned index check dominates the store. No store for N=0.
    a.emit(0x4e,0x89,0x44,0xc8,0x08);
  });
  assert.ok(table.subarray(0,old.length).equals(old));
  return table;
}
