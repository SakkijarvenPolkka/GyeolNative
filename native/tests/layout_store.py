"""Check hosted @layout stores against independent little-endian byte images."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root, suffix


decl = """struct Header @layout(32,8) {
    tag:u8, flags:u16, size:u32, next:i64, other:u32 @offset(24), last:u8
}
"""
# Explicit offsets are independent of inspect, offsetof and the encoder.
fields = dict(tag=(0, 'B'), flags=(2, 'H'), size=(4, 'I'), next=(8, 'q'),
              other=(24, 'I'), last=(28, 'B'))
data = bytes(range(128, 176))
checks = 0


def check(ok, details):
    global checks
    if not ok:
        raise AssertionError(details)
    checks += 1


def expected(field, value, raw=data, start=8):
    out = bytearray(raw)
    offset, fmt = fields[field]
    struct.pack_into('<'+fmt, out, start+offset, value)
    return bytes(out)


def stores():
    # A nested slice at +3+5 is aligned even though its parent is not.
    # The observer is read-only. Compare both guards and every gap too.
    body = """
fn edit(dst:[]mut u8,n:i64)->unit { store_field(Header,FIELD,dst,n); }
fn main(n:i64)->unit {
    let b=stdin_bytes();
    let observer:[]u8=b;
    let parent=byte_slice(b,3,48);
    edit(byte_slice(parent,5,37),n);
    write_bytes(observer);
}
"""
    for field, (_, fmt) in fields.items():
        src = decl+body.replace('FIELD', field)
        compile_one(src, 'check')
        app = compile_one(src)
        maximum = 2**(8*struct.calcsize('<'+fmt))-1
        values = [0, 1, maximum//3, maximum] if fmt != 'q' else [-2**63, -42, 0, 2**63-1]
        for value in values:
            out = invoke([app, str(value)], work, raw=data).stdout
            check(out == expected(field, value), (field, value, out))
        if fmt != 'q':
            for value in (-2**63, -1, maximum+1, 2**63-1):
                trap = invoke([app, str(value)], work, 2, raw=data)
                check(trap.stderr.startswith(b'R007 ') and not trap.stdout, (field, value, trap))
    # A legal but wrong destination of the same width changes the wrong bytes.
    bad = compile_one(decl+body.replace('FIELD', 'other'))
    observed = invoke([bad, '42'], work, raw=data).stdout
    check(observed == expected('other', 42) and observed != expected('size', 42), observed)


def guards():
    # Check the complete layout before running the value expression, even
    # for a one-byte field. Only a value error should print the marker.
    src = decl+"""
fn rhs(n:i64)->i64 { print(77); return n; }
fn main(start:i64,end:i64,n:i64)->unit {
    let b=stdin_bytes();
    store_field(Header,tag,byte_slice(b,start,end),rhs(n));
    write_bytes(b);
}
"""
    site = src.encode().index(b'store_field')
    mapped = f'//%gy1 1\n//% {site} {site+11} 9 73 84\n'+src
    app = compile_one(mapped)
    for start, end in [(0, 0), (0, 1), (8, 39), (16, 45), *((i, i+32) for i in range(1, 8))]:
        trap = invoke([app, str(start), str(end), '42'], work, 2, raw=data)
        check(trap.stderr.startswith(b'R007 1009:73:84 ') and not trap.stdout, trap)
    invalid = invoke([app, '0', '32', '256'], work, 2, raw=data)
    check(invalid.stderr.startswith(b'R007 1009:73:84 ') and invalid.stdout.splitlines() == [b'77'], invalid)
    good = invoke([app, '16', '48', '42'], work, raw=data).stdout
    check(good[:-48].splitlines() == [b'77'] and good[-48:] == expected('tag', 42, start=16), good)
    huge = 'struct T @layout {x:u8 @offset(0x7ffffffffffffffe)}'
    app = compile_one(huge+'fn main()->unit{store_field(T,x,bytes(8),1);}')
    check(invoke([app], work, 2).stderr.startswith(b'R007 '), 'wrapped extent')
    alias = decl+"""
fn bump(v:[]mut u8)->i64 { v[1]=v[1]+1; return v[1]; }
fn main()->unit {
    let b=bytes(32);
    for i in 0..42 { store_field(Header,size,byte_slice(b,0,32),bump(b)); }
    write_bytes(b);
}
"""
    out = invoke([compile_one(alias)], work).stdout
    check(out == expected('size', 42, b'\0\x2a'+bytes(30), 0), out)


def reject():
    prefix = '// 결\n'+decl
    main = 'fn main()->unit{let b:[]u8=bytes(32);'
    for view in ('b', 'byte_slice(b,0,32)', 'byte_slice(byte_slice(b,0,32),0,32)', 'lut'):
        src = prefix+'const lut:[]u8=[1,2];'+main+'store_field(Header,tag,'+view+',1);}'
        for verb in ('check', 'build'):
            info = compile_one(src, verb, 'S305')
            check((info['argIndex'], info['expected'], info['actual']) == (3, '[]mut u8', '[]u8'), info)
            span = info['span']
            check(src.encode()[span['start']:span['end']] == view.encode(), info)
    for call, code in [
        ('store_field(Header,flgas,b,1)', 'S329'),
        ('store_field(Value,x,b,1)', 'S370'),
        ('store_field(Header,tag,0,1)', 'S305'),
        ('store_field(Header,tag,b,true)', 'S305'),
        ('store_field()', 'S307'),
        ('store_field(Header)', 'S307'),
        ('store_field(Header,tag)', 'S307'),
        ('store_field(Header,tag,b)', 'S307'),
        ('store_field(Header,tag,b,1,2)', 'S307'),
        ('let x=store_field(Header,tag,b,1)', 'S317'),
    ]:
        src = prefix+'struct Value{x:i64}fn main()->unit{let b=bytes(32);'+call+';}'
        for verb in ('check', 'build'):
            info = compile_one(src, verb, code)
            if code == 'S329':
                check(info['suggestions'][0]['name'] == 'flags', info)
    bare = decl+'fn main()->unit{store_field(Header,tag,0,1);}'
    for verb in ('check', 'build'):
        compile_one(bare, verb, 'S362', 'bare-x64')
    shadow = 'fn store_field(n:i64)->unit{print(n);}fn main()->unit{store_field(42);}'
    check(invoke([compile_one(shadow)], work).stdout.strip() == b'42', 'shadowed intrinsic')


def exports():
    # Only the contracted helper is exported. A faulty helper must still
    # fail proof, and invalid private stores must block every writer.
    src = decl+"""
@spec { range0:0 7 result:add(x0,4) }
fn value(n:i64)->i64 { return n+offsetof(Header,size); }
fn edit(b:[]mut u8)->unit { store_field(Header,size,b,value(3)); }
fn main()->unit { let b=bytes(32); edit(b); write_bytes(b); }
"""
    for target in ('linux-x64', 'windows-x64'):
        compile_one(src, 'check', target=target)
        app = compile_one(src, target=target)
        obj = compile_one(src, 'object', target=target)
        header = compile_one(src, 'header', target=target)
        leaf, = compile_one(src, 'proof', target=target)['exports']
        body = bytes.fromhex(leaf['hex'])
        start = leaf['offset']
        check(b'value' in header and b'edit(' not in header and leaf['spec']['cases'] == 8, leaf)
        check(body and obj[start:start+len(body)] == body and body in app.read_bytes(), leaf)
        if target == host:
            check(invoke([app], work).stdout == expected('size', 7, bytes(32), 0), target)
        for verb in ('check', 'build', 'object', 'header', 'proof'):
            compile_one(src.replace('b:[]mut u8', 'b:[]u8'), verb, 'S305', target)
            bad = src.replace('offsetof(Header,size)', 'offsetof(Header,other)')
            failure = compile_one(bad, verb, 'S324', target)['contractFailure']
            check((failure['inputs'], failure['expected'], failure['actual']) == ([0], 4, 24), failure)


def multiple_units():
    entry, types = work/'entry.gy', work/'types.gy'
    entry.write_bytes(b'fn main()->unit{let b=stdin_bytes();store_field(Header,other,b,42);write_bytes(b);}')
    cache = work/'store.gic'
    for i, offset in enumerate((24, 24, 20, 20)):
        types.write_bytes(decl.replace('@offset(24)', f'@offset({offset})').replace('@layout(32,8)', '@layout').encode())
        invoke([cc, 'dev', 'check-many', entry, types, '--json'], work)
        full = work/(f'full{i}'+suffix)
        cached = work/(f'cached{i}'+suffix)
        invoke([cc, 'dev', 'build-many', '-o', full, entry, types], work)
        p = invoke([cc, 'dev', 'build-many', '--jobs', str(2-i%2), '-o', cached, entry, types, '--incremental', cache], work)
        check(json.loads(p.stdout)['incremental']['cache'] == ('hit' if i%2 else 'written'), p.stdout)
        check(full.read_bytes() == cached.read_bytes(), (i, offset))
        out = bytearray(data)
        struct.pack_into('<I', out, offset, 42)
        check(invoke([cached], work, raw=data).stdout == out, (i, offset))


if __name__ == '__main__':
    with TemporaryDirectory(prefix='layout-store-', dir=root/'build') as tmp:
        work = Path(tmp)
        compile_one = ModuleBuilder(work, check)
        stores()
        guards()
        reject()
        exports()
        multiple_units()
    print(json.dumps(dict(passed=checks, host=host, widths=[1, 2, 4, 8], wrongField='other')))
