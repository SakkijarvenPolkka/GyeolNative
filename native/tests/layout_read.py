"""Hosted, read-only layout projections through the public Gyeol CLI."""
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import ctypes
import json
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coff import validate_coff
from exports import validate_elf
from variants import ModuleBuilder, cc, host, invoke, root, suffix

checks = 0
header = 'struct Header @layout(16,8){tag:u8,flags:u16,length:u32,delta:i64}\n'
packet = struct.pack('<BxHIq', 255, 65534, 0xf123002a, -(1 << 63))
reader = """fn read(d:[]u8)->unit {
    print(layout(Header,d).tag);
    print(layout(Header,d).flags);
    print(layout(Header,d).length);
    print(layout(Header,d).delta);
}
fn main()->unit {read(stdin_bytes());}
"""


def check(ok, details):
    global checks
    if not ok:
        raise AssertionError(details)
    checks += 1


def values(app, data=b'', *args):
    return list(map(int, invoke([app, *map(str, args)], work, raw=data).stdout.splitlines()))


def trap(app, data=b'', *args):
    result = invoke([app, *map(str, args)], work, 2, raw=data)
    check(not result.stdout and result.stderr.startswith(b'R007 '), result)
    return result.stderr


def machine(target, name):
    report = json.loads(invoke([cc, 'inspect', work/'unit.gy', '--json', '--target', target], work).stdout)
    fn, = [item for item in report['functions'] if item['name'] == name]
    return fn['machine']


def natural():
    # ctypes calculates padding and decodes little-endian storage independently.
    kinds = dict(u8=ctypes.c_uint8, u16=ctypes.c_uint16, u32=ctypes.c_uint32, i64=ctypes.c_int64)
    data = bytes(range(255, 231, -1))
    declarations, reads, expected = [], [], []
    for n, types in enumerate(product(kinds, repeat=3)):
        fields = [(f'f{i}', kinds[t]) for i, t in enumerate(types)]
        model = type(f'T{n}', (ctypes.LittleEndianStructure,), {'_fields_': fields})
        record = model.from_buffer_copy(data)
        spec = ','.join(f'f{i}:{t}' for i, t in enumerate(types))
        declarations.append(f'struct T{n} @layout {{{spec}}}')
        for field, _ in fields:
            reads.append(f'print(layout(T{n},b).{field});')
            expected.append(getattr(record, field))
    src = '\n'.join([*declarations, 'fn main()->unit {let b=stdin_bytes();', *reads, '}'])
    build(src, 'check')
    actual = values(build(src), data)
    check(actual == expected, (actual, expected))


def instructions():
    # Only inspect the final reader body in the target image. These are the
    # indexed, zero-extending 8/16/32-bit loads and the full-width 64-bit load.
    patterns = ('42 0f b6 04 10', '42 0f b7 04 50', '42 8b 04 90', '4a 8b 04 d0')
    for target in ('linux-x64', 'windows-x64'):
        src = header+reader
        build(src, 'check', target=target)
        app = build(src, target=target)
        body = machine(target, 'read')['body']
        code = app.read_bytes()[body['start']:body['end']]
        for pattern in patterns:
            check(code.count(bytes.fromhex(pattern)) == 1, (target, pattern, code.hex()))
        if target == host:
            check(values(app, packet) == [255, 65534, 0xf123002a, -(1 << 63)], target)
            for size in range(16):
                check(trap(app, packet[:size]).split()[1] == b'3:11', size)


def views():
    # Aligned/unaligned starts and truncated children of a sufficiently
    # large parent. Even reading just the first byte requires the full layout.
    src = header+"""fn main(start:i64,n:i64)->i64 {
    let b=bytes(32);
    b[8]=42;
    return layout(Header,byte_slice(b,start,start+n)).tag;
}"""
    app = build(src)
    check(values(app, b'', 8, 16) == [42], 'aligned interior')
    for start in range(1, 8):
        trap(app, b'', start, 16)
    trap(app, b'', 8, 15)
    # A single-byte layout needs no stronger alignment. A skipped operand
    # must never evaluate the invalid read.
    app = build("""struct T @layout {x:u8}
fn start()->i64 {print(7);return 1;}
fn main()->i64 {
    let b=bytes(2);
    b[1]=42;
    if false && layout(T,bytes(0)).x==0 {return 0;}
    return layout(T,byte_slice(b,start(),2)).x;
}""")
    check(values(app) == [7, 42], 'evaluate once')
    app = build(header+"""fn main()->i64 {
    let b=bytes(16);
    var sum=0;
    for i in 0..10 {
        b[4]=i;
        sum=sum+layout(Header,byte_slice(b,0,16)).length;
    }
    return sum+layout(Header,bytes(16)).length;
}""")
    check(values(app) == [45], 'read after write')
    # Check a hole and tail padding, including a size above 32-bit immediates.
    sparse = 'struct T @layout {a:i64,x:u8 @offset(129)}fn main()->i64{return layout(T,stdin_bytes()).x;}'
    app = build(sparse)
    check(values(app, bytes(129)+b'*'+bytes(6)) == [42], 'sparse')
    trap(app, bytes(130))
    wide = 'struct T @layout {tag:u8,x:u8 @offset(0x100000000)}fn main()->i64{return layout(T,bytes(1)).tag;}'
    trap(build(wide))
    shadow = 'fn layout(x:i64)->i64{return x+1;} fn main()->i64{return layout(41);}'
    check(values(build(shadow)) == [42], 'contextual name')


def edits():
    # A wrong width gives a plausible 42 instead of the full unsigned length.
    # Keep the reader unchanged while replacing the declaration in a later unit.
    entry, types = work/'entry.gy', work/'types.gy'
    entry.write_text(reader, encoding='utf8')
    for i, (decl, expected) in enumerate(((header, 0xf123002a),
                                         (header.replace('length:u32', 'length:u16'), 42),
                                         (header, 0xf123002a))):
        types.write_text(decl, encoding='utf8')
        invoke([cc, 'dev', 'check-many', entry, types, '--json'], work)
        clean, cached = [work/(f'{key}{i}'+suffix) for key in ('serial', 'cached')]
        invoke([cc, 'dev', 'build-many', '-o', clean, entry, types], work)
        for jobs, state in (('2', 'written'), ('1', 'hit')):
            out = cached if jobs == '2' else work/(f'hit{i}'+suffix)
            report = invoke([cc, 'dev', 'build-many', '--jobs', jobs, '-o', out, entry, types,
                             '--incremental', work/'edit.gic'], work)
            check(json.loads(report.stdout)['incremental']['cache'] == state, report.stdout)
            check(out.read_bytes() == clean.read_bytes(), (decl, i, jobs))
        check(values(cached, packet)[2] == expected, (decl, expected))


def mixed():
    src = header+"""@spec {range0:0 63 result:add(x0,4)}
fn payload(x:i64)->i64 {return x+offsetof(Header,length);}
fn main()->i64 {let d=bytes(16);d[4]=38;return payload(layout(Header,d).length);}
"""
    for target in ('linux-x64', 'windows-x64'):
        build(src, 'check', target=target)
        invoke([cc, 'dev', 'check', '--export', work/'unit.gy', '--json', '--target', target], work)
        app = build(src, target=target)
        obj = build(src, 'object', target=target)
        declarations = build(src, 'header', target=target)
        report = build(src, 'proof', target=target)
        if target == 'linux-x64':
            validate_elf(obj, report, results={'payload': 64})
            reference = report
        else:
            validate_coff(obj, report, declarations.decode('ascii'), reference)
        export, = report['exports']
        leaf = machine(target, 'payload')['leaf']
        body, start = bytes.fromhex(export['hex']), export['offset']
        check(export['spec']['cases'] == 64 and export['linkSymbol'].encode() in declarations, export)
        check(body and obj[start:start+len(body)] == body == app.read_bytes()[leaf['start']:leaf['end']], target)
        if target == host:
            check(values(app) == [42], target)
    for verb in ('check', 'build', 'object', 'header', 'proof'):
        bad = src.replace('offsetof(Header,length)', 'offsetof(Header,delta)')
        failure = build(bad, verb, 'S324')['contractFailure']
        check((failure['inputs'], failure['expected'], failure['actual']) == ([0], 4, 8), failure)
        build(src.replace('x+offsetof(Header,length)', 'layout(Header,x).tag'), verb, 'S350')
        build(src.replace('.length', '.lenght'), verb, 'S329')


def reject():
    def error(body, code, token):
        src = '// 결 🌱\n'+header+'struct V{x:i64}\nfn main()->unit {let b=bytes(16);'+body+'}'
        for verb in ('check', 'build'):
            failure = build(src, verb, code)
            span = failure['span']
            check(src.encode()[span['start']:span['end']].decode() == token, failure)
        return failure

    typo = error('print(layout(Header,b).lenght);', 'S329', 'lenght')
    check(typo['suggestions'][0]['name'] == 'length', typo)
    error('print(layout(V,b).x);', 'S370', 'V')
    error('print(layout(Missing,b).x);', 'S370', 'Missing')
    mismatch = error('print(layout(Header,123).tag);', 'S305', '123')
    check((mismatch['argIndex'], mismatch['expected']) == (2, '[]u8'), mismatch)
    error('print(layout(Header,b,4).tag);', 'S307', '4')
    error('layout(Header,b).tag=1;', 'S304', 'tag')
    error('let v=layout(Header,b);', 'S201', ';')
    error('let v:bool=layout(Header,b).tag;', 'S305', 'layout(Header,b).tag')
    ptr = header+'@unsafe fn main()->i64 {let b=bytes(16);return layout(Header,ptr(*u8,addr(b))).tag;}'
    for verb in ('check', 'build'):
        build(ptr, verb, 'S305')


if __name__ == '__main__':
    with TemporaryDirectory(prefix='layout-read-', dir=root/'build') as tmp:
        work = Path(tmp)
        build = ModuleBuilder(work, check)
        check(values(build((root/'examples/layout_read.gy').read_text('utf8'))) == [42], 'sample')
        natural()
        instructions()
        views()
        edits()
        mixed()
        reject()
    print(json.dumps(dict(passed=checks, host=host, naturalLayouts=64, widthCounterexample=[0xf123002a, 42])))
