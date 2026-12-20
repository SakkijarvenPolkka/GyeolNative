// Windows support for the native stage-0 compiler. This module runs only
// when rebuilding the compiler. Its output has no dependency on Node.js.
import { Assembler, A, C, D, B, SI, DI, SP, R8, R9, R10, R11, R12, R13, R14, R15, cc } from '../bootstrap/x64.mjs';
import { Lower } from '../bootstrap/lower.mjs';
import { makeHostPE } from './host-pe.mjs';
import { emitCli } from './cli.mjs';
import { MAX_IMAGE, OP_COUNT, SLOT_COUNT, SHAPE_SIZE, SHAPES, POOL_SIZE, ARRAY_SIZE, FRAME_WORDS } from './layout.mjs';

const SOURCE_MAX = 65536;
// R12 = input base, R13 = length, R14 = context base, R15 = stack guard.
// The Gyeol parser is compiled in stack mode, leaving all four registers intact.
const ctx = {cursor:0, limit:8, length:16, timed:24, shape:32, start:40, failed:48, image:64};
const inputBase = ctx.image + MAX_IMAGE;
const arenaBase = inputBase + SOURCE_MAX, arrayWord = 33792;
const cells = arrayWord + ARRAY_SIZE / 8, arrayBase = arenaBase + arrayWord * 8;
const poolBase = arenaBase + cells * 8;
const contextBytes = poolBase + 2 * POOL_SIZE;

function reader(a) {
  const load = a.begin('fn:peek', [], 0);
  a.cmp(C, R13);
  a.jumpIf(cc.aboveEqual, 'eof');
  a.add(C, R12);
  a.loadByte(A, C);
  a.jump('read-end');
  a.mark('eof');
  a.imm(A, -1);
  a.mark('read-end');
  a.end(load);

  const pattern = a.begin('fn:pattern', [], 0);
  a.cmpI(C, 28);
  a.jumpIf(cc.aboveEqual, 'row-end');
  a.cmpI(D, 16);
  a.jumpIf(cc.aboveEqual, 'row-end');
  a.ripAddress(R10, 'grammar');
  a.mulI(C, 16);
  a.add(C, D);
  a.add(C, R10);
  a.loadByte(A, C);
  a.jump('pattern-end');
  a.mark('row-end');
  a.imm(A, 0);
  a.mark('pattern-end');
  a.end(pattern);
}

// Only the compiler's trusted Gyeol source can refer to these internal helpers.
// A failed bounds check invalidates the compilation, never authorizes a write.
function backend(a) {
  function checked(name, saved, generate) {
    const frame = a.begin('fn:'+name, saved, 0);
    const invalid = a.unique(), end = a.unique();
    generate(invalid);
    a.jump(end);
    a.mark(invalid);
    a.imm(A,-1);
    a.store(R14,ctx.failed,A);
    a.mark(end);
    a.end(frame);
  }
  for (const writing of [false, true]) {
    checked(writing ? 'put' : 'get', [], bad=>{
      a.cmpI(C,cells);
      a.jumpIf(cc.aboveEqual,bad);
      a.mulI(C,8);
      a.add(C,R14);
      if (writing) {
        a.store(C,arenaBase,D);
        a.mov(A,D);
      } else a.load(A,C,arenaBase);
    });
  }
  for(const writing of [false,true]){
    checked(writing ? 'pool_put' : 'pool_at', [], bad=>{
      a.cmpI(C,2*POOL_SIZE);
      a.jumpIf(cc.aboveEqual,bad);
      a.add(C,R14);
      if(writing){
        a.cmpI(D,255);
        a.jumpIf(cc.above,bad);
        a.mem([0x88],D,C,poolBase,false);
        a.mov(A,D);
      }else{
        a.mem([0x0f,0xb6],A,C,poolBase,false);
      }
    });
  }
  checked('open_image', [B,SI,DI], bad=>{
    // Each family supports main arity 0..4, timed or untimed.
    a.cmpI(C,SHAPES/2-1);
    a.jumpIf(cc.above,bad);
    a.mulI(C,2);
    a.load(A,R14,ctx.timed);
    a.add(C,A);
    a.mulI(C,SHAPE_SIZE);
    a.ripAddress(R10,'layout');
    a.add(C,R10);
    a.store(R14,ctx.shape,C);
    // DI = trusted shape record, SI = layout base, B = packed prefix.
    // Reconstitute exactly the PE validated by targets() at bootstrap.
    a.mov(DI,C);
    a.mov(SI,R10);
    a.load32(B,DI,0);
    a.add(B,SI);
    a.load32(R8,DI,4);
    a.cmpI(R8,MAX_IMAGE);
    a.jumpIf(cc.above,bad);
    a.store(R14,ctx.length,R8);
    a.load32(A,DI,132);         // full template, without the literal pool
    a.cmp(A,R8);
    a.jumpIf(cc.above,bad);
    a.load32(R10,DI,104);       // end of common block
    a.cmp(R10,A);
    a.jumpIf(cc.above,bad);
    a.load32(R8,DI,8);          // prefix length
    a.cmp(R8,R10);
    a.jumpIf(cc.above,bad);
    a.mov(D,B);
    a.lea(C,R14,ctx.image);
    a.imported('memcpy');
    a.load32(A,DI,8);
    a.load32(R8,DI,104);
    a.sub(R8,A);
    a.lea(D,SI,SHAPES*SHAPE_SIZE);
    a.lea(C,R14,ctx.image);
    a.add(C,A);
    a.imported('memcpy');
    a.load32(A,DI,104);
    a.load32(R8,DI,132);
    a.sub(R8,A);
    a.load32(D,DI,8);
    a.add(D,B);
    a.lea(C,R14,ctx.image);
    a.add(C,A);
    a.imported('memcpy');
    // The string pool is ready after lexing. The array pool is filled
    // later while parsing the individual bodies. Never copy scratch bytes.
    a.load32(A,DI,132);
    a.load32(R8,DI,148);
    a.test(R8);
    a.jumpIf(cc.equal,'pool-done');
    a.cmpI(R8,POOL_SIZE);
    a.jumpIf(cc.notEqual,bad);
    a.mov(R10,A);
    a.add(R10,R8);
    a.load(R11,R14,ctx.length);
    a.cmp(R10,R11);
    a.jumpIf(cc.above,bad);
    a.lea(C,R14,ctx.image);
    a.add(C,A);
    a.lea(D,R14,poolBase);
    a.imported('memcpy');
    a.mark('pool-done');
    a.imm(A,0);
    // A new, complete template replaces the previous speculative pass.
    a.store(R14,ctx.failed,A);
  });
  checked('seal_arrays',[],bad=>{
    // Copy the compiler-owned, zero-initialized table. This section must
    // be the final 8192 bytes, independent of the optional UTF-8 section.
    a.load(A,R14,ctx.failed);
    a.test(A);
    a.jumpIf(cc.notEqual,bad);
    a.load(R10,R14,ctx.shape);
    a.test(R10);
    a.jumpIf(cc.equal,bad);
    a.load32(A,R10,152);
    a.test(A);
    a.jumpIf(cc.equal,bad);
    a.mov(C,A);
    a.addI(A,ARRAY_SIZE);
    a.load(R11,R14,ctx.length);
    a.cmp(A,R11);
    a.jumpIf(cc.notEqual,bad);
    a.load(R8,R14,arenaBase+16*8);
    a.cmpI(R8,ARRAY_SIZE/8);
    a.jumpIf(cc.above,bad);
    a.lea(A,R14,ctx.image);
    a.add(C,A);
    a.lea(D,R14,arrayBase);
    a.imm(R8,ARRAY_SIZE);
    a.imported('memcpy');
    a.imm(A,0);
  });
  for(const selecting of [true,false]) {
    checked(selecting ? 'select_fn' : 'address', [], bad=>{
      // Slots 8..12 are division, stack, string, array and assertion traps.
      a.cmpI(C,selecting ? SLOT_COUNT : SLOT_COUNT+5);
      a.jumpIf(cc.aboveEqual,bad);
      a.mulI(C,12);
      if(!selecting) {
        // The extra trap lives at 160, after legacy array metadata.
        a.cmpI(C,144);
        a.jumpIf(cc.notEqual,'legacy-address');
        a.addI(C,8);
        a.mark('legacy-address');
      }
      a.load(R10,R14,ctx.shape);
      a.test(R10);
      a.jumpIf(cc.equal,bad);
      a.add(C,R10);
      if (selecting) {
        a.load32(A,C,12);
        a.store(R14,ctx.start,A);
        a.store(R14,ctx.cursor,A);
        a.load32(A,C,16);
        a.store(R14,ctx.limit,A);
      } else {
        a.load32(A,C,8);
        a.test(A);
        a.jumpIf(cc.equal,bad); // absent handler
      }
    });
  }
  checked('pc', [], bad=>{
    a.load(A,R14,ctx.failed);
    a.test(A);
    a.jumpIf(cc.notEqual,bad);
    a.load(A,R14,ctx.cursor);
  });
  checked('emit',[B,SI,DI],bad=>{
    a.cmpI(C,OP_COUNT);
    a.jumpIf(cc.aboveEqual,bad);
    a.mov(SI,C);
    a.mov(DI,D);
    a.ripAddress(D,'opcodes');
    a.mulI(C,32);
    a.add(D,C);
    a.loadByte(R8,D);
    a.test(R8);
    a.jumpIf(cc.equal,bad);
    a.addI(D,1);
    a.load(A,R14,ctx.cursor);
    a.lea(B,R14,ctx.image);
    a.add(B,A);
    a.add(A,R8);
    a.load(R11,R14,ctx.limit);
    a.cmp(A,R11);
    a.jumpIf(cc.above,bad);
    a.store(R14,ctx.cursor,A);
    a.mov(C,B);
    a.imported('memcpy');
    a.cmpI(SI,1073);
    a.jumpIf(cc.notEqual,'maybe-work-offset');
    a.test(DI);
    a.jumpIf(cc.notEqual,bad);
    a.load(R10,R14,ctx.shape);
    a.load32(A,R10,156);           // .gwork mapped by the loader
    a.jump('patch-address');
    a.mark('maybe-work-offset');
    a.cmpI(SI,1075);
    a.jumpIf(cc.notEqual,'maybe-array');
    a.load(R10,R14,ctx.shape);
    a.load32(A,R10,156);
    a.test(A);
    a.jumpIf(cc.equal,bad);
    a.load(R10,R14,arenaBase+18*8);
    a.cmpI(R10,FRAME_WORDS);
    a.jumpIf(cc.above,bad);
    a.cmp(DI,R10);
    a.jumpIf(cc.aboveEqual,bad);
    a.mulI(DI,8);
    a.mem([0x89],DI,B,11,false);  // LEA R11,[R11+disp32]
    a.jump('no-immediate');
    a.mark('maybe-array');
    a.cmpI(SI,1069);
    a.jumpIf(cc.notEqual,'maybe-string');
    // DI is a word index, supplied by the typed array-literal parser.
    // Verify both the record header and the entire declared payload.
    a.cmpI(DI,ARRAY_SIZE/8);
    a.jumpIf(cc.aboveEqual,bad);
    a.load(R10,R14,arenaBase+16*8);
    a.cmpI(R10,ARRAY_SIZE/8);
    a.jumpIf(cc.above,bad);
    a.cmp(DI,R10);
    a.jumpIf(cc.aboveEqual,bad);
    a.sub(R10,DI);
    a.mulI(DI,8);
    a.lea(R11,R14,arrayBase);
    a.add(R11,DI);
    a.load(A,R11,0);
    a.cmp(A,R10);
    a.jumpIf(cc.aboveEqual,bad);    // header consumes one extra word
    a.load(R10,R14,ctx.shape);
    a.load32(A,R10,144);
    a.jump('patch-address');
    a.mark('maybe-string');
    a.cmpI(SI,1064);
    a.jumpIf(cc.notEqual,'ordinary-op');
    a.cmpI(DI,POOL_SIZE-8);
    a.jumpIf(cc.above,bad);
    a.load(R10,R14,arenaBase+9*8);  // end of all interned records
    a.cmp(DI,R10);
    a.jumpIf(cc.aboveEqual,bad);
    a.load(R10,R14,ctx.shape);
    a.load32(A,R10,136);            // RIP bias for the pool
    a.mark('patch-address');
    a.test(A);
    a.jumpIf(cc.equal,bad);
    a.add(A,DI);
    a.load(R11,R14,ctx.cursor);     // file offset following LEA
    a.sub(A,R11);
    a.mem([0x89],A,B,3,false);      // exact signed disp32 field
    a.jump('no-immediate');
    a.mark('ordinary-op');
    a.cmpI(SI,1);
    a.jumpIf(cc.above,'no-immediate');
    a.store(B,2,DI);
    a.mark('no-immediate');
    a.load(A,R14,ctx.cursor);
  });
  checked('fix', [], bad=>{
    // C is the end of a previously selected branch, D its destination.
    a.load(A,R14,ctx.start);
    a.addI(A,4);
    a.cmp(C,A);
    a.jumpIf(cc.below,bad);
    a.load(A,R14,ctx.cursor);
    a.cmp(C,A);
    a.jumpIf(cc.above,bad);
    a.load(A,R14,ctx.length);
    a.cmp(D,A);
    a.jumpIf(cc.aboveEqual,bad);
    a.sub(D,C);
    a.add(C,R14);
    a.mem([0x89],D,C,ctx.image-4,false);
    a.imm(A,0);
  });
}

export function hostCompiler(functions, layout, grammar, opcodes) {
  const a = new Assembler();
  const blobs = new Map([['layout', layout], ['grammar', grammar], ['opcodes', opcodes]]);
  emitCli(a,blobs,{ctx,SOURCE_MAX,MAX_IMAGE,contextBytes,inputBase});
  reader(a);
  backend(a);
  for (const fn of functions) new Lower(a, fn, false).emit();
  return makeHostPE(a, blobs);
}
