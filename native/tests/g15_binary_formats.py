"""Independent file readers for g15_image_bounds.py. All offsets are bytes.

The hosted fixture contains only direct calls, local control flow and one
read-only lookup table. Fail on a different code shape. No compiler IR,
encoder routines, trace or source-size estimate supplies a passing verdict.
"""
from dataclasses import dataclass
from hashlib import sha256
import re
from struct import unpack_from, pack
import subprocess

GIB = 1 << 30
PE_SPAN = (1 << 32)-1  # PE SizeOfImage and RVAs are DWORDs.
SPAN = (1 << 63)-1     # Common checked file and virtual positions.
REL32 = 1 << 31      # A signed branch displacement is measured after the field.


def check(ok, *details):
    if not ok:
        raise ValueError(details)


def read(data, at, fmt):
    check(0 <= at <= len(data), 'bad file offset', at)
    return unpack_from('<' + fmt, data, at)


def align(value, unit):
    check(value >= 0 and unit > 0 and not unit & (unit - 1), 'bad alignment', value, unit)
    return (value + unit - 1) & -unit


def spans(ranges, limit):
    previous = 0
    for base, length in sorted(ranges):
        if not length:
            continue
        check(previous <= base <= limit and 0 < length <= limit - base,
              'overlap or out of range', previous, base, length, limit)
        previous = base + length
    return previous


@dataclass(frozen=True)
class Region:
    off: int
    size: int
    va: int
    mem: int
    flags: int

    def file(self, address, length=1):
        delta = address - self.va
        check(0 <= delta <= self.size and 0 < length <= self.size - delta,
              'address does not map to file', self, address, length)
        return self.off + delta


def pe(data, functions):
    p, = read(data, 60, 'I')
    sig, cpu, count, width = read(data, p, '4sHH12xH')
    check(data[:2] == b'MZ' and (sig, cpu) == (b'PE\0\0', 0x8664), 'expected AMD64 PE')
    h = p + 24
    magic, raw_code, entry, rva, image_base, page, sector = read(data, h, 'H2xI8xIIQII')
    image_size, headers = read(data, h + 56, 'II')
    check(magic == 0x20b and width >= 144 and read(data, h+108, 'I')[0] >= 4,
          'incomplete PE32+ directories')
    check(h + width + 40*count <= headers <= len(data) and headers % sector == 0, 'PE headers')
    check(0 < sector <= page and align(image_size, page) == image_size, 'PE alignment')
    sections = {}
    for i in range(count):
        name, mem, va, size, off, flags = read(data, h + width + 40*i, '8sIIII12xI')
        name = name.rstrip(b'\0').decode('ascii')
        check(name not in sections and va % page == 0 and off % sector == size % sector == 0,
              'section alignment or duplicate', name)
        sections[name] = Region(off, size, va, mem, flags)
    stored = [(0, headers)] + [(s.off, s.size) for s in sections.values()]
    spans(stored, len(data))
    mapped = [(0, headers)] + [(s.va, max(s.mem, s.size)) for s in sections.values()]
    top = spans(mapped, PE_SPAN)
    check(align(top, page) == image_size <= PE_SPAN, 'PE virtual span', top, image_size)
    text, table, work = (sections[n] for n in ('.text', '.gconst', '.gwork'))
    check(text.flags & 0x20000000 and not text.flags & 0x80000000 and
          table.flags & 0xe0000000 == 0x40000000 and work.flags & 0xe0000000 == 0xc0000000,
          'PE permissions')
    check(text.size == raw_code and text.va == rva and raw_code <= PE_SPAN, 'PE code size')
    text.file(entry)
    exc, nbytes = read(data, h + 136, 'II')
    check(nbytes % 12 == 0 and nbytes >= functions*12, 'PE exception directory', nbytes)
    where = sections['.pdata'].file(exc, nbytes)
    records = []
    for pos in range(where, where+nbytes, 12):
        start, end, unwind = read(data, pos, 'III')
        check(start < end and start >= (records[-1][1] if records else 0), 'PE frame order', pos)
        text.file(start, end-start)
        check(any(s.va <= unwind < s.va+s.size for s in sections.values()), 'PE unwind', pos)
        records.append((start, end))
    user = [(text.file(a), text.file(b-1)+1) for a, b in records[-functions:]]
    used = user[-1][1] - text.off
    check(align(used, sector) == raw_code, 'unknown text suffix', used, raw_code)
    return text, table, user, dict(imageBase=image_base, virtualEnd=image_size,
                                   codeResident=text.mem, codeRaw=raw_code, used=used,
                                   fileAlignment=sector, records=len(records))


def elf(data, packed_size, first):
    kind, cpu, version, entry, at, _, _, _, width, count = read(data, 16, 'HHIQQQIHHH')
    check(data[:7] == b'\x7fELF\x02\x01\x01' and kind in (2, 3) and cpu == 62 and
          version == 1 and width == 56 and at + width*count <= len(data), 'ELF64 header')
    loads = []
    for i in range(count):
        typ, flags, off, va, _, size, mem, page = read(data, at+i*width, 'IIQQQQQQ')
        if typ == 1:
            check(size <= mem and (page in (0, 1) or
                  (not page & (page-1) and (va-off) % page == 0)), 'ELF load alignment', i)
            loads.append(Region(off, size, va, mem, flags))
    check([s.flags for s in loads] == [4, 5, 6, 4], 'unexpected static PT_LOAD flags', loads)
    spans([(s.off, s.size) for s in loads], len(data))
    top = spans([(s.va, s.mem) for s in loads], SPAN)
    rx, table = loads[1], loads[-1]
    rx.file(entry)
    # The executable PT_LOAD includes the ELF runtime before the packed text.
    # Match the PE payload from the end, then verify the loader marker, actual
    # calls, all user functions and RIP targets in the ELF independently.
    prefix = rx.size-packed_size
    check(prefix >= 0 and read(data, 512, 'I') == (first,), 'ELF packed code offset', prefix)
    text = Region(rx.off+prefix, packed_size, rx.va+prefix, packed_size, rx.flags)
    return text, table, dict(virtualEnd=top, executableLoad=rx.size, loaderEntry=rx.file(entry),
                             packedOffset=text.off, runtimePrefix=prefix)


def disassemble(tool, path, raw, start, end):
    cmd = [tool, '-D', '-z', '-w', '-b', 'binary', '-m', 'i386:x86-64', '-M', 'intel',
           '--start-address='+str(start), '--stop-address='+str(end), path]
    p = subprocess.run(cmd, capture_output=True, timeout=90)
    check(p.returncode == 0 and not p.stderr, 'objdump failed', p.stderr[:300])
    cursor = start
    for line in p.stdout.decode('utf8').lower().splitlines():
        item = re.match(r'^\s*([0-9a-f]+):\s+((?:[0-9a-f]{2}\s+)+)(\S+)\s*(.*)$', line)
        if not item:
            continue
        pc, encoded, op, args = item.groups()
        pc, encoded = int(pc, 16), bytes.fromhex(encoded)
        check(pc == cursor and raw[pc:pc+len(encoded)] == encoded and
              op not in ('.byte', '(bad)', 'rex', 'data16'), 'invalid decode', line)
        cursor += len(encoded)
        yield pc, encoded, op, args
    check(start < cursor == end, 'incomplete disassembly', start, cursor, end)

def direct(pc, code, args):
    check(len(code) == 5 and code[0] in (0xe8, 0xe9) or
          len(code) == 6 and code[0] == 15 and 0x80 <= code[1] < 0x90,
          'expected direct rel32', pc, code.hex())
    disp, = read(code, len(code)-4, 'i')
    target = pc + len(code) + disp
    check(int(args, 16) == target, 'decoder rel32 mismatch', pc, target, args)
    return target


def loader_call(tool, image, raw, entry, main):
    # Only decode the startup prefix through the first direct call to main.
    for pc, code, op, args in disassemble(tool, image, raw, entry, min(main, entry+4096)):
        if op == 'call' and code[:1] == b'\xe8' and direct(pc, code, args) == main:
            return pc
    raise ValueError(('no startup call to main', main))


def function(tool, image, raw, lo, hi, expected_calls, expected_refs):
    starts, jumps, calls, refs = set(), set(), [], []
    for pc, code, op, args in disassemble(tool, image, raw, lo, hi):
        starts.add(pc)
        if op == 'call':
            calls.append((pc, direct(pc, code, args)))
        elif op.startswith('j'):
            jumps.add(direct(pc, code, args))
        elif op == 'ret':
            check(pc+len(code) == hi, 'unexpected early ret', pc)
        if 'rip' in args:
            check(op == 'lea' and code[-5] & 0xc7 == 5 and '# ' in args,
                  'unexpected RIP-relative form', pc, args)
            delta, = read(code, len(code)-4, 'i')
            check(pc+len(code)+delta == int(args.split('# ')[1], 16),
                  'decoder RIP mismatch', pc)
            refs.append(pc+len(code)-4-lo)
    check(op == 'ret' and code == b'\xc3' and jumps <= starts, 'bad exit or jump boundary', lo)
    check([q for p, q in calls] == expected_calls and len(refs) == expected_refs,
          'wrong direct callees or constant references', lo, calls[:3], expected_refs, len(refs))
    return refs, calls, len(starts)


def references(raw, lo, hi, offsets, text, table):
    # Recheck every displacement even when reusing a decoded shape. Only mask
    # the exact four-byte fields whose instruction boundaries were established.
    shape = bytearray(raw[lo:hi])
    for offset in offsets:
        delta, = read(shape, offset, 'i')
        address = text.va + lo + offset + 4 - text.off + delta
        check(address == table.va, 'wrong RIP target', lo+offset, address, table.va)
        shape[offset:offset+4] = bytes(4)
    return shape


def audit_image(tool, image, spec, constant_bytes, expected, pe_frames=None, symbols=None):
    raw = image.read_bytes()
    if pe_frames is None:
        text, table, frames, report = pe(raw, len(spec))
        relative = [(a-text.off, b-text.off) for a,b in frames]
        entry = text.file(read(raw, read(raw, 60, 'I')[0]+40, 'I')[0])
    else:
        relative, packed_size = pe_frames
        text, table, report = elf(raw, packed_size, relative[0][0])
        frames = [(a+text.off, b+text.off) for a,b in relative]
        entry = report['loaderEntry']
    used = relative[-1][1]
    check(used == expected, 'recalibrate fixture, final machine-code extent differs', used, expected)
    check(table.file(table.va, len(constant_bytes)) == table.off and
          raw[table.off:table.off+len(constant_bytes)] == constant_bytes, 'wrong table bytes')
    check(len(frames) == len(spec), 'missing frame')
    positions = {name:frame[0] for name,frame in zip(spec, frames)}
    startup = loader_call(tool, image, raw, entry, positions['main'])
    call_count, ref_count, instructions, cache = 0, 0, 0, {}
    calls, largest = [], 0
    first_ref, last_ref = None, None
    for (name, (expected_names, nrefs)), (start, end) in zip(spec.items(), frames):
        check(text.off <= start < end <= text.off+text.size, 'function outside code', name)
        if symbols is not None:
            body = symbols[name]
            check(start < body['start'] < body['end'] < end, 'inspect outside function', name)
        targets = [positions[n] for n in expected_names]
        key = (end-start, nrefs)
        largest = max(largest, end-start)
        if not targets and key in cache:
            exemplar, offsets, count = cache[key]
            check(references(raw, start, end, offsets, text, table) == exemplar,
                  'leaf bytes differ outside decoded RIP fields', name)
        else:
            offsets, actual_calls, count = function(tool, image, raw, start, end, targets, nrefs)
            normalized = references(raw, start, end, offsets, text, table)
            if not targets:
                cache[key] = normalized, offsets, count
            for pc, destination in actual_calls:
                calls.append(dict(caller=name, fileSite=pc, fileTarget=destination,
                                  siteVA=pc-text.off+text.va, targetVA=destination-text.off+text.va,
                                  rel32=destination-pc-5))
            call_count += len(actual_calls)
        if offsets:
            first_ref = first_ref or start+offsets[0]
            last_ref = start+offsets[-1]
        ref_count += len(offsets)
        instructions += count
    check(min(x['rel32'] for x in calls) < 0 < max(x['rel32'] for x in calls), 'call directions')
    check(call_count == len(frames)-1 and first_ref and last_ref, 'unexpected call graph')
    report.update(sha256=sha256(raw).hexdigest(), fileBytes=len(raw), used=used,
                  packedCode=text.size, codeFileStart=text.off, codeVA=text.va, startupCall=startup,
                  entryFile=positions['main'], machineBytes=sum(b-a for a,b in frames),
                  userFunctions=len(frames), maxFunction=largest, instructions=instructions,
                  directCalls=call_count, forward=max(calls, key=lambda c:c['rel32']),
                  backward=min(calls, key=lambda c:c['rel32']), tableFile=table.off, tableVA=table.va,
                  tableRefs=ref_count, firstDispFile=first_ref, lastDispFile=last_ref,
                  firstDisp=read(raw, first_ref, 'i')[0], lastDisp=read(raw, last_ref, 'i')[0],
                  lastRetFile=frames[-1][1]-1, leafShapes=len(cache))
    return report, (relative, text.size)


def object_name(data, index, start, size, abi, number):
    check(0 < index < size and start+size <= len(data), 'string offset', index)
    end = data.find(b'\0', start+index, start+size)
    name = data[start+index:end]
    check(end >= 0 and name.startswith(b'gyeol_v1_'+abi) and
          name.endswith(('_w%d' % number).encode()), 'wrong export', number, name[:70])


def elf_leaves(raw, n):
    check(raw[:6] == b'\x7fELF\x02\x01' and read(raw, 16, 'HH') == (1, 62), 'ET_REL')
    sh, width, count, strings = read(raw, 40, 'Q10xHHH')
    check(width == 64 and sh + count*width == len(raw) and strings < count, 'section table')
    fields = [read(raw, sh+width*i, 'IIQQQQIIQQ') for i in range(count)]
    spans([(0, 64), (sh, count*width)] + [(r[4], r[5]) for r in fields], len(raw))
    code_id, = [i for i,r in enumerate(fields) if r[1] == 1 and r[2] & 4]
    section = fields[code_id]
    sym, = [r for r in fields if r[1] == 2]
    check(sym[9] == 24 and sym[5] == (n+1)*24 and sym[6] < count, 'ELF symbol table')
    names = fields[sym[6]]
    check(names[1] == 3, 'ELF strings')
    result, previous = [], 0
    for i in range(n):
        name, info, vis, idx, value, size = read(raw, sym[4]+24*(i+1), 'IBBHQQ')
        check((info, vis, idx) == (18, 0, code_id) and previous <= value < section[5] and
              0 < size <= section[5]-value, 'invalid 64-bit symbol interval', i, value, size)
        object_name(raw, name, names[4], names[5], b's', i)
        result.append((section[4]+value, size))
        previous = value+size
    return result


def coff_records(raw, n):
    machine, count, _, sym, symbols, optional = read(raw, 0, 'HHIIIH')
    check((machine, count, symbols, optional) == (0x8664, 3, n+2, 0), 'AMD64 COFF header')
    text, unwind, pdata = [read(raw, 20+40*i, '8sIIIIIIHHI') for i in range(3)]
    check([s[0].rstrip(b'\0') for s in (text, unwind, pdata)] == [b'.text', b'.xdata', b'.pdata'],
          'COFF section order')
    check(pdata[3] == n*12 and text[9] & 0x20000000, 'function table size')
    relocated = 3*n
    extension = bool(pdata[9] & 0x01000000)
    check(extension == (relocated >= 0xffff) and pdata[7] == min(relocated, 0xffff),
          'COFF relocation count or overflow flag', pdata[7], relocated)
    off = pdata[5]
    if extension:
        check(read(raw, off, 'IIH') == (relocated+1, 0, 0), 'wrong extended count')
        off += 10
    check(off + 10*relocated == sym, 'truncated relocation table')
    names = sym + 18*symbols
    size, = read(raw, names, 'I')
    check(names+size == len(raw), 'COFF string table')
    spans([(0, 20+40*count), (pdata[5], sym-pdata[5]), (sym, len(raw)-sym)] +
          [(s[4], s[3]) for s in (text, unwind, pdata)], len(raw))
    for i in range(relocated):
        check(read(raw, off+10*i, 'IIH') == (4*i, int(i%3 == 2), 3), 'ADDR32NB', i)
    for i,section in enumerate((text,unwind)):
        check(read(raw, sym+18*i, '8sIHHBB') == (section[0], 0, i+1, 0, 3, 0),
              'wrong relocation symbol', i)
    entries, previous = [], 0
    for i in range(n):
        start, stop, uw = read(raw, pdata[4]+12*i, 'III')
        zero, name, value, idx, kind, storage, aux = read(raw, sym+18*(i+2), 'IIIHHBB')
        check((zero, idx, kind, storage, aux) == (0, 1, 32, 2, 0) and
              previous <= start == value < stop <= text[3] and uw < unwind[3], 'COFF entry', i)
        object_name(raw, name, names, size, b'w', i)
        entries.append((text[4]+start, text[4]+stop))
        previous = stop
    return entries, text[4], relocated, extension


def audit_objects(tool, coff_file, elf_file, n):
    raw, other = coff_file.read_bytes(), elf_file.read_bytes()
    leaves = elf_leaves(other, n)
    entries, offset, records, extension = coff_records(raw, n)
    start, stop = entries[0]
    instructions = list(disassemble(tool, coff_file, raw, start, stop))
    call, = [(pc, code, args) for pc,code,op,args in instructions if op == 'call']
    direct(*call)
    check(instructions[-1][2] == 'ret', 'wrong COFF adapter return')
    field = call[0]+1-start
    shape = raw[start:stop]
    previous = offset
    for i, ((lo, hi), (at, size)) in enumerate(zip(entries,leaves)):
        check(hi-lo == len(shape) and raw[lo:lo+field] == shape[:field] and
              raw[lo+field+4:hi] == shape[field+4:], 'adapter mismatch', i)
        disp, = read(raw, lo+field, 'i')
        dest = lo+field+4+disp
        check(previous <= dest and dest+size <= start and
              raw[dest:dest+size] == other[at:at+size], 'adapter did not call ELF-equivalent leaf', i)
        previous = dest+size
    return dict(coffRelocations=records, extended=extension, firstAdapter=start, lastAdapter=entries[-1][0],
                firstELFLeaf=leaves[0][0], lastELFLeaf=leaves[-1][0], matchingBodies=n)


def boundary_vectors():
    """Big-integer expectations for testing an implementation separately.

    These vectors do not establish that a compiler checks the boundaries.
    Region lengths include any applicable alignment and sparse virtual gaps.
    """
    smax, umax = (1 << 63)-1, (1 << 64)-1
    lengths = sorted({-1, 0, 1, smax, smax+1, umax, umax+1} |
                     {b+d for b in (GIB, REL32, PE_SPAN, 1 << 32, SPAN) for d in (-1, 0, 1)})
    code = [dict(length=n, withinQuota=0 <= n <= SPAN) for n in lengths]
    runs = [(GIB, GIB-4096, n) for n in (4095, 4096, 4097)]
    runs += [(GIB, limit-GIB-4096, n) for limit in (PE_SPAN,SPAN) for n in (4095, 4096, 4097)]
    runs += [(GIB+1, 1, 0), (GIB, GIB, 0), (-1, 0, 1), (1, -1, 1),
             (1, 0, -1), (1, smax, 1), (1, umax, 0), (1, 1 << 32, GIB)]
    layout = [dict(text=a, dataAndGaps=b, constants=c,
                   withinQuota=min(a,b,c) >= 0 and a+b+c <= SPAN)
              for a,b,c in runs]
    displacements = []
    for d in (-REL32-1, -REL32, -REL32+1, -1, 0, 1, REL32-1, REL32, 1 << 32):
        at = 1 << 32
        fits = -REL32 <= d < REL32
        displacements.append(dict(nextIP=at, target=at+d, signedDelta=d, fits=fits,
                                  encoded=pack('<i', d).hex() if fits else None))
    allocations = []
    for width in (1, 8, 10, 12, 18, 24, 64):
        base = 64
        edge = (smax-base)//width
        for count in (-1, 0, edge-1, edge, edge+1, smax):
            top = base + count*width
            allocations.append(dict(base=base, count=count, width=width,
                                    end=top if count >= 0 and top <= smax else None))
    fields = [dict(n=n, unsigned32=0 <= n < 1 << 32, unsigned64=0 <= n <= umax,
                   signed64=-(1 << 63) <= n <= smax)
              for n in [-(1 << 63)-1, -(1 << 63), *lengths]]
    return dict(codeBytes=code, layout=layout, rel32=displacements,
                signedAllocation=allocations, fieldWidths=fields)
