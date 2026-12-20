import { A, C, D, SP, R8, R9, R10, R11, R15, args, cc } from './x64.mjs';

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

export function emitEntry(a, argc, timed) {
  const frame = a.begin('entry', [R15], 13);
  const badCount = a.unique(), timerError = a.unique();
  const slots = { mode: 40, argc: 48, argv: 56, env: 64, values: 72, start: 104, end: 112, freq: 120, result: 128 };
  a.lea(R15, SP, -512 * 1024);
  a.imm(A, 0);
  a.store(SP, slots.mode, A);
  a.lea(A, SP, slots.mode);
  a.store(SP, 32, A); // fifth argument to __getmainargs
  a.lea(C, SP, slots.argc);
  a.lea(D, SP, slots.argv);
  a.lea(R8, SP, slots.env);
  a.imm(R9, 0); // disable wildcard expansion
  a.imported('__getmainargs');
  a.load32(A, SP, slots.argc);
  a.cmpI(A, argc + 1);
  a.jumpIf(cc.notEqual, badCount);
  for (let i = 0; i < argc; i++) {
    a.load(A, SP, slots.argv);
    a.load(C, A, 8 * (i + 1));
    a.call('read-i64');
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
    invoke(); // warm the same computation before sampling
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
  a.mov(D, A);
  a.ripLoad(C, 'format');
  a.imported('printf');
  a.imm(C, 0);
  a.imported('exit');
  a.emit(0xcc);
  a.mark(badCount);
  emitFailure(a, 'R002 expected ' + argc + ' integer argument(s)');
  if (timed) {
    a.mark(timerError);
    emitFailure(a, 'R005 performance counter unavailable');
  }
  a.end(frame, false);
  if (argc > 0) emitParser(a);
}
