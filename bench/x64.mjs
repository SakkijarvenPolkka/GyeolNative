// A hand-written scalar reference, independent of Gyeol parsing, lowering
// and optimization. Only the two named arithmetic loops below are accepted.
// Use the same Windows entry, argument parsing, output and QPC instrumentation.
import assert from 'node:assert/strict';
import {writeFileSync} from 'node:fs';
import {resolve,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';
import {Assembler,A,C,D,R8,cc} from '../bootstrap/x64.mjs';
import {emitEntry} from '../bootstrap/runtime.mjs';
import {makePE} from '../bootstrap/pe.mjs';

export function handImage(name,timed){
  assert.ok(name==='triangular'||name==='squares');
  const a=new Assembler();
  emitEntry(a,1,timed);
  const f=a.begin('fn:main',[],0);
  a.imm(A,0);                  // total = 0
  a.imm(D,0);                  // i = 0, limit stays in rcx
  a.jump('test');
  while(a.pos%32)a.emit(0x90);
  a.mark('body');
  a.emit(0x48,0xff,0xc2);      // inc rdx
  if(name==='squares'){
    a.mov(R8,D);a.mul(R8,D);   // mov r8, rdx / imul r8, rdx
    a.add(A,R8);               // add rax, r8
  }else a.add(A,D);            // add rax, rdx
  a.mark('test');
  a.cmp(D,C);a.jumpIf(cc.less,'body');
  a.end(f);
  const bytes=makePE(a,timed);
  const hot=name==='squares'?'48ffc24989d04c0fafc24c01c04839ca0f8c':'48ffc24801d04839ca0f8c';
  assert.ok(bytes.includes(Buffer.from(hot,'hex')));
  return bytes;
}

if(process.argv[1]&&resolve(process.argv[1])===fileURLToPath(import.meta.url)){
  const [name,dst,opt]=process.argv.slice(2);
  assert.ok(process.argv.length===4||process.argv.length===5&&opt==='--timed');
  assert.equal(dirname(resolve(dst)),process.cwd());
  assert.ok(dst.endsWith('.exe'));
  writeFileSync(dst,handImage(name,opt==='--timed'),{flag:'wx'});
}
