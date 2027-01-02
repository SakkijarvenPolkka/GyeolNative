"""Check dynamic imports against the declarations, then run native programs."""
from hashlib import sha256
from pathlib import Path
from struct import unpack_from
from tempfile import TemporaryDirectory
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, root, host, invoke, dev_command
from runtime_deps import imports

checks = serial = runs = 0
images = {}


def check(ok, detail):
    global checks
    assert ok, detail
    checks += 1


def elf(raw, expected):
    def read(fmt, off):
        return unpack_from('<'+fmt, raw, off)

    assert raw[:7] == b'\x7fELF\x02\x01\x01'
    offset, = read('Q', 32)
    size, n = read('HH', 54)
    assert size == 56
    ph = [read('II6Q', offset+i*size) for i in range(n)]
    assert [h[0] for h in ph] == [6, 3, 1, 1, 1, 1, 2, 0x6474e551]
    assert ph[0][2] == offset and ph[0][5] == size*n
    assert all(h[1] & 3 != 3 for h in ph)
    assert raw[ph[1][2]:ph[1][2]+ph[1][5]] == b'/lib64/ld-linux-x86-64.so.2\0'
    loads = ph[2:6]
    assert [h[1] for h in loads] == [4, 5, 6, 4]
    assert all(a[3]+a[6] <= b[3] for a,b in zip(loads,loads[1:]))

    def file_at(addr):
        hits = [h[2]+addr-h[3] for h in loads if h[3] <= addr < h[3]+h[5]]
        assert len(hits) == 1 and 0 <= hits[0] < len(raw)
        return hits[0]

    dyn = ph[6]
    assert file_at(dyn[3]) == dyn[2] and dyn[1] == 4
    items = [read('2Q', p) for p in range(dyn[2], dyn[2]+dyn[5], 16)]
    assert items[-1] == (0,0) and all(tag for tag,_ in items[:-1])
    table = dict(items)
    assert table[9] == table[11] == 24
    strings = file_at(table[5])
    names = raw[strings:strings+table[10]]

    def name(pos):
        return names[pos:names.index(b'\0', pos)].decode('ascii')

    assert [name(v) for k,v in items if k == 1] == [lib for lib,_ in expected]
    symbols = [s for _,group in expected for s in group]
    assert table[8] == 24*len(symbols)
    assert read('2I', file_at(table[4]))[1] == 1+len(symbols)
    assert not any(raw[file_at(table[6]):file_at(table[6])+24])
    slots = set()
    for i,s in enumerate(symbols):
        target, info, addend = read('3Q', file_at(table[7])+24*i)
        assert info == ((i+1)<<32)|6 and not addend
        assert target % 8 == 0 and loads[2][3] <= target <= loads[2][3]+loads[2][6]-8
        assert target not in slots
        slots.add(target)
        sym = read('IBBHQQ', file_at(table[6])+24*(i+1))
        assert sym[1:] == (18,0,0,0,0) and name(sym[0]) == s


def audit(raw, target, expected):
    if target == 'linux-x64':
        elf(raw, expected)
    else:
        base = imports(raw, [(lib.lower(),group) for lib,group in expected])
        assert set(base) == {'kernel32.dll','shell32.dll','ntdll.dll'}


def image(target, source, label, repeat=1, expected=42):
    global serial, runs
    serial += 1
    if isinstance(source,str):
        paths = [work/f't{serial}.gy']
        paths[0].write_bytes(source.encode())
    else:
        paths = source
        source = '\n'.join(p.read_text('utf8') for p in paths)
    exe = work/(str(serial)+('.exe' if target == 'windows-x64' else '.elf'))
    for cmd in (['check-many', *paths, '--json'], ['build-many', '-o', exe, *paths]):
        response = invoke(dev_command(cc, *cmd, '--target', target), work)
        check(json.loads(response.stdout)['ok'], response.stdout)
    libs = {}
    for lib,sym in re.findall(r'@extern\("([^"]+)","([^"]+)"\)', source):
        libs.setdefault(lib, []).append(sym)
    raw = exe.read_bytes()
    groups = list(libs.items())
    audit(raw, target, groups)
    images[target+'/'+label] = sha256(raw).hexdigest()
    if label == 'thread':
        altered = bytearray(raw)
        name = groups[-1][1][-1].encode()+b'\0'
        altered[altered.rindex(name)] ^= 1
        try:
            audit(altered, target, groups)
        except AssertionError:
            check(True, 'import mutation')
        else:
            raise AssertionError('accepted a different symbol')
    if target == host:
        for _ in range(repeat):
            result = invoke([exe], work, timeout=12)
            check(int(result.stdout) == expected, (target,label,result.stdout))
            runs += 1
        info = json.loads(invoke([cc, 'inspect', *paths, '--json'], work).stdout)
        forms = {f['form'] for f in info['functions']}
        check({'block', 'extern'} <= forms, forms)
        check(('callback' in forms) == ('@callback' in source), forms)
        for f in info['functions']:
            if f['form'] != 'block':
                check(f['unsafe'] and f['machine']['proof'] is None, f)


def reject(s, code='S363', *, target=host, timed=False, token=None):
    global serial
    serial += 1
    path = work/f'bad{serial}.gy'
    path.write_bytes(('// 오류\n'+s).encode())
    out = work/f'bad{serial}.exe'
    for cmd in ([['build',path,'-o',out,'--timed']] if timed else
                [['check',path,'--json'],['build',path,'-o',out]]):
        p = invoke(dev_command(cc,*cmd,'--target',target), work, 1)
        err = json.loads(p.stdout)
        check(err['code'] == code and not out.exists(), (s,err))
        if token:
            span = err['span']
            check(path.read_bytes()[span['start']:span['end']] == token.encode(), (err,s))


def negatives():
    decl = '@extern("libsample.so","inc") fn inc(x:i64)->i64;'
    cb = '@callback fn cb(x:i64)->i64{return x;}'
    main = '@unsafe fn main()->i64{return 0;}'
    reject(decl+'fn main()->i64{return inc(1);}', 'S360', token='inc')
    reject(cb+'fn main()->i64{return addr(cb);}', 'S360', token='addr')
    reject(cb+'@unsafe fn main()->i64{return cb(1);}', token='cb')
    reject(decl+'@unsafe fn main()->i64{return addr(inc);}', token='inc')
    reject(decl+decl.replace('fn inc','fn other')+main, token='"inc"')
    reject(decl.replace('inc(x:i64)','main(x:i64)'))
    reject(decl.replace('x:i64','x:i64,x:i64')+main, 'S302')
    reject(decl.replace('x:i64','x:str')+main, token='str')
    reject(decl.replace('x:i64','x:bool')+main)
    reject(decl.replace('->i64','->str')+main)
    reject(decl.replace(';','{return x;}')+main)
    reject(decl+main, timed=True)
    reject('@callback fn f(n:f64)->i64{return 0;}'+main)
    reject('@callback fn f(n:i64)->f64{return 3.0;}'+main)
    reject('@callback fn f()->unit{print(1);}'+main, 'S362', token='print')
    reject('@callback fn f()->i64{return g();}fn g()->i64{return 1;}'+main, token='g')
    for arch in ('bare-x64','bare-rv64','bare-arm64','uefi-x64'):
        reject(decl+main, target=arch)
        reject(cb+main, target=arch)
    for lib in ('','../a.so','dir/a.so','dir\\\\a.dll','a:b','a b','a\\nb','..','.','a.'):
        reject(decl.replace('libsample.so',lib)+main)
    reject(decl.replace('libsample.so','a\\x00b')+main,'S107')
    for sym in ('','bad/name','one#two','a b'):
        reject(decl.replace('"inc"', '"'+sym+'"')+main)
    wide = ','.join(f'x{i}:i64' for i in range(150))
    reject(decl.replace('x:i64',wide)+main)
    reject('@callback fn f('+wide+')->unit{}'+main,'S362')
    reject(decl+decl.replace('libsample','other').replace('fn inc','fn second')+main,
           target='linux-x64')
    reject(decl+decl.replace('libsample.so','LIBSAMPLE.SO').replace('fn inc','fn second')+main,
           target='windows-x64', token='"inc"')


# Resolve interleaved groups from two real libraries. These calls return
# stable values even inside an isolated PID namespace.
mixed = {
    'linux-x64': '''@extern("libc.so.6","getpid") fn process()->i32;
@extern("libm.so.6","sqrt") fn root(x:f64)->f64;
@extern("libc.so.6","getppid") fn parent()->i32;
@extern("libm.so.6","cos") fn cosine(x:f64)->f64;
@unsafe fn main()->i64 {
    assert(process()>0 && parent()>=0);
    assert(root(1764.0)==42.0 && cosine(0.0)==1.0);
    return 42;
}
''',
    'windows-x64': '''@extern("KERNEL32.dll","GetCurrentProcessId") fn process()->u32;
@extern("WS2_32.dll","htonl") fn network(x:u32)->u32;
@extern("KERNEL32.dll","GetCurrentThreadId") fn worker()->u32;
@extern("WS2_32.dll","ntohl") fn local(x:u32)->u32;
@unsafe fn main()->i64 {
    assert(process()>0 && worker()>0);
    assert(network(1)==16777216);
    return local(network(42));
}
''',
}


def integer_capacity(target):
    # The published 1,008-byte outgoing area includes four Windows
    # home slots. SysV passes its first six words outside the area.
    return 1008//8 + (6 if target == 'linux-x64' else 0)


def wide_declaration(n, library):
    args = ','.join(f'x{i}:i64' for i in range(n))
    return f'@extern("{library}","wide") fn wide({args})->i64;\n'


def stack_limit(target):
    limit = integer_capacity(target)

    def program(n):
        values = ','.join(map(str, range(n)))
        return (wide_declaration(n, 'demo.dll') +
                f'@unsafe fn main()->i64 {{return wide({values});}}')

    image(target, program(limit), 'stack-limit', repeat=0)
    reject(program(limit+1), target=target, token=f'x{limit}')


def export_abi():
    # Imports are private but the entire module is still type and ABI checked.
    kernel = '''@spec {range0:0 7 result:add(x0,2)}
@machine_contract {target:x86_64 max_bytes:32}
fn addtwo(x:i64)->i64 {return x+2;}
'''
    collision = ('// 결\n@extern("libA.so","foo") fn a(x:i64)->i64;\n'
                 '@extern("libB.so","foo") fn b(x:i64)->i64;\n')
    module, main = work/'foreign-export.gy', work/'foreign-entry.gy'
    main.write_bytes(b'@unsafe fn main()->i64{return a(1)+b(2);}\n')

    def probe(args, token, output=None):
        p = invoke(dev_command(cc, *args, *flags), work, int(token is not None))
        data = json.loads(p.stdout)
        if token is None:
            check(data['ok'] and (output is None or output.stat().st_size > 0), (args, flags, data))
        else:
            start = module.read_bytes().rindex(token)
            check(not data['ok'] and data['code'] == 'S363' and data.get('fileIndex', 1) == 1
                  and data['offset'] == start and data['span'] == dict(start=start, end=start+len(token))
                  and (output is None or not output.exists()), (args, flags, data))
        return data

    for target in [None, 'linux-x64', 'windows-x64']:
        flags = ['--target', target] if target else []
        abi = target or 'linux-x64'
        module.write_bytes((collision+kernel).encode())
        # A main in a later input selects an application with a host default.
        for files, selected in [([module], abi), ([module, main], target or host)]:
            token = b'"foo"' if selected == 'linux-x64' else None
            probe(['check' if len(files) == 1 else 'check-many', *files, '--json'], token)
            desc = probe(['inspect', *files, '--json'], token)
            if token is None:
                check(desc['target'] == selected, desc)

        limit = integer_capacity(abi)
        for label, decls, token in [
            ('scope', collision, b'"foo"' if abi == 'linux-x64' else None),
            ('limit', wide_declaration(limit, 'wide.so'), None),
            ('excess', wide_declaration(limit+1, 'wide.so'), f'x{limit}'.encode()),
        ]:
            module.write_bytes((decls+kernel).encode())
            probe(['check', '--export', module, '--json'], token)
            for verb in ('object', 'header', 'proof'):
                output = work/f'foreign-{target}-{label}.{verb}'
                probe([verb, module, '-o', output], token, output)


def run():
    for target in ['linux-x64','windows-x64']:
        osname = target.split('-')[0]
        for name in ['thread','udp']:
            path = root/'examples/ffi'/f'{name}-{osname}.gy'
            image(target,[root/'examples/ffi'/f'{name}.gy',path],name,3)
        image(target,mixed[target],'interleaved')
        stack_limit(target)
        # Many entries force table and slot arrays to cross page boundaries.
        # No nonexistent library is loaded while compiling or inspecting.
        declarations = ''.join(f'@extern("demo{i%4}.dll","entry_{i}") fn f{i}()->i64;\n'
                               for i in range(600))
        image(target,declarations+'@unsafe fn main()->i64{return f510();}','pages',0)
    negatives()
    export_abi()


if __name__ == '__main__':
    with TemporaryDirectory(prefix='foreign-',dir=root/'build') as d:
        work = Path(d)
        run()
    print(json.dumps(dict(host=host, passed=checks, images=images, executions=runs)))
