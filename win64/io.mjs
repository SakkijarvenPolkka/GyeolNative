import { A, B, C, D, SI, DI, SP, R12, R13, R8, R9, R10, R11, R15, args, cc } from '../bootstrap/x64.mjs';

// The saved R15 is the lower stack limit throughout generated code.
// Exit paths never return. Each site supplies its own source position.
export function emitFailure(a, message) {
  const text = message + '\n';
  a.imm(C, 2);
  a.ripAddress(D, a.literal(text));
  a.imm(R8, Buffer.byteLength(text));
  a.imported('_write');
  a.imm(C, 2);
  a.imported('exit');
  a.emit(0xcc);
}

// Parse a strict, signed decimal C string from RCX. Accumulate negative
// digits so that -9223372036854775808 is representable throughout.
function emitParser(a) {
  const frame = a.begin('read-i64', [], 0);
  const bad = a.unique(), first = a.unique(), loop = a.unique(), done = a.unique();
  a.imm(A, 0);
  a.imm(R10, 0);
  a.loadByte(R11, C);
  a.cmpI(R11, 45); // minus
  a.jumpIf(cc.notEqual, first);
  a.imm(R10, 1);
  a.addI(C, 1);
  a.loadByte(R11, C);
  a.mark(first);
  a.mark(loop);
  a.subI(R11, 48);
  a.cmpI(R11, 9);
  a.jumpIf(cc.above, bad);
  a.mulI(A, 10);
  a.jumpIf(cc.overflow, bad);
  a.sub(A, R11);
  a.jumpIf(cc.overflow, bad);
  a.addI(C, 1);
  a.loadByte(R11, C);
  a.test(R11);
  a.jumpIf(cc.notEqual, loop);
  a.test(R10);
  a.jumpIf(cc.notEqual, done);
  a.neg(A);
  a.jumpIf(cc.overflow, bad);
  a.jump(done);
  a.mark(bad);
  emitFailure(a, 'R003 expected a signed 64-bit decimal integer');
  a.mark(done);
  a.end(frame);
}

// The entry frame permanently owns a quiet flag at [rsp+136]. All user
// frames preserve R15, so output helpers can suppress the timed warm-up.
export function emitEntry(a, argc, timed, text=false, unit=false) {
  const frame = a.begin('entry', [R15], 14);
  const badCount = a.unique(), timerError = a.unique();
  const slots = { mode: 40, argc: 48, argv: 56, env: 64, values: 72, start: 104, end: 112, freq: 120, result: 128 };
  a.lea(R15, SP, -512 * 1024);
  a.imm(A, 0);
  a.store(SP, slots.mode, A);
  a.store(SP, 136, A);
  a.lea(A, SP, slots.mode);
  a.store(SP, 32, A); // fifth argument to __getmainargs
  a.lea(C, SP, slots.argc);
  a.lea(D, SP, slots.argv);
  a.lea(R8, SP, slots.env);
  a.imm(R9, 0); // disable wildcard expansion
  a.imported(text?'__wgetmainargs':'__getmainargs');
  a.test(A);a.jumpIf(cc.notEqual,badCount);
  a.load32(A, SP, slots.argc);
  a.cmpI(A, argc + 1);
  a.jumpIf(cc.notEqual, badCount);
  for (let i = 0; i < argc; i++) {
    a.load(A, SP, slots.argv);
    a.load(C, A, 8 * (i + 1));
    a.call(text?'read-text':'read-i64');
    a.store(SP, slots.values + 8 * i, A);
  }
  const invoke = () => {
    for (let i = 0; i < argc; i++) a.load(args[i], SP, slots.values + i * 8);
    a.call('fn:main');
  };
  const timer = (api, slot) => {
    a.lea(C, SP, slot);
    a.imported(api);
    a.test(A);
    a.jumpIf(cc.equal, timerError);
  };
  if (timed) {
    a.imm(A,1);a.store(SP,136,A);
    invoke();
    a.imm(A,0);a.store(SP,136,A);
    timer('QueryPerformanceFrequency', slots.freq);
    timer('QueryPerformanceCounter', slots.start);
  }
  invoke();
  if (timed) {
    a.store(SP, slots.result, A);
    timer('QueryPerformanceCounter', slots.end);
    a.load(R8, SP, slots.end);
    a.load(R9, SP, slots.start);
    a.sub(R8, R9);
    a.load(R9, SP, slots.freq);
    a.load(A, SP, slots.result);
  }
  if(!unit){
    a.mov(D, A);
    a.ripLoad(C, 'format');
    a.imported('printf');
  }else if(timed){
    a.mov(D,R8);a.mov(R8,R9);
    a.ripAddress(C,a.literal('%I64d %I64d\n'));
    a.imported('printf');
  }
  a.imm(C, 0);
  a.imported('exit');
  a.emit(0xcc);
  a.mark(badCount);
  emitFailure(a, text?'R002 expected one text argument':'R002 expected ' + argc + ' integer argument(s)');
  if (timed) {
    a.mark(timerError);
    emitFailure(a, 'R005 performance counter unavailable');
  }
  a.end(frame, false);
  if(text)emitReader(a);else if (argc > 0) emitParser(a);
}

// Convert the one Windows UTF-16 argument to the exact literal ABI:
// u32 byte count, u32 scalar count, bytes, packed u32 code points.
// A Windows command line has <32768 UTF-16 code units. Input memory is
// immutable and valid through the last main result and all output calls.
function emitReader(a){
  const f=a.begin('read-text',[B,SI,DI,R12,R13],6);
  const bad=a.unique(),done=a.unique(),loop=a.unique(),single=a.unique();
  a.mov(B,C);
  a.imported('wcslen');a.cmpI(A,32767);a.jumpIf(cc.above,bad);
  a.mov(SI,A);
  a.mulI(A,7);a.addI(A,9);a.mov(D,A);a.imm(C,1);a.imported('calloc');
  a.test(A);a.jumpIf(cc.equal,bad);
  a.mov(DI,A);
  a.test(SI);a.jumpIf(cc.equal,done);
  a.imm(C,65001);a.imm(D,128); // CP_UTF8, WC_ERR_INVALID_CHARS
  a.mov(R8,B);a.mov(R9,SI);
  a.lea(A,DI,8);a.store(SP,32,A);a.mov(A,SI);a.mulI(A,3);a.store(SP,40,A);
  a.imm(A,0);a.store(SP,48,A);a.store(SP,56,A);
  a.imported('WideCharToMultiByte');a.emit(0x89,0xc0);a.test(A);a.jumpIf(cc.equal,bad);
  a.mem([0x89],A,DI,0,false);a.lea(R13,DI,8);a.add(R13,A);
  a.imm(R12,0);
  a.mark(loop);
  a.mem([0x0f,0xb7],A,B,0,false);a.addI(B,2);a.subI(SI,1);
  a.cmpI(A,0xd800);a.jumpIf(cc.below,single);
  a.cmpI(A,0xdfff);a.jumpIf(cc.above,single);
  a.cmpI(A,0xdbff);a.jumpIf(cc.above,bad); // no lone low surrogate
  a.test(SI);a.jumpIf(cc.equal,bad);
  a.mem([0x0f,0xb7],R10,B,0,false);
  a.subI(R10,0xdc00);a.cmpI(R10,1023);a.jumpIf(cc.above,bad);
  a.addI(B,2);a.subI(SI,1);
  a.subI(A,0xd800);a.mulI(A,1024);a.add(A,R10);a.addI(A,65536);
  a.mark(single);
  a.mem([0x89],A,R13,0,false);a.addI(R13,4);a.addI(R12,1);
  a.test(SI);a.jumpIf(cc.notEqual,loop);
  a.mem([0x89],R12,DI,4,false);
  a.mark(done);a.mov(A,DI);
  const ok=a.unique();a.jump(ok);
  a.mark(bad);emitFailure(a,'R009 invalid Windows text argument or insufficient input storage');
  a.mark(ok);a.end(f);
}

// String equality must compare bytes once a non-interned value can be used.
// The Windows ABI preserves RSI and RDI and requires a clear direction flag.
export function emitStringsEqual(a){
  const f=a.begin('strings-equal',[SI,DI],0);
  const same=a.unique(),different=a.unique(),end=a.unique();
  a.cmp(C,D);a.jumpIf(cc.equal,same);
  a.load32(A,C,0);a.load32(R8,D,0);a.cmp(A,R8);a.jumpIf(cc.notEqual,different);
  a.test(A);a.jumpIf(cc.equal,same);
  a.lea(SI,C,8);a.lea(DI,D,8);a.mov(C,A);a.emit(0xf3,0xa6); // repe cmpsb
  a.bool(cc.equal);a.jump(end);
  a.mark(different);a.imm(A,0);a.jump(end);
  a.mark(same);a.imm(A,1);a.mark(end);a.end(f);
  return f.start;
}

// The number and boolean formats are fixed literals. Text is length-delimited,
// including embedded NULs. Never treat a user string as a format string.
export function emitPrint(a,type){
  const frame=a.begin('print-'+type,[B,SI,DI,R12,R13],10);
  const done=a.unique(),bad=a.unique();
  a.load(A,R15,512*1024+136);a.test(A);a.jumpIf(cc.notEqual,done);
  if(type!==3){
    if(type===1){
      a.mov(D,C);a.ripAddress(C,a.literal('%I64d\n'));
    }else{
      const no=a.unique(),emit=a.unique();
      a.test(C);a.jumpIf(cc.equal,no);
      a.ripAddress(C,a.literal('true\n'));a.jump(emit);
      a.mark(no);a.ripAddress(C,a.literal('false\n'));a.mark(emit);
    }
    a.imported('printf');
    a.emit(0x85,0xc0);a.jumpIf(cc.less,bad);
    a.imm(C,0);a.imported('fflush');a.test(A);a.jumpIf(cc.notEqual,bad);
  }else{
    a.load32(SI,C,0);a.lea(DI,C,8);
    a.imm(C,-11);a.imported('GetStdHandle');a.mov(B,A);
    a.mov(C,B);a.lea(D,SP,72);a.imported('GetConsoleMode');a.mov(R12,A);
    const pipe=a.unique(),newline=a.unique(),clean=a.unique();
    a.test(SI);a.jumpIf(cc.equal,newline);
    a.test(R12);a.jumpIf(cc.equal,pipe);
    // UTF-16 never needs more code units than the input byte count.
    a.mov(C,SI);a.imm(D,2);a.imported('calloc');a.test(A);a.jumpIf(cc.equal,bad);
    a.mov(R13,A);
    a.imm(C,65001);a.imm(D,8);a.mov(R8,DI);a.mov(R9,SI);
    a.store(SP,32,R13);a.store(SP,40,SI);a.imported('MultiByteToWideChar');a.emit(0x89,0xc0);
    a.test(A);a.jumpIf(cc.equal,bad);
    a.mov(DI,R13);a.mov(SI,A);
    function transfer(wide){
      const loop=a.unique();
      a.mark(loop);
      a.mov(C,B);a.mov(D,DI);a.mov(R8,SI);a.lea(R9,SP,64);
      a.imm(A,0);a.store(SP,32,A);a.imported(wide?'WriteConsoleW':'WriteFile');
      a.test(A);a.jumpIf(cc.equal,bad);a.load32(R10,SP,64);
      a.test(R10);a.jumpIf(cc.equal,bad);a.cmp(R10,SI);a.jumpIf(cc.above,bad);
      a.sub(SI,R10);if(wide)a.mulI(R10,2);a.add(DI,R10);
      a.test(SI);a.jumpIf(cc.notEqual,loop);
    }
    transfer(true);a.mov(C,R13);a.imported('free');a.jump(newline);
    a.mark(pipe);transfer(false);
    a.mark(newline);
    a.test(R12);a.jumpIf(cc.equal,clean);
    a.imm(A,0x000a000d);a.store(SP,80,A);a.lea(DI,SP,80);a.imm(SI,2);transfer(true);
    a.jump(done);
    a.mark(clean);a.imm(A,0x000a0d);a.store(SP,80,A);a.lea(DI,SP,80);a.imm(SI,2);transfer(false);
  }
  a.jump(done);
  a.mark(bad);emitFailure(a,'R010 could not write program output');
  a.mark(done);a.imm(A,0);a.end(frame);
  return frame.start;
}
