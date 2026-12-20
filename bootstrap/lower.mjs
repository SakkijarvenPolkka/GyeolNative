// Frozen 0.1.0 function lowering pass. Export the per-function emitter to link
// the shared parser with a separate Windows host. The original stays untouched.
import { fail } from './diagnostic.mjs';
import { Assembler, A, D, B, BP, SI, DI, SP, R8, R10, R11, R12, R13, R14, R15, args, cc } from './x64.mjs';
import { emitEntry, emitFailure } from './runtime.mjs';

const pool = [B, SI, DI, R12, R13, R14, BP];
const compare = new Map([
  ['==', cc.equal], ['!=', cc.notEqual], ['<', cc.less], ['<=', cc.lessEqual],
  ['>', cc.greater], ['>=', cc.greaterEqual],
]);
const simple = e => ['ref', 'int', 'bool'].includes(e.kind);
const logical = e => e.op === '&&' || e.op === '||';
const immediate = e => Number(e.value);

// Estimate access frequency from loop nesting and reserve stack space for
// suspended operands and call arguments. All locals live in fixed locations.
function planFrame(fn, optimize) {
  const score = Array(fn.localCount).fill(0);
  let temps = 0;
  function expr(e, weight, depth) {
    if (e.kind === 'ref') score[e.slot] += weight;
    if (e.kind === 'unary' || e.kind === 'group') expr(e.value, weight, depth);
    if (e.kind === 'binary') {
      expr(e.left, weight, depth);
      const save = !logical(e) && !simple(e.right);
      if (save) temps = Math.max(temps, depth + 1);
      expr(e.right, weight, depth + Number(save));
    }
    if (e.kind === 'call') {
      temps = Math.max(temps, depth + e.args.length);
      e.args.forEach((arg, i) => expr(arg, weight, depth + i));
    }
  }
  function block(b, weight) {
    for (const s of b.items) {
      const w = s.kind === 'while' ? Math.min(weight * 8, 65536) : weight;
      if (s.slot !== undefined) score[s.slot] += w;
      if (s.value) expr(s.value, w, 0);
      if (s.test) expr(s.test, w, 0);
      if (s.body) block(s.body, w);
      if (s.other) block(s.other, w);
    }
  }
  block(fn.body, 1);
  const order = score.map((_, i) => i).sort((a, b) => score[b] - score[a]);
  const saved = optimize ? pool.slice(0, order.length) : [];
  const locals = [];
  let stack = 0;
  order.forEach((slot, i) => {
    locals[slot] = i < saved.length ? {reg: saved[i]} : {off: 32 + 8 * stack++};
  });
  if (stack + temps > 490) fail('E405', 'Stack frame too large.', fn.nameSpan,
    'Split nested calls into separate declarations.');
  return {saved, locals, slots: stack + temps, temp: i => 32 + (stack + i) * 8};
}

export class Lower {
  constructor(a, fn, optimize) {
    this.a = a;
    this.fn = fn;
    this.opt = optimize;
    this.frame = planFrame(fn, optimize);
    this.done = a.unique();
    this.errors = new Map();
  }
  error(message) {
    if (!this.errors.has(message)) this.errors.set(message, this.a.unique());
    return this.errors.get(message);
  }
  save(slot, src) {
    const loc = this.frame.locals[slot];
    if (loc.reg !== undefined) this.a.mov(loc.reg, src);
    else this.a.store(SP, loc.off, src);
  }
  atom(e, dest) {
    const a = this.a;
    if (e.kind !== 'ref') return a.imm(dest, e.kind === 'int' ? e.value : Number(e.value));
    const loc = this.frame.locals[e.slot];
    if (loc.reg !== undefined) a.mov(dest, loc.reg);
    else a.load(dest, SP, loc.off);
  }
  // Result of every expression is in RAX. Evaluate left-to-right. Temporaries
  // survive nested calls because the frame is allocated once per activation.
  expr(e, depth = 0) {
    const a = this.a;
    if (simple(e)) return this.atom(e, A);
    if (e.kind === 'group') return this.expr(e.value, depth);
    if (e.kind === 'unary') {
      this.expr(e.value, depth);
      if (e.op === '-') a.neg(A);
      else { a.test(A); a.bool(cc.equal); }
      return;
    }
    if (e.kind === 'call') {
      e.args.forEach((arg, i) => {
        this.expr(arg, depth + i);
        a.store(SP, this.frame.temp(depth + i), A);
      });
      e.args.forEach((_, i) => a.load(args[i], SP, this.frame.temp(depth + i)));
      a.call('fn:' + e.name);
      return;
    }
    if (logical(e)) {
      const no = a.unique(), end = a.unique();
      this.branch(e, false, no, depth);
      a.imm(A, 1);
      a.jump(end);
      a.mark(no);
      a.imm(A, 0);
      a.mark(end);
      return;
    }
    this.binary(e, depth);
    if (compare.has(e.op)) a.bool(compare.get(e.op));
  }
  // If the destination already holds the left operand, x86 can update it
  // directly. Only simple right operands qualify, so evaluation order is unchanged.
  inPlace(dest, op, right) {
    if (dest === undefined || !simple(right)) return false;
    if (right.kind === 'ref') {
      const src = this.frame.locals[right.slot].reg;
      if (src === undefined) return false;
      if (op === '+') this.a.add(dest, src);
      else if (op === '-') this.a.sub(dest, src);
      else if (op === '*') this.a.mul(dest, src);
      else if (compare.has(op)) this.a.cmp(dest, src);
      else return false;
    } else {
      const n = immediate(right);
      if (n < -2147483648 || n > 2147483647) return false;
      if (op === '+') this.a.addI(dest, n);
      else if (op === '-') this.a.subI(dest, n);
      else if (op === '*') this.a.mulI(dest, n);
      else if (compare.has(op)) this.a.cmpI(dest, n);
      else return false;
    }
    return true;
  }
  // For d > 1 and x = abs(dividend) <= 2^63, let s = floor(log2 d).
  // Rounding 2^(64+s)/d upward changes x/d by less than 2^(-1-s),
  // strictly below 1/d. Its floor cannot change. See docs/BACKEND.md.
  constantDivision(op, divisor) {
    const a = this.a;
    const d = divisor < 0n ? -divisor : divisor;
    if (d === 1n) {
      if (op === '%') a.imm(A, 0);
      else if (divisor < 0n) a.neg(A);
      return;
    }
    const shift = d.toString(2).length - 1;
    a.signExtend();
    a.mov(R11, D);
    a.xor(A, D);
    a.sub(A, D); // unsigned magnitude, including 2^63 for MIN
    if (op === '%') a.mov(R8, A);
    if ((d & (d - 1n)) !== 0n) {
      const scale = 1n << BigInt(64 + shift);
      a.imm(R10, (scale + d - 1n) / d);
      a.unsignedProduct(R10);
      a.mov(A, D);
    }
    a.shiftRight(A, shift);
    if (op === '%') {
      if (d <= 2147483647n) a.mulI(A, Number(d));
      else { a.imm(R10, d); a.mul(A, R10); }
      a.sub(R8, A);
      a.mov(A, R8);
    }
    a.xor(A, R11);
    a.sub(A, R11);
    if (op === '/' && divisor < 0n) a.neg(A);
  }
  binary(e, depth) {
    const a = this.a;
    const {left, right, op} = e;
    this.expr(left, depth);
    if (this.opt && (op === '/' || op === '%') && right.kind === 'int' && right.value !== '0') {
      return this.constantDivision(op, BigInt(right.value));
    }
    let reg = R10;
    if (simple(right)) {
      if (this.opt && this.inPlace(A, op, right)) return;
      const loc = right.kind === 'ref' ? this.frame.locals[right.slot] : null;
      if (loc?.reg !== undefined) reg = loc.reg;
      else this.atom(right, R10);
    } else {
      a.store(SP, this.frame.temp(depth), A);
      this.expr(right, depth + 1);
      a.mov(R10, A);
      a.load(A, SP, this.frame.temp(depth));
    }
    if (op === '+') return a.add(A, reg);
    if (op === '-') return a.sub(A, reg);
    if (op === '*') return a.mul(A, reg);
    if (compare.has(op)) return a.cmp(A, reg);
    if (op !== '/' && op !== '%') throw new Error('Unrecognized operator ' + op);
    const p = e.opSpan.start, regular = a.unique(), done = a.unique();
    a.test(reg);
    a.jumpIf(cc.equal, this.error('R001 ' + p.line + ':' + p.column + ' division by zero'));
    // IDIV traps on MIN / -1. The language wraps this case to MIN.
    a.cmpI(reg, -1);
    a.jumpIf(cc.notEqual, regular);
    if (op === '/') a.neg(A);
    else a.imm(A, 0);
    a.jump(done);
    a.mark(regular);
    a.divide(reg);
    if (op === '%') a.mov(A, D);
    a.mark(done);
  }
  branch(e, when, target, depth = 0) {
    const a = this.a;
    if (e.kind === 'group') return this.branch(e.value, when, target, depth);
    if (e.kind === 'unary' && e.op === '!') return this.branch(e.value, !when, target, depth);
    if (logical(e)) {
      const shortcut = e.op === '||'; // true skips RHS of ||, false skips RHS of &&
      const skip = when === shortcut ? target : a.unique();
      this.branch(e.left, shortcut, skip, depth);
      this.branch(e.right, when, target, depth);
      if (skip !== target) a.mark(skip);
    } else if (this.opt && compare.has(e.op)) {
      const left = e.left.kind === 'ref' ? this.frame.locals[e.left.slot].reg : undefined;
      if (!this.inPlace(left, e.op, e.right)) this.binary(e, depth);
      a.jumpIf(compare.get(e.op) ^ Number(!when), target);
    } else {
      this.expr(e, depth);
      a.test(A);
      a.jumpIf(when ? cc.notEqual : cc.equal, target);
    }
  }
  block(b) {
    const a = this.a;
    for (const s of b.items) {
      if (s.kind === 'return') {
        this.expr(s.value);
        a.jump(this.done);
      } else if (s.kind === 'if') {
        const no = a.unique(), end = a.unique();
        this.branch(s.test, false, no);
        this.block(s.body);
        if (s.other) a.jump(end);
        a.mark(no);
        if (s.other) this.block(s.other);
        a.mark(end);
      } else if (s.kind === 'while') {
        const test = a.unique(), body = a.unique();
        a.jump(test);
        a.mark(body);
        this.block(s.body);
        a.mark(test);
        this.branch(s.test, true, body);
      } else {
        const value = s.value;
        const reg = this.frame.locals[s.slot].reg;
        if (reg !== undefined && simple(value)) {
          this.atom(value, reg);
        } else if (reg !== undefined && value.kind === 'binary' &&
                   value.left.kind === 'ref' && value.left.slot === s.slot &&
                   ['+', '-', '*'].includes(value.op) && this.inPlace(reg, value.op, value.right)) {
          continue;
        } else {
          this.expr(value);
          this.save(s.slot, A);
        }
      }
    }
  }
  emit() {
    const {a, fn, frame} = this;
    const f = a.begin('fn:' + fn.name, frame.saved, frame.slots);
    a.cmp(SP, R15);
    const p = fn.nameSpan.start;
    a.jumpIf(cc.below, this.error('R004 ' + p.line + ':' + p.column + ' call stack limit reached'));
    fn.params.forEach((param, i) => this.save(param.slot, args[i]));
    this.block(fn.body);
    for (const [message, label] of this.errors) {
      a.mark(label);
      emitFailure(a, message);
    }
    a.mark(this.done);
    a.end(f);
  }
}
