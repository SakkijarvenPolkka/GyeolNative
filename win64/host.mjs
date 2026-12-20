// Windows support for the native stage-0 compiler. This module runs only
// when rebuilding the compiler. Its output has no dependency on Node.js.
import { Assembler, A, C, D, B, SI, DI, SP, R8, R9, R10, R11, R12, R13, R14, R15, cc } from '../bootstrap/x64.mjs';
import { Lower } from '../bootstrap/lower.mjs';
import { makeHostPE } from './host-pe.mjs';
import { emitCli } from './cli.mjs';
import { MAX_IMAGE, OP_COUNT, SLOT_COUNT, SHAPE_SIZE, SHAPES, POOL_SIZE, ARRAY_SIZE, FRAME_WORDS,
  MAX_FUNCS, MAX_BODY, RAW_END, prologue, epilogue } from './layout.mjs';

const SOURCE_MAX = 1048576;
// R12 = input base, R13 = length, R14 = context base, R15 = stack guard.
// The Gyeol parser is compiled in stack mode, leaving all four registers intact.
const ctx = {cursor:0, limit:8, length:16, timed:24, shape:32, start:40, failed:48, image:64};
const inputBase = ctx.image + MAX_IMAGE;
const arenaBase = inputBase + Math.max(SOURCE_MAX,MAX_IMAGE), arrayWord = 1119488;
const cells = arrayWord + ARRAY_SIZE / 8 + SOURCE_MAX + 1 + 64*2, arrayBase = arenaBase + arrayWord * 8;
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
  a.cmpI(C, 30);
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
    a.load32(R10,DI,164);
    a.test(R10);
    a.jumpIf(cc.equal,'legacy-template');
    // Expand a sparse template. No user source can provide a template.
    a.cmpI(R10,RAW_END);
    a.jumpIf(cc.notEqual,bad);
    a.cmp(R10,A); a.jumpIf(cc.above,bad);
    a.load32(R8,DI,8);
    a.cmp(R8,R10); a.jumpIf(cc.above,bad);
    a.mov(D,B);a.lea(C,R14,ctx.image);a.imported('memcpy');
    a.load32(A,DI,8);
    a.lea(C,R14,ctx.image);a.add(C,A);
    a.imm(D,0x90);a.imm(R8,RAW_END);a.sub(R8,A);a.imported('memset');
    a.lea(C,R14,ctx.image+RAW_END);
    a.load32(D,DI,8); a.add(D,B);
    a.load32(R8,DI,132);a.subI(R8,RAW_END);a.imported('memcpy');
    a.jump('template-loaded');
    a.mark('legacy-template');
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
    a.mark('template-loaded');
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
  // The two-pass native linker uses file offsets for its internal cursors.
  // All external references use stable RVAs. Only file pointers move at seal.
  const opt=152, table=392, file=1024, rvaBias=4096-file;
  const image=ctx.image;
  const put32=(reg,base,disp)=>a.mem([0x89],reg,base,disp,false);
  const large=bad=>{
    a.load(R10,R14,ctx.shape);
    a.test(R10);a.jumpIf(cc.equal,bad);
    a.load32(R11,R10,164);
    a.cmpI(R11,RAW_END);a.jumpIf(cc.notEqual,bad);
    a.load(R11,R14,ctx.failed);
    a.test(R11);a.jumpIf(cc.notEqual,bad);
  };
  const align=(reg,shift)=>{
    a.addI(reg,(1<<shift)-1);a.shiftRight(reg,shift);a.mulI(reg,1<<shift);
  };
  checked('packed_first',[],bad=>{
    large(bad);
    a.load32(A,R10,8);
  });
  checked('packed_begin',[],bad=>{
    large(bad);
    a.load32(R11,R10,8);
    a.cmp(C,R11);a.jumpIf(cc.below,bad);
    a.cmpI(C,RAW_END-prologue.length-epilogue.length);a.jumpIf(cc.above,bad);
    a.mov(A,C);
    a.addI(A,prologue.length);
    a.store(R14,ctx.start,A);a.store(R14,ctx.cursor,A);
    a.addI(A,MAX_BODY);
    const fits=a.unique();
    a.cmpI(A,RAW_END-epilogue.length);a.jumpIf(cc.belowEqual,fits);
    a.imm(A,RAW_END-epilogue.length);
    a.mark(fits);a.store(R14,ctx.limit,A);
    a.add(C,R14);a.addI(C,image);
    a.ripAddress(D,'packed-prologue');a.imm(R8,prologue.length);
    a.imported('memcpy');a.imm(A,0);
  });
  checked('packed_end',[B],bad=>{
    large(bad);
    a.cmpI(C,MAX_FUNCS);a.jumpIf(cc.aboveEqual,bad);
    a.load32(D,R10,172);
    a.cmpI(D,RAW_END);a.jumpIf(cc.below,bad);
    a.mulI(C,12);a.add(D,C);
    a.mov(A,D);a.addI(A,12);
    a.load32(R11,R10,132);a.cmp(A,R11);a.jumpIf(cc.above,bad);
    a.add(D,R14);
    a.load(A,R14,ctx.start);
    a.load(B,R14,ctx.cursor);a.cmp(B,A);a.jumpIf(cc.below,bad);
    a.cmpI(B,RAW_END-epilogue.length);a.jumpIf(cc.above,bad);
    a.addI(A,rvaBias-prologue.length);put32(A,D,image);
    a.lea(A,B,rvaBias+epilogue.length);put32(A,D,image+4);
    a.lea(C,R14,image);a.add(C,B);
    a.ripAddress(D,'packed-epilogue');a.imm(R8,epilogue.length);
    a.imported('memcpy');
    a.mov(A,B);a.addI(A,epilogue.length);align(A,5);
  });
  checked('packed_seal',[B,SI,DI],bad=>{
    large(bad);
    a.load32(R11,R10,8);
    a.cmp(C,R11);a.jumpIf(cc.belowEqual,bad);
    a.cmpI(C,RAW_END);a.jumpIf(cc.above,bad);
    a.cmpI(D,1);a.jumpIf(cc.below,bad);
    a.cmpI(D,MAX_FUNCS);a.jumpIf(cc.above,bad);
    a.mov(B,C);align(B,9);
    a.mov(SI,D);
    a.imm(DI,RAW_END);a.sub(DI,B);
    a.mov(A,B);a.subI(A,file);
    put32(A,R14,image+opt+4);
    put32(A,R14,image+table+16);
    for(let section=1;section<=5;section++){
      const off=image+table+40*section+20;
      a.load32(A,R14,off);
      a.cmpI(A,RAW_END);a.jumpIf(cc.below,bad);
      a.sub(A,DI);put32(A,R14,off);
    }
    a.load32(A,R10,168);a.add(A,SI);a.mulI(A,12);
    put32(A,R14,image+opt+140);
    a.load32(C,R10,172);
    a.cmpI(C,RAW_END);a.jumpIf(cc.below,bad);
    a.lea(A,C,12*MAX_FUNCS);
    a.load32(R11,R10,132);a.cmp(A,R11);a.jumpIf(cc.above,bad);
    a.mulI(SI,12);a.add(C,SI);a.add(C,R14);a.addI(C,image);
    a.imm(D,0);a.imm(R8,12*MAX_FUNCS);a.sub(R8,SI);a.imported('memset');
    // The suffix includes both immutable pools, so use memmove for overlap.
    a.lea(C,R14,image);a.add(C,B);
    a.lea(D,R14,image+RAW_END);
    a.load(R8,R14,ctx.length);
    a.cmpI(R8,RAW_END);a.jumpIf(cc.below,bad);
    a.subI(R8,RAW_END);a.imported('memmove');
    a.load(A,R14,ctx.length);a.sub(A,DI);a.store(R14,ctx.length,A);
    a.imm(A,0);
  });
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
  const blobs = new Map([['layout', layout], ['grammar', grammar], ['opcodes', opcodes],
    ['packed-prologue', prologue], ['packed-epilogue', epilogue]]);
  emitCli(a,blobs,{ctx,SOURCE_MAX,MAX_IMAGE,contextBytes,inputBase,arenaBase});
  reader(a);
  backend(a);
  for (const fn of functions) new Lower(a, fn, false).emit();
  return makeHostPE(a, blobs);
}
