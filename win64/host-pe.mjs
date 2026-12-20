// Stage-0 host image writer. Derived from Gyeol 0.1.0 src/pe.mjs.
// Additional imports serve the run/test driver only. The user executable writer is unchanged.
const page = 4096, fileAlignment = 512, textRva = page;
const base = 0x140000000n;
const align = (n, step) => Math.ceil(n / step) * step;

class DataSection {
  constructor(rva) {
    this.rva = rva;
    this.items = [];
    this.size = 0;
  }
  add(n, alignment = 1) {
    const offset = align(this.size, alignment);
    const bytes = Buffer.alloc(n);
    this.items.push({offset, bytes});
    this.size = offset + n;
    return {rva: this.rva + offset, bytes};
  }
  string(text, hint = false) {
    const prefix = hint ? 2 : 0;
    const item = this.add(Buffer.byteLength(text) + prefix + 1, hint ? 2 : 1);
    item.bytes.write(text, prefix, 'utf8');
    return item.rva;
  }
  finish() {
    const buffer = Buffer.alloc(this.size);
    for (const {offset, bytes} of this.items) bytes.copy(buffer, offset);
    return buffer;
  }
}

function imports(data, timed, externals, directories) {
  const libraries = [
    ['msvcrt.dll', ['__wgetmainargs', 'printf', '_write', 'exit', 'calloc', 'memcpy',
      'wcscmp', '_wcsicmp', 'wcslen', '_snwprintf', '_wspawnv', 'memcmp', 'memset', 'memmove', 'fflush']],
    ['KERNEL32.dll', ['CreateFileW', 'ReadFile', 'WriteFile', 'CloseHandle', 'GetFileType', 'GetFileSizeEx',
      'GetCurrentProcessId', 'GetTickCount64', 'GetFileInformationByHandle',
      'SetFileInformationByHandle', 'GetLastError', 'Sleep']]
  ];
  const descriptors = data.add(20 * (libraries.length + 1), 4);
  const size = libraries.reduce((n, [, names]) => n + (names.length + 1) * 8, 0);
  const lookup = data.add(size, 8), iat = data.add(size, 8);
  let slot = 0;
  libraries.forEach(([dll, names], index) => {
    const offset = 20 * index;
    descriptors.bytes.writeUInt32LE(lookup.rva + slot, offset);
    descriptors.bytes.writeUInt32LE(data.string(dll), offset + 12);
    descriptors.bytes.writeUInt32LE(iat.rva + slot, offset + 16);
    for (const name of names) {
      const hintName = data.string(name, true);
      lookup.bytes.writeUInt32LE(hintName, slot);
      iat.bytes.writeUInt32LE(hintName, slot);
      externals.set('iat:' + name, iat.rva + slot);
      slot += 8;
    }
    slot += 8; // end of this DLL's table
  });
  directories.set(1, [descriptors.rva, descriptors.bytes.length]);
  directories.set(12, [iat.rva, iat.bytes.length]);
}

function unwindInfo(data, functions) {
  const pdata = Buffer.alloc(functions.length * 12);
  functions.forEach((f, index) => {
    const info = data.add(align(4 + f.unwind.length, 4), 4);
    info.bytes.set([1, f.prolog, f.unwind.length / 2, 0, ...f.unwind]);
    const off = index * 12;
    pdata.writeUInt32LE(textRva + f.start, off);
    pdata.writeUInt32LE(textRva + f.end, off + 4);
    pdata.writeUInt32LE(info.rva, off + 8);
  });
  return pdata;
}

export function makeHostPE(asm, blobs) {
  const timed = false;
  const directories = new Map(), externals = new Map();
  const data = new DataSection(align(textRva + asm.pos, page));
  // The format pointer is the only absolute address in this image.
  const format = data.add(8, 8);
  externals.set('format', format.rva);
  const stringRva = data.string(timed ? '%I64d\n%I64d %I64d\n' : '%I64d\n');
  format.bytes.writeBigUInt64LE(base + BigInt(stringRva));
  const reloc = Buffer.alloc(12);
  reloc.writeUInt32LE(data.rva, 0);
  reloc.writeUInt32LE(12, 4);
  reloc.writeUInt16LE(0xa000, 8); // IMAGE_REL_BASED_DIR64 at offset zero, then padding
  imports(data, timed, externals, directories);
  for (const [text, key] of asm.data) externals.set(key, data.string(text));
  for (const [key, bytes] of blobs) {
    const item = data.add(bytes.length, 8);
    item.bytes.set(bytes);
    externals.set(key, item.rva);
  }
  const pdata = unwindInfo(data, asm.functions);
  const pdataRva = align(data.rva + data.size, page);
  const relocRva = align(pdataRva + pdata.length, page);
  directories.set(3, [pdataRva, pdata.length]);
  directories.set(5, [relocRva, reloc.length]);

  const sections = [
    ['.text', textRva, asm.resolve(textRva, externals), 0x60000020],
    ['.rdata', data.rva, data.finish(), 0x40000040],
    ['.pdata', pdataRva, pdata, 0x40000040],
    ['.reloc', relocRva, reloc, 0x42000040],
  ];
  const pe = 128, opt = pe + 24, table = opt + 240;
  const headerSize = align(table + 40 * sections.length, fileAlignment);
  const rawSizes = sections.map(([, , bytes]) => align(bytes.length, fileAlignment));
  const image = Buffer.alloc(headerSize + rawSizes.reduce((a, b) => a + b, 0));
  const u16 = (off, n) => image.writeUInt16LE(n, off);
  const u32 = (off, n) => image.writeUInt32LE(n, off);
  const u64 = (off, n) => image.writeBigUInt64LE(BigInt(n), off);
  image.write('MZ');
  image.write('GYEOL-SEED\0', 64, 'ascii');
  u32(60, pe);
  image.write('PE\0\0', pe, 'ascii');
  u16(pe + 4, 0x8664);
  u16(pe + 6, sections.length);
  u16(pe + 20, 240);
  u16(pe + 22, 0x22); // executable, large address aware
  u16(opt, 0x20b);
  image[opt + 2] = 1;
  u32(opt + 4, rawSizes[0]);
  u32(opt + 8, image.length - headerSize - rawSizes[0]);
  u32(opt + 16, textRva + asm.symbols.get('entry'));
  u32(opt + 20, textRva);
  u64(opt + 24, base);
  u32(opt + 32, page);
  u32(opt + 36, fileAlignment);
  u16(opt + 40, 6);
  u16(opt + 48, 6);
  u32(opt + 56, align(relocRva + reloc.length, page));
  u32(opt + 60, headerSize);
  u16(opt + 68, 3);
  u16(opt + 70, 0x8160); // high entropy ASLR, dynamic base, NX, terminal server aware
  u64(opt + 72, 2 * 1024 * 1024);
  u64(opt + 80, 4096);
  u64(opt + 88, 1024 * 1024);
  u64(opt + 96, 4096);
  u32(opt + 108, 16);
  for (const [id, [rva, count]] of directories) {
    u32(opt + 112 + id * 8, rva);
    u32(opt + 116 + id * 8, count);
  }
  let rawOffset = headerSize;
  sections.forEach(([name, rva, bytes, flags], index) => {
    const off = table + 40 * index;
    image.write(name, off, 'ascii');
    u32(off + 8, bytes.length);
    u32(off + 12, rva);
    u32(off + 16, rawSizes[index]);
    u32(off + 20, rawOffset);
    u32(off + 36, flags);
    bytes.copy(image, rawOffset);
    rawOffset += rawSizes[index];
  });
  return image;
}
