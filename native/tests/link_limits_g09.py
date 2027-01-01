"""Check hosted image limits, rel32, object fields and GIB1LINK on the public CLI.

Use --native for the exact compiler sources, --reference for the preceding
released compiler and --out for a new directory. No GiB-sized allocation
is needed to run the real arithmetic on the format and placement boundaries.
"""
import argparse
import hashlib
import json
import re
import struct
import subprocess
import sys
from pathlib import Path

GIB = 1 << 30
U32 = (1 << 32) - 1
I64 = (1 << 63) - 1
MIN = -I64 - 1
HOST = 'windows-x64' if sys.platform == 'win32' else 'linux-x64'
SUFFIX = '.exe' if sys.platform == 'win32' else '.elf'


def require(condition, *details):
    if not condition:
        raise AssertionError(details)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def execute(program, *args, status=0):
    proc = subprocess.run([str(program), *map(str, args)], capture_output=True, timeout=180)
    require(proc.returncode == status and not proc.stderr, program, args, proc.returncode,
            proc.stdout[:300], proc.stderr[:300])
    return proc.stdout


def command(cc, *args, error=None):
    response = json.loads(execute(cc, *args, status=int(error is not None)))
    require(response['ok'] == (error is None), args, response)
    if error:
        require(response['code'] == error and response['message'], args, response)
    return response


def emit(cc, mode, src, dest, target=None, error=None):
    require(not dest.exists(), 'output already exists', dest)
    flags = ['--target', target] if target else []
    command(cc, mode, src, '-o', dest, *flags, error=error)
    require(dest.is_file() if not error else not dest.exists(), mode, dest, error)
    if not error:
        return dest.read_bytes()


def definitions(root, filename, *names):
    # Copy entire source definitions without substituting the values or bodies.
    text = (root / 'src' / filename).read_text(encoding='utf-8')
    for name in names:
        match = re.search(r'^(?:const|fn) ' + re.escape(name) + r'\b.*', text, re.M)
        require(match, filename, name)
        start, end = match.span()
        while text[start:end].count('{') > text[start:end].count('}'):
            end = text.index('\n', end + 1)
        yield text[start:end]


def arithmetic(root, cc, out):
    parts = [
        *definitions(root, 'arena.gy', 'K_LAYOUT_BYTES', 'arena_fits', 'arena_end'),
        *definitions(root, 'word_x64.gy', 'x64_wide', 'x64_rel32'),
        *definitions(root, 'host_scan.gy', 'hs_round'),
        *definitions(root, 'link.gy', 'link_u32', 'link_align', 'link_status', 'link_table_bytes'),
        *definitions(root, 'gir_read.gy', 'G_LINK_HEAD', 'gir_link_end'),
        """fn main(op:i64,a:i64,b:i64,c:i64)->i64 {
    if op == 1 { return link_status(a,b,c); }
    if op == 2 { return link_align(a,b,c); }
    if op == 3 { return link_table_bytes(a); }
    if op == 4 { return gir_link_end(a,b,c); }
    if op == 5 { if link_u32(a) { return 1; } return 0; }
    if op == 6 { if x64_rel32(a,b) { return 1; } return 0; }
    return -2;
}"""]
    source = out / 'link-math.gy'
    source.write_bytes(('\n'.join(parts) + '\n').encode('utf-8'))
    exe = out / ('link-math' + SUFFIX)
    emit(cc, 'build', source, exe, HOST)
    results = []

    def vector(op, expected, a, b=0, c=0):
        actual = execute(exe, op, a, b, c).splitlines()
        require(actual == [str(expected).encode('ascii')], op, a, b, c, expected, actual)
        results.append([op, a, b, c, expected])

    for delta in (-1, 0, 1):
        for a, b, c in ((GIB+delta, 0, 0), (GIB, GIB+delta, 0),
                        (GIB, GIB-4096, 4096+delta), (0, 0, 2*GIB+delta),
                        (GIB, U32-GIB-4096, 4096+delta), (0, 0, U32+delta),
                        (GIB, I64-GIB-4096, 4096+delta)):
            vector(1, 411 if a+b+c > I64 else 0, a, b, c)
        for size in (1 << 31, 1 << 32, 1 << 62):
            n = size+delta
            vector(5, int(n <= U32), n)
            vector(4, 16+n if n <= U32 else -1, n, 1, n+17)
        n = U32//4096*4096+delta
        aligned = ((n+4095)//4096)*4096
        vector(2, aligned if aligned <= U32 else -1, n, 4096, U32)
        vector(6, int(delta <= 0), 0, (1 << 31)-1+delta)
        vector(6, int(delta <= 0), (1 << 31)+delta, 0)
    for n in (MIN, -1, I64):
        for args in ((n, 0, 0), (1, n, 0), (1, 1, n)):
            vector(1, 0 if min(args) >= 0 and sum(args) <= I64 else 411, *args)
        vector(5, 0, n)
        vector(4, -1, n, 1, I64)
        vector(6, 0, n, 0)
    last_page = (I64//4096)*512
    for n in (0, 1, 511, 512, 513, 2*GIB//8-1, 2*GIB//8, 2*GIB//8+1,
              last_page-1, last_page, last_page+1, U32//8, U32//8+1, I64, MIN, -1):
        need = max(4096, ((n*8+4095)//4096)*4096)
        vector(3, need if 0 <= n and need <= I64 else -1, n)
    for a, step, limit in ((I64, 8, I64), (I64-7, 8, I64), (I64, 1, I64),
                           (MIN, 1, I64), (8, 0, 8), (8, -1, 8), (1, I64, I64)):
        end = ((a+step-1)//step)*step if step > 0 and a >= 0 else -1
        vector(2, end if end <= limit else -1, a, step, limit)
    for a, b, total in ((U32, U32, 16+2*U32), (U32, U32, 15+2*U32),
                        (1, U32+1, 18+U32), (0, 1, 17), (1, 0, 17), (1, 1, MIN)):
        expected = 16+a if 0 < a <= U32 and 0 < b <= U32 and 16+a+b == total else -1
        vector(4, expected, a, b, total)
    vector(6, 1, I64-1, I64)
    vector(6, 1, I64, I64-1)
    return results


def executable_bytes(data, target):
    """Extract executable ranges only, independently from compiler metadata."""
    def read(at, fmt):
        return struct.unpack_from('<' + fmt, data, at)

    ranges = []
    if target == 'windows-x64':
        pe, = read(60, 'I')
        require(data[:2] == b'MZ' and data[pe:pe+4] == b'PE\0\0', 'PE header')
        machine, count, size = read(pe+4, 'HH12xH')
        require(machine == 0x8664 and read(pe+24, 'H') == (0x20b,), 'PE32+')
        for i in range(count):
            length, at, flags = read(pe+24+size+i*40+16, 'II12xI')
            if flags & 0x20000000:
                ranges.append((at, length))
    else:
        require(data[:6] == b'\x7fELF\x02\x01' and read(18, 'H') == (62,), 'ELF64')
        table, = read(32, 'Q')
        stride, count = read(54, 'HH')
        require(stride == 56, 'ELF64 program header')
        for i in range(count):
            kind, flags, at, length = read(table+i*stride, 'IIQ16xQ')
            if kind == 1 and flags & 1:
                ranges.append((at, length))
    require(ranges and all(0 < n <= len(data)-p for p, n in ranges), ranges)
    return [data[p:p+n] for p, n in ranges]


def linked(cc, reference, out):
    records = b'fn 0 i64\nbb 0 1 1 i64\ncall i64 2 linkadd 1 1\nret i64 2\nend\n'
    declaration = b'@spec {range0:-8 7 result:add(x0,1)}\nfn linkadd(x:i64)->i64{return x+1;}\n'
    text = b'gir1\nlink ' + str(len(records)).encode('ascii') + b'\n' + records + declaration
    gir = out / 'link.gir'
    gir.write_bytes(text)
    packed = out / 'link.gib'
    legacy = out / 'legacy.gib'
    bundle = emit(cc, 'ir-pack', gir, packed)
    require(bundle == emit(reference, 'ir-pack', gir, legacy), 'GIB1LINK wire format changed')
    require(bundle[:8] == b'GIB1LINK', 'linked header')
    n, size = struct.unpack_from('<II', bundle, 8)
    require(len(bundle) == 16+n+size and bundle[16+n:] == declaration, n, size)
    for name, compiler, src in (('cross-new', cc, legacy), ('cross-old', reference, packed)):
        require(emit(compiler, 'ir-dump', src, out / (name+'.gir')) == text, name)
    converted = out / 'crlf.gir'
    converted.write_bytes(text.replace(b'\n', b'\r\n'))
    require(emit(cc, 'ir-pack', converted, out / 'crlf.gib') == bundle, 'CRLF normalization')
    for source in (gir, legacy, packed):
        command(cc, 'check', source, '--json')

    results = {'wireSHA256': digest(bundle), 'records': n, 'declarations': size}
    for target in ('windows-x64', 'linux-x64'):
        found = {}
        for mode in ('object', 'header', 'proof', 'build'):
            extension = ('.exe' if target == 'windows-x64' else '.elf') if mode == 'build' else '.out'
            key = target + '-' + mode
            before = emit(reference, mode, legacy, out / ('legacy-'+key+extension), target)
            new = out / (key+extension)
            data = emit(cc, mode, packed, new, target)
            require(emit(cc, mode, gir, out / ('text-'+key+extension), target) == data,
                    'text and binary disagree', key)
            if mode == 'build':
                code = executable_bytes(data, target)
                require(code == executable_bytes(before, target), 'executable bytes changed', key)
                results[key+'-code'] = [digest(part) for part in code]
                if target == HOST:
                    for a in (-8, 0, 7):
                        require(execute(new, a).splitlines() == [str(a+1).encode()], key, a)
            require(data == before, 'changed complete artifact', key)
            results[key] = dict(sha256=digest(data), sameFile=data == before)
            found[mode] = data
        symbol, = json.loads(found['proof'])['exports']
        body = bytes.fromhex(symbol['hex'])
        require(body and found['object'].count(body) == 1 and found['build'].count(body) == 1,
                'proof body differs from executable or object', target)
        require(symbol['symbol'] == 'linkadd' and symbol['spec']['cases'] == 16 and
                b'linkadd' in found['header'], 'bad export', target)

    key = struct.pack('<q', -7) + b'linkadd'
    require(bundle.count(key) == 1, 'unexpected callee encoding')
    bad = [('short', bundle[:-1]), ('long', bundle+b'\n'),
           ('name-min', bundle.replace(key, struct.pack('<q', MIN)+key[8:])),
           ('name-huge', bundle.replace(key, struct.pack('<q', -I64)+key[8:]))]
    for i, (x, y) in enumerate(((0, size+n), (size+n, 0), (n-1, size+1), (n+1, size-1),
                                (1 << 31, size), (n, 1 << 31), (U32, size), (n, U32), (U32, U32))):
        bad.append(('length-'+str(i), bundle[:8]+struct.pack('<II', x, y)+bundle[16:]))
    for name, data in bad:
        src = out / (name+'.gib')
        src.write_bytes(data)
        for mode in ('ir-dump', 'build', 'proof'):
            emit(cc, mode, src, out / (name+'-'+mode+SUFFIX), error='S343')
    for nbad in (0, -1, len(records)-1, len(records)+1, 1 << 31, 1 << 32, I64, I64+1):
        src = out / ('bad-count-'+str(nbad)+'.gir')
        src.write_bytes(b'gir1\r\nlink '+str(nbad).encode()+b'\r\n'+records+declaration)
        emit(cc, 'ir-pack', src, src.with_suffix('.gib'), error='S343')
    wrong = out / 'bad-contract.gib'
    wrong.write_bytes(bundle.replace(b'return x+1', b'return x-1'))
    for mode in ('build', 'object', 'header', 'proof'):
        emit(cc, mode, wrong, out / ('wrong-'+mode+SUFFIX), error='S324')
    results['invalidBundles'] = [name for name, _ in bad]
    return results


def hosted(cc, reference, out):
    # Exercise a user call and both directions of a conditional.
    src = out / 'hosted.gy'
    src.write_bytes(b'fn choose(a:i64,b:i64)->i64{if a<b{return a+1;}return b-1;}\n'
                    b'fn main(a:i64,b:i64)->i64{return choose(a,b);}\n')
    result = {}
    for target in ('windows-x64', 'linux-x64'):
        ext = '.exe' if target == 'windows-x64' else '.elf'
        filename = 'hosted-' + target + ext
        old = emit(reference, 'build', src, out / ('old-'+filename), target)
        path = out / filename
        new = emit(cc, 'build', src, path, target)
        code = executable_bytes(new, target)
        require(code == executable_bytes(old, target), 'machine code changed', target)
        require(new == old, 'small program file changed', target)
        if target == HOST:
            for a, b in ((MIN, 2), (-1, -5), (0, 0), (U32, I64), (I64, 1 << 32)):
                expected = a+1 if a < b else b-1
                require(execute(path, a, b).splitlines() == [str(expected).encode()], target, a, b)
        result[target] = dict(code=[digest(data) for data in code], old=digest(old), new=digest(new))
    return result


def large_objects(cc, out):
    # The first count beyond COFF's 16-bit number of three relocations
    # per function also exercises sparse strings in both object formats.
    count = 0xffff // 3 + 1
    source = out / 'export-rows.gy'

    def name(i):
        return ('wide_' + str(i) + '_' + 'q'*112).encode('ascii')

    with source.open('xb') as stream:
        for i in range(count):
            stream.write(b'@machine_contract {target:x86_64 max_bytes:8}\nfn ' + name(i)
                         + b'(x:u32,y:u32)->u32 {kernel u32 {return sub_sat(x,y);}}\n')

    def read(at, fmt):
        return struct.unpack_from('<' + fmt, raw, at)

    report = {'sourceSHA256': digest(source.read_bytes()), 'exports': count}
    for target in ('windows-x64', 'linux-x64'):
        win = target == 'windows-x64'
        raw = emit(cc, 'object', source, out / ('exports.obj' if win else 'exports.o'), target)
        require(len(raw) > 4*1024**2, 'did not cross the former object buffer', target, len(raw))
        if win:
            machine, sections, symbols, total = read(0, 'HH4xII')
            require((machine, sections, total) == (0x8664, 3, count+2), 'COFF header')
            text_size, text = read(36, 'II')
            pdata_size, pdata, relocs = read(116, 'III')
            short_count, flags = read(132, 'H2xI')
            require(pdata_size == count*12 and pdata+pdata_size == relocs and
                    flags & 0x01000000 and short_count == 0xffff, 'COFF extended relocations')
            require(read(relocs, 'IIH') == (3*count+1, 0, 0) and
                    relocs+(3*count+1)*10 == symbols, 'COFF relocation table')
            for i in range(3*count):
                require(read(relocs+(i+1)*10, 'IIH') == (i*4, int(i % 3 == 2), 3), 'ADDR32NB', i)
            strings = symbols + 18*total
            size, = read(strings, 'I')
            require(strings+size == len(raw), 'COFF strings')
        else:
            require(raw[:6] == b'\x7fELF\x02\x01' and read(16, 'HH') == (1, 62), 'ELF64 ET_REL')
            sh, = read(40, 'Q')
            require(read(58, 'HH') == (64, 6) and sh+6*64 == len(raw), 'ELF section table')
            text, text_size = read(sh+64+24, 'QQ')
            symbols, symbol_size = read(sh+128+24, 'QQ')
            strings, size = read(sh+192+24, 'QQ')
            require(symbol_size == (count+1)*24 and strings+size <= symbols and
                    symbols+symbol_size <= sh, 'ELF64 symbols and strings')
        previous = -1
        for i in range(count):
            if win:
                zero, offset, address, section = read(symbols+(i+2)*18, 'IIIH')
                begin, end = read(pdata+12*i, 'II')
                require(zero == 0 and begin == address < end <= text_size, 'COFF adapter', i)
            else:
                offset, section, address, length = read(symbols+(i+1)*24, 'I2xHQQ')
                require(0 < length <= text_size-address, 'ELF symbol size', i)
            require(section == 1 and previous < address < text_size and text+address < len(raw),
                    'bad symbol address', i, address)
            previous = address
            require(0 < offset < size, 'bad string offset', i, offset)
            at = strings + offset
            end = raw.index(b'\0', at, strings+size)
            require(raw[at:end].endswith(b'_'+name(i)), 'bad exported name', target, i)
        report[target] = dict(fileBytes=len(raw), symbols=symbols, strings=strings, sha256=digest(raw))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', required=True, type=Path)
    parser.add_argument('--reference', required=True, type=Path)
    parser.add_argument('--native', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--large-objects', action='store_true', help='cross the old section and relocation limits')
    args = parser.parse_args()
    cc, reference, out = args.compiler.resolve(), args.reference.resolve(), args.out.resolve()
    out.mkdir(parents=True)
    report = dict(compiler=digest(cc.read_bytes()), reference=digest(reference.read_bytes()))
    description = command(cc, 'explain', 'S411')
    require(description['code'] == 'S411' and '64-bit' in description['message'] and 'target' in description['message'], description)
    report['arithmetic'] = arithmetic(args.native.resolve(), cc, out)
    report['hosted'] = hosted(cc, reference, out)
    report['linked'] = linked(cc, reference, out)
    if args.large_objects:
        report['largeObjects'] = large_objects(cc, out)
    (out / 'report.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print('Verified link arithmetic, executable ranges and GIB1LINK in', out)


if __name__ == '__main__':
    main()
