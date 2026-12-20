// The only instruction encodings needed by Gyeol. No inline assembly in the language.
export const A = 0, C = 1, D = 2, B = 3, SP = 4, BP = 5, SI = 6, DI = 7;
export const R8 = 8, R9 = 9, R10 = 10, R11 = 11, R12 = 12, R13 = 13, R14 = 14, R15 = 15;
export const args = [C, D, R8, R9];
export const cc = {
  overflow: 0, below: 2, aboveEqual: 3, equal: 4, notEqual: 5, belowEqual: 6,
  above: 7, less: 12, greaterEqual: 13, lessEqual: 14, greater: 15
};
const modrm = (mod, reg, rm) => (mod << 6) | ((reg & 7) << 3) | (rm & 7);
const small = n => n >= -128 && n <= 127;

export class Assembler {
  bytes = [];
  symbols = new Map();
  fixups = [];
  functions = [];
  data = new Map();
  next = 0;

  get pos() { return this.bytes.length; }
  emit(...bytes) { this.bytes.push(...bytes); }
  int32(n) { this.emit(n & 255, (n >>> 8) & 255, (n >>> 16) & 255, (n >>> 24) & 255); }
  unique() { return '$' + this.next++; }
  mark(label) {
    if (this.symbols.has(label)) throw new Error('Duplicate code label ' + label);
    this.symbols.set(label, this.pos);
  }
  relative(label) {
    this.fixups.push({offset: this.pos, label});
    this.int32(0);
  }
  literal(text) {
    if (!this.data.has(text)) this.data.set(text, this.unique());
    return this.data.get(text);
  }
  // All branches, imports and data references use signed RIP-relative offsets.
  resolve(textRva, externals) {
    const code = Buffer.from(this.bytes);
    for (const {offset, label} of this.fixups) {
      const dest = this.symbols.has(label) ? textRva + this.symbols.get(label) : externals.get(label);
      if (dest === undefined) throw new Error('Unresolved label ' + label);
      code.writeInt32LE(dest - (textRva + offset + 4), offset);
    }
    return code;
  }
  jump(label) { this.emit(0xe9); this.relative(label); }
  jumpIf(cond, label) { this.emit(0x0f, 0x80 + cond); this.relative(label); }
  call(label) { this.emit(0xe8); this.relative(label); }
  imported(name) { this.emit(0xff, 0x15); this.relative('iat:' + name); }
  ripAddress(reg, label) {
    this.rex(reg, 0);
    this.emit(0x8d, modrm(0, reg, 5));
    this.relative(label);
  }
  ripLoad(reg, label) {
    this.rex(reg, 0);
    this.emit(0x8b, modrm(0, reg, 5));
    this.relative(label);
  }
  rex(reg, rm, wide = true) {
    const prefix = 0x40 | (wide ? 8 : 0) | ((reg >> 3) << 2) | (rm >> 3);
    if (prefix !== 0x40) this.emit(prefix);
  }
  rr(opcode, dest, src) {
    this.rex(src, dest);
    this.emit(opcode, modrm(3, src, dest));
  }
  mov(dest, src) { if (dest !== src) this.rr(0x89, dest, src); }
  xor(dest, src) { this.rr(0x31, dest, src); }
  add(dest, src) { this.rr(0x01, dest, src); }
  sub(dest, src) { this.rr(0x29, dest, src); }
  cmp(left, right) { this.rr(0x39, left, right); }
  test(reg) { this.rr(0x85, reg, reg); }
  mul(dest, src) {
    this.rex(dest, src);
    this.emit(0x0f, 0xaf, modrm(3, dest, src));
  }
  neg(reg) { this.rex(3, reg); this.emit(0xf7, modrm(3, 3, reg)); }
  signExtend() { this.emit(0x48, 0x99); } // cqo: RDX holds the sign mask of RAX
  unsignedProduct(reg) {
    this.rex(4, reg);
    this.emit(0xf7, modrm(3, 4, reg)); // RDX:RAX = RAX * reg
  }
  shiftRight(reg, count) {
    this.rex(5, reg);
    this.emit(0xc1, modrm(3, 5, reg), count);
  }
  divide(reg) {
    this.signExtend();
    this.rex(7, reg);
    this.emit(0xf7, modrm(3, 7, reg));
  }
  bool(cond) {
    this.emit(0x0f, 0x90 + cond, 0xc0); // setcc al
    this.emit(0x0f, 0xb6, 0xc0);        // movzx eax, al
  }
  imm(dest, value) {
    const v = BigInt(value);
    if (v === 0n) {
      this.rex(dest, dest, false);
      this.emit(0x31, modrm(3, dest, dest));
    } else if (v >= 0n && v <= 0xffffffffn) {
      this.rex(0, dest, false);
      this.emit(0xb8 + (dest & 7));
      this.int32(Number(v));
    } else {
      this.rex(0, dest);
      this.emit(0xb8 + (dest & 7));
      this.int32(Number(BigInt.asUintN(32, v)));
      this.int32(Number(v >> 32n));
    }
  }
  arithmetic(group, dest, n) {
    if (!Number.isInteger(n) || n < -2147483648 || n > 2147483647) throw new Error('Invalid imm32');
    this.rex(group, dest);
    this.emit(small(n) ? 0x83 : 0x81, modrm(3, group, dest));
    if (small(n)) this.emit(n & 255);
    else this.int32(n);
  }
  addI(dest, n) { this.arithmetic(0, dest, n); }
  subI(dest, n) { this.arithmetic(5, dest, n); }
  cmpI(dest, n) { this.arithmetic(7, dest, n); }
  mulI(dest, n) {
    this.rex(dest, dest);
    this.emit(small(n) ? 0x6b : 0x69, modrm(3, dest, dest));
    if (small(n)) this.emit(n & 255);
    else this.int32(n);
  }
  mem(opcodes, reg, base, displacement = 0, wide = true) {
    this.rex(reg, base, wide);
    const mode = small(displacement) ? 1 : 2;
    this.emit(...opcodes, modrm(mode, reg, base));
    if ((base & 7) === SP) this.emit(0x24); // SIB with no index
    if (mode === 1) this.emit(displacement & 255);
    else this.int32(displacement);
  }
  load(dest, base, off) { this.mem([0x8b], dest, base, off); }
  load32(dest, base, off) { this.mem([0x8b], dest, base, off, false); }
  loadByte(dest, base) { this.mem([0x0f, 0xb6], dest, base, 0, false); }
  store(base, off, src) { this.mem([0x89], src, base, off); }
  lea(dest, base, off) { this.mem([0x8d], dest, base, off); }

  // Windows x64: the caller provides 32 bytes of home space and aligns RSP to 16.
  // Keep each allocation under one page and describe it for the OS unwinder.
  begin(label, saved, slots) {
    this.mark(label);
    const start = this.pos;
    const unwind = [];
    for (const reg of saved) {
      if (reg >= 8) this.emit(0x41);
      this.emit(0x50 + (reg & 7));
      unwind.unshift(this.pos - start, reg << 4); // UWOP_PUSH_NONVOL
    }
    let size = 32 + 8 * slots;
    if ((size + saved.length * 8) % 16 !== 8) size += 8;
    if (size > 3968) throw new Error('Frame exceeds static limit');
    this.subI(SP, size);
    if (size <= 128) unwind.unshift(this.pos - start, ((size / 8 - 1) << 4) | 2);
    else unwind.unshift(this.pos - start, 1, (size / 8) & 255, size >> 11);
    const frame = {label, start, saved, size, prolog: this.pos - start, unwind};
    this.functions.push(frame);
    return frame;
  }
  end(frame, returns = true) {
    if (returns) {
      this.addI(SP, frame.size);
      for (const reg of [...frame.saved].reverse()) {
        if (reg >= 8) this.emit(0x41);
        this.emit(0x58 + (reg & 7));
      }
      this.emit(0xc3);
    } else {
      this.emit(0xcc); // exit() never returns
    }
    frame.end = this.pos;
  }
}
