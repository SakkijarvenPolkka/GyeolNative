"""Parse the object and executable independently of the COFF emitter."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
from struct import unpack_from
from tempfile import TemporaryDirectory
import argparse, json, re, subprocess, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, root, suffix, host, invoke, copy_compiler

# Decoded Windows frame. Two saved GPRs, 72 allocated bytes, two saved XMMs.
unwind_info = bytes.fromhex('01120700 12780300 0c680200 0682 0260 0170 0000')
start_code = bytes.fromhex('57 56 4883ec48 f30f7f742420 f30f7f7c2430')
end_code = bytes.fromhex('f30f6f7c2430 f30f6f742420 4883c448 5e 5f c3')


# Exercise all four Windows vector argument positions and unsigned words.
additional = """@machine_contract {target:x86_64 max_bytes:8}
fn diff32(a:u32,b:u32)->u32 {kernel u32 {return sub_sat(a,b);}}
@machine_contract {target:x86_64 max_bytes:8}
fn twice16(a:[i64;8])->[i64;8] {asm u16x8 {paddw xmm0,xmm0; ret;}}
@machine_contract {target:x86_64 max_bytes:8}
fn delta16(a:[i64;8],b:[i64;8])->[i64;8] {asm u16x8 {psubusw xmm0,xmm1; ret;}}
@machine_contract {target:x86_64 max_bytes:32}
fn group16(a:[i64;8],b:[i64;8],c:[i64;8],d:[i64;8])->[i64;8] {
    asm u16x8 {psubusw xmm0,xmm1; paddw xmm0,xmm2; psubusw xmm0,xmm3; ret;}
}
"""


def validate_coff(raw, report, header, reference=None):
    def read(fmt, at):
        return unpack_from('<'+fmt, raw, at)

    assert report['objectBytes'] == len(raw)
    assert (report['format'], report['abi'], report['scope']) == ('COFF', 'ms-x64', 'verified-leaf')
    exports = report['exports']
    count = len(exports)
    machine, n, stamp, sym, number, aux, flags = read('HHIIIHH', 0)
    assert (machine, n, stamp, number, aux, flags) == (0x8664, 3, 0, count+2, 0, 0)
    sections = [read('8sIIIIIIHHI', 20+40*i) for i in range(n)]
    code, unwind, table = sections
    assert code[:5] == (b'.text\0\0\0', 0, 0, unwind[4]-144, 144)
    assert code[5:] == (0, 0, 0, 0, 0x60500020)
    assert unwind == (b'.xdata\0\0', 0, 0, 20, table[4]-20, 0, 0, 0, 0, 0x40300040)
    assert raw[unwind[4]:table[4]] == unwind_info
    reloc = table[4]+12*count
    overflow = count*3 >= 65535
    assert table == (b'.pdata\0\0', 0, 0, 12*count, table[4], reloc, 0, min(65535, count*3),
                     0, 0x40300040 | (overflow << 24))
    if overflow:
        assert read('IIH', reloc) == (count*3+1, 0, 0)
        reloc += 10
    assert reloc+30*count == sym
    for i in range(3*count):
        assert read('IIH', reloc+i*10) == (i*4, int(i%3 == 2), 3)
    for i, section in enumerate((code, unwind)):
        assert read('8sIHHBB', sym+18*i) == (section[0], 0, i+1, 0, 3, 0)
    names = sym+18*number
    assert names+read('I', names)[0] == len(raw)
    assert 'sysv_abi' not in header and 'GYEOL_SYSV' not in header
    if reference:
        assert len(reference['exports']) == count
    cursor, previous = names+4, code[4]
    end = exports[-1]['offset']+exports[-1]['proof']['bytes']
    entries = []
    # Validate both declaration paths against the same object. The
    # Windows inline function must reference the checked name directly.
    assert not re.search(r'(?m)^\s*#\s*(?:define|undef)\b', header)
    signatures = re.findall(r'(?m)^(\w+) (\w+)\(([^)]*)\) __asm__\("(\w+)"\);$', header)
    declarations = re.findall(r'(?m)^(\w+) (gyeol_v1_\w+)\(([^)]*)\);$', header)
    wrappers = {key: (ty, args, body) for ty, key, args, body in re.findall(
        r'(?ms)^static inline (\w+) (\w+)\(([^)]*)\) \{\n(.*?)^}$', header)}
    assert len(signatures) == len(declarations) == count
    for i, f in enumerate(exports):
        name, offset, section, ty, storage, extra = read('8sIHHBB', sym+18*(i+2))
        assert (section, ty, storage, extra) == (1, 32, 2, 0)
        result, source, args, link = signatures[i]
        assert source == f['symbol']
        assert link == f['linkSymbol'] and link.startswith('gyeol_v1_w') and link.endswith('_'+source)
        assert declarations[i] == (result, link, args)
        assert source in wrappers and wrappers[source][:2] == (result, args)
        body = wrappers[source][2]
        actuals = ','.join('gyeol_a'+str(j) for j in range(len(args.split(','))))
        assert body.endswith(f'  return {link}({actuals});\n')
        if f['inputRanges']:
            assert f'if (!gyeol_valid_{source}({actuals}))' in body
            assert '__fastfail(5)' in body and '__builtin_trap()' in body
            assert wrappers['gyeol_checked_'+source] == (result, args, f'  return {source}({actuals});\n')
        key = link.encode('ascii')
        assert unpack_from('<II', name) == (0, cursor-names)
        assert raw[cursor:cursor+len(key)+1] == key+b'\0'
        cursor += len(key)+1
        leaf = bytes.fromhex(f['hex'])
        base, start = f['offset'], f['entryOffset']
        assert 0 <= base-previous < 16 and base < start and base%16 == 0
        assert raw[previous:base] == b'\x90'*(base-previous)
        assert len(leaf) == f['proof']['bytes'] and raw[base:base+len(leaf)] == leaf
        previous = base+len(leaf)
        assert previous <= exports[0]['entryOffset']
        assert start == offset+code[4] and start%16 == 0
        assert 0 <= start-end < 16 and raw[end:start] == b'\x90'*(start-end)
        end = start+f['adapterBytes']
        assert read('III', table[4]+12*i) == (offset, end-code[4], 0)
        adapter = raw[start:end]
        types = [arg.split()[0] for arg in args.split(',')]
        assert 1 <= len(types) <= (6 if set(types) == {'int64_t'} else 4)
        assert set(types) <= {'int64_t','uint32_t','uint8_t','size_t','__m128i'}
        loads = ('f30f6f01', 'f30f6f0a', 'f3410f6f10', 'f3410f6f19')
        moves = ('4889cf', '4889d6', '4c89c2', '4c89c9',
                 '4c8b842480000000', '4c8b8c2488000000')
        setup = ''.join((loads if ty == '__m128i' else moves)[j] for j,ty in enumerate(types))
        prefix = start_code+bytes.fromhex(setup)+b'\xe8'
        assert adapter.startswith(prefix) and adapter[len(prefix)+4:] == end_code
        call_end = start+len(prefix)+4
        assert call_end+read('i', call_end-4)[0] == base
        if reference:
            expected = reference['exports'][i]
            fields = {k:v for k,v in f.items() if k not in ('entryOffset','adapterBytes','offset')}
            fields['linkSymbol'] = link.replace('gyeol_v1_w','gyeol_v1_s',1)
            assert dict(fields, offset=expected['offset']) == expected
        entries.append((adapter, leaf))
    assert cursor == len(raw) and 0 <= unwind[4]-end < 4
    assert raw[end:unwind[4]] == bytes(unwind[4]-end)
    return entries


def validate_pe(file, entries):
    """Follow the actual exception table and each direct call after linking."""
    data = file.read_bytes()
    pe, = unpack_from('<I', data, 60)
    assert data[pe:pe+6] == b'PE\0\0d\x86'
    n, = unpack_from('<H', data, pe+6)
    opt, = unpack_from('<H', data, pe+20)
    header = pe+24
    assert unpack_from('<H', data, header) == (523,)
    rva, size = unpack_from('<II', data, header+112+3*8)
    assert size and size%12 == 0
    sections = [unpack_from('<8sIIIIIIHHI',data,header+opt+40*i) for i in range(n)]

    def region(addr, count, execute=False):
        for sec in sections:
            index = addr-sec[2]
            if 0 <= index and index+count <= sec[3]:
                if execute:
                    assert sec[-1] & 0xa0000000 == 0x20000000
                return data[sec[4]+index:sec[4]+index+count]
        raise AssertionError((file, addr, count))

    pdata = region(rva, size)
    pending = Counter(entries)
    sizes = {len(adapter) for adapter, _ in entries}
    by_adapter = {}
    for adapter, leaf in entries:
        by_adapter.setdefault(adapter, set()).add(leaf)
    for i in range(0, size, 12):
        start, end, info = unpack_from('<III', pdata, i)
        if end-start not in sizes:
            continue
        code = region(start, end-start, True)
        if code not in by_adapter:
            continue
        assert region(info, 20) == unwind_info
        pc = end-len(end_code)
        addr = pc+unpack_from('<i', code, len(code)-len(end_code)-4)[0]
        for body in by_adapter[code]:
            if pending[code,body] and region(addr, len(body), True) == body:
                pending[code,body] -= 1
                break
    assert not +pending, (file, sum(pending.values()))
    return len(entries)


def windows_artifacts(compiler, source, directory, reference):
    directory.mkdir(exist_ok=True)
    label = source.stem
    paths = [directory/(label+ext) for ext in ('.obj', '.h', '.json')]
    for verb, output in zip(('object', 'header', 'proof'), paths):
        invoke([compiler,'dev',verb,source,'-o',output,'--target','windows-x64'],directory,timeout=300)
    obj, header, report = paths
    entries = validate_coff(obj.read_bytes(), json.loads(report.read_bytes()),
                            header.read_text('ascii'), reference)
    return obj, entries


def regression(work):
    passed = 0
    paths = {}
    source = work/'sample.gy'
    scalar = (root/'examples/affine.gy').read_text('ascii').split('fn main')[0]
    register = (root/'examples/premul.gy').read_text('ascii').split('fn main')[0]
    buf = (root/'examples/pcm_double.gy').read_text('ascii').split('fn main')[0]
    word = ('@machine_contract {target:x86_64 max_bytes:8}\n'
            'fn NAME(x:u32,y:u32)->u32 {kernel u32 {return sub_sat(x,y);}}\n')
    many = ''.join(word.replace('NAME',k) for k in ['a','abcdefgh','abcdefghi']+
                   ['long_name_'+str(i) for i in range(75)])
    original = scalar+register+buf+additional+many
    source.write_bytes(original.encode())
    for target in ['linux-x64','windows-x64']:
        invoke([cc,'dev','check','--export',source,'--json','--target',target],work)
        passed += 1
    # No target inference from host, extension, or unsupported targets.
    invalid = work/'invalid.obj'
    for target, code in [('bare-x64','S362'),('unknown','S500')]:
        commands = [['check','--export',source,'--json']]+[
            [verb,source,'-o',invalid] for verb in ('object','header','proof')]
        for args in commands:
            failure = invoke([cc,'dev',*args,'--target',target],work,1)
            assert json.loads(failure.stdout)['code'] == code and not invalid.exists()
            passed += 1
    for verb in ['proof','object','header']:
        base = work/(verb+'-default.obj')
        elf = work/(verb+'-elf')
        invoke([cc,'dev',verb,source,'-o',base],work)
        invoke([cc,'dev',verb,source,'-o',elf,'--target','linux-x64'],work)
        assert base.read_bytes() == elf.read_bytes()
        paths[verb] = base
        passed += 1
    expected = json.loads(paths['proof'].read_bytes())
    obj, entries = windows_artifacts(cc,source,work/'coff',expected)
    data = obj.read_bytes()
    report = json.loads(obj.with_suffix('.json').read_bytes())
    header = obj.with_suffix('.h').read_text('ascii')
    passed += len(entries)
    first = report['exports'][0]
    u, = unpack_from('<I',data,80)
    table, = unpack_from('<I',data,120)
    reloc, = unpack_from('<I',data,124)
    symbols, = unpack_from('<I',data,8)
    for i in (0,56,80,136,first['offset'],first['offset']+first['proof']['bytes'],
              first['entryOffset']+10,first['entryOffset']+first['adapterBytes'],
              u+4,table+4,reloc+8,symbols+36,len(data)-2):
        corrupt = bytearray(data)
        corrupt[i] ^= 1
        try:
            validate_coff(corrupt,report,header,expected)
        except AssertionError:
            passed += 1
        else:
            raise AssertionError(('undetected COFF mutation',i))
    for verb in ('object','proof','header'):
        invoke([cc,'dev',verb,source,'-o',obj,'--target','windows-x64'],work,1)
        assert obj.read_bytes() == data
        passed += 1

    # Each runtime function needs three relocations. Check the first
    # extended count as well as the last ordinary one and the next count.
    for count in (21844,21845,21846):
        src = work/('many'+str(count)+'.gy')
        src.write_bytes(''.join(word.replace('NAME', 'x'+str(i)) for i in range(count)).encode())
        dest = src.with_suffix('.obj')
        invoke([cc,'dev','object',src,'-o',dest,'--target','windows-x64'],work,timeout=180)
        raw = dest.read_bytes()
        reloc, = unpack_from('<I',raw,124)
        stored, _, flags = unpack_from('<HHI',raw,132)
        symbol_table, symbols = unpack_from('<II',raw,8)
        extended = count*3 >= 65535
        assert symbols == count+2 and stored == min(65535,count*3)
        assert bool(flags & 0x01000000) == extended
        if extended:
            assert unpack_from('<IIH',raw,reloc) == (3*count+1,0,0)
            reloc += 10
        assert symbol_table == reloc+30*count
        for row in range(3*count):
            assert unpack_from('<IIH',raw,reloc+row*10) == (4*row,int(row%3==2),3)
        passed += 1

    # Damage the finished bytes after serialization. Check the compiler's
    # own failure paths with no evidence supplied by this parser.
    tree = work/'modified'
    tree.mkdir()
    copy_compiler(tree)
    machine = tree/'src/machine.gy'
    s = machine.read_text('ascii')
    point = 'table = coff_layout(n);'
    assert s.count(point) == 1
    faults = ['0','20','56','124','132','section_word(80)+4','section_word(120)+4',
              'section_word(124)+8','table+36','table+44','table+48',
              # ABI, result, first formal, contract, leaf checksum and source name.
              *['get(obj_meta(export_id(0))+OBJ_SYMBOL)+'+str(k) for k in (9,10,11,15,32,49)],
              'coff_entry(export_id(0))+2','coff_entry(export_id(0))+9',
              'coff_entry(export_id(0))+19','coff_entry(export_id(0))+28',
              'coff_entry(export_id(0))+48','code_range(export_id(0)).limit',
              'code_range(export_id(0)).leaf']
    instrument = [point,'let limit:i64 = get(obj_meta(export_id(0))+OBJ_LIMIT);']
    for i, address in enumerate(faults):
        instrument.append('if limit == '+str(i+100)+' { let p:i64 = '+address+
                          '; _ = obj_put(p,section_word(p)^1); }')
    machine.write_bytes(s.replace(point,'\n'.join(instrument)).encode())
    damaged = tree/('readback'+suffix)
    invoke([cc,'rebuild','-o',damaged],tree,timeout=180)
    bad = work/'refuse'
    def reject(text, compiler, code):
        source.write_bytes(text.encode())
        for verb in ('object','proof','header'):
            p = invoke([compiler,'dev',verb,source,'-o',bad,'--target','windows-x64'],work,1)
            assert not bad.exists() and json.loads(p.stdout)['code'] == code, p.stdout
        return json.loads(p.stdout)
    for i in range(len(faults)):
        reject(scalar.replace('max_bytes: 32','max_bytes: '+str(100+i)),
               damaged,'S324' if i == len(faults)-1 else 'S352')
        passed += 3
    error = reject(scalar.replace('product + bias','product - bias'),cc,'S324')
    assert error['contractFailure']['actual'] == -1
    reject(scalar.replace('max_bytes: 32','max_bytes: 10'),cc,'S324')
    return dict(host=host,passed=passed+6,symbols=len(entries),damaged=len(faults),
                objectSHA256=sha256(data).hexdigest())


def write_adapter_addresses(proof):
    """Look up the physical entry even if &name points to a local C function."""
    exports = json.loads(proof.read_bytes())['exports']
    names = [f['linkSymbol'] for f in exports]
    assert len(names) == len(set(names)) and all(re.fullmatch(r'gyeol_v1_w\w+', n) for n in names)
    proof.with_name('probe_entries.inc').write_bytes(
        ''.join(f'    (DWORD64)(uintptr_t)&{n},\n' for n in names).encode('ascii'))


def native_caller(work, zig):
    """Link on the host with a separate toolchain. No object rewriting."""
    assert sys.platform == 'win32', 'the native caller requires Windows x64'
    src = work/'probe.gy'
    src.write_bytes(b'\n'.join((root/'examples'/(name+'.gy')).read_bytes().split(b'fn main(')[0]
                               for name in ('affine','premul','pcm_double'))+b'\n'+additional.encode())
    obj, entries = windows_artifacts(cc,src,work,None)
    write_adapter_addresses(obj.with_suffix('.json'))
    caller = root/'tests/check_coff.c'
    records = {}
    for language in ('c','c++'):
        exe = work/('check-'+language+'.exe')
        unit = exe.with_suffix('.obj')
        if zig:
            compile_args = [zig.resolve(),'cc','-x',language,'-O2','-I.','-c',caller,'-o',unit]
            link_args = [zig.resolve(),'cc',unit,obj,'-o',exe]
        else:
            flags = ['/TC','/std:c11'] if language=='c' else ['/TP','/std:c++17']
            compile_args = ['cl.exe','/nologo','/O2','/I.',*flags,'/c',caller,'/Fo'+str(unit)]
            link_args = ['cl.exe','/nologo',unit,obj,'/Fe'+str(exe),'/link','/INCREMENTAL:NO']
        # MSVC sends diagnostics to stdout. Keep the test report on its
        # own stream and identify the exact stage that failed.
        for command in (compile_args,link_args):
            subprocess.run(command,cwd=work,check=True,timeout=300,stdout=sys.stderr)
        assert validate_pe(exe,entries) == len(entries)
        records[language] = json.loads(invoke([exe],work).stdout)
        assert records[language] == dict(unwound=len(entries),positions=6,functionPointers=len(entries),
                                         vectorComparisons=8192,scalar=41,u32=True,pcm=True)
    return dict(callers=records,objectSHA256=sha256(obj.read_bytes()).hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument('--msvc',action='store_true',help='run the native Windows check from an x64 developer shell')
    choice.add_argument('--zig',type=Path,help='run the Windows check with a local Zig C driver')
    args = parser.parse_args()
    with TemporaryDirectory(dir=root/'build',prefix='coff-') as tmp:
        report = native_caller(Path(tmp),args.zig) if args.msvc or args.zig else regression(Path(tmp))
        print(json.dumps(report))
