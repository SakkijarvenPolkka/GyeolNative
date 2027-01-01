"""External byte layouts through check, inspect, execution and export."""
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import ctypes
import json
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root, suffix

checks = 0
decl = 'struct Header @layout(16,8){tag:u8,flags:u16,length:u32,next:i64}\n'
empty = 'fn main()->unit{}'


def check(ok, details):
    global checks
    if not ok:
        raise AssertionError(details)
    checks += 1


def inspect(source):
    src = work/'inspect.gy'
    src.write_bytes(source.encode())
    return json.loads(invoke([cc, 'inspect', src, '--json'], work).stdout)


def natural():
    # Let the host's native structure machinery supply the oracle. Cover
    # every ordered triple, including tail padding and repeated widths.
    kinds = dict(u8=ctypes.c_uint8, u16=ctypes.c_uint16, u32=ctypes.c_uint32, i64=ctypes.c_int64)
    rows, code, expected = [], [], []
    for n, fields in enumerate(product(kinds, repeat=3)):
        name = f'Layout{n}'
        spec = [(f'f{i}', kinds[t]) for i, t in enumerate(fields)]
        layout = type(name, (ctypes.Structure,), {'_fields_': spec})
        rows.append('struct '+name+' @layout {'+','.join(f'f{i}:{t}' for i,t in enumerate(fields))+'}')
        code.extend([f'print(sizeof({name}));', f'print(alignof({name}));'])
        code.extend(f'print(offsetof({name},{field}));' for field,_ in spec)
        expected.append((ctypes.sizeof(layout), ctypes.alignment(layout),
                         [(field, ty, getattr(layout,field).offset) for (field,_),ty in zip(spec,fields)]))
    source = '\n'.join(rows+['fn main()->unit {', *code, '}'])
    compile_one(source, 'check')
    result = inspect(source)
    check(len(result['structs']) == len(expected), result['structs'])
    answers = []
    for info, (size, align, members) in zip(result['structs'], expected):
        check((info['payloadBytes'], info['alignmentBytes']) == (size, align), info)
        check([(m['name'],m['type'],m['offsetBytes']) for m in info['fields']] == members, info)
        answers += [size, align, *(m[2] for m in members)]
    out = invoke([compile_one(source)], work).stdout
    check(list(map(int,out.splitlines())) == answers, out)


def read_external():
    # The wrong +8 reads a plausible adjacent word. Resolve the actual
    # length by name across units, including forward constant initializers.
    main = """
const Length=offsetof(Header,length);
const Bytes=sizeof(Header);
const Alignment=alignof(Header);
@unsafe fn main()->unit {
    let buf=stdin_bytes();
    if array_len(buf)<Bytes || addr(buf)%Alignment!=0 { return; }
    print(ptr(*u32,addr(buf)+Length)[0]);
    print(ptr(*u32,addr(buf)+8)[0]);
}
"""
    units = [work/'entry.gy', work/'types.gy']
    units[0].write_bytes(main.encode())
    units[1].write_bytes(decl.encode())
    out = work/('many'+suffix)
    invoke([cc,'check-many',*units,'--json'],work)
    invoke([cc,'build-many','-o',out,*units],work)
    data = struct.pack('<BxHIQ', 1, 2, 42, 99)
    check(invoke([out], work, raw=data).stdout.splitlines() == [b'42', b'99'], 'wrong field')
    check(invoke([out], work, raw=data[:-1]).stdout == b'', 'short input')
    mixed = decl+'struct V{a:i64 @offset(16),b:bool}'+empty
    record = inspect(mixed)['structs'][1]
    check(record['payloadBytes']==24 and 'alignmentBytes' not in record, record)
    check([f['offsetBytes'] for f in record['fields']]==[16,8],record)
    # Function names remain contextual in expressions.
    shadow = 'fn sizeof(x:i64)->i64{return x+1;}fn main()->i64{return sizeof(9);}'
    check(invoke([compile_one(shadow)],work).stdout.strip()==b'10', 'shadow')
    sparse = 'struct T @layout(136,8){a:u8,b:i64 @offset(0x80)}'
    code = sparse+'fn main()->i64{return sizeof(T)+offsetof(T,b);}'
    check(invoke([compile_one(code)],work).stdout.strip()==b'264', 'sparse')
    # A byte layout does not allocate its declared extent. Test the last
    # representable size without actually accessing the sparse storage.
    high = 'struct T @layout(9223372036854775807,1){x:u8 @offset(0x7ffffffffffffffe)}'
    code = high+'const N=sizeof(T);fn main()->unit{print(N);print(offsetof(T,x));}'
    values = invoke([compile_one(code)],work).stdout.splitlines()
    check(list(map(int,values))==[2**63-1,2**63-2],values)
    for target in ('bare-x64','bare-arm64','bare-rv64','uefi-x64'):
        entry = 'fn main(a:i64,b:i64)->i64{return a+offsetof(Header,length);}'
        literal = entry.replace('offsetof(Header,length)','4')
        compile_one(decl+entry, 'check', target=target)
        got = compile_one(decl+entry, target=target)
        expected = compile_one(literal, target=target)
        check(got.read_bytes()==expected.read_bytes(), target)


def reject():
    def fail(source, code, token=None, hint=None):
        src = '// 결\n'+source
        for verb in ('check','build'):
            info = compile_one(src, verb, code)
            if token:
                span = info['span']
                check(src.encode()[span['start']:span['end']].decode()==token, info)
            if hint:
                check(hint in info.get('hint',''), info)
        return info

    fail(decl.replace('16,8','12,8')+empty, 'S370', '12', 'payloadBytes')
    fail(decl.replace('16,8','16,4')+empty, 'S370', '4', 'alignmentBytes')
    fail(decl.replace('flags:u16','flags:bool')+empty, 'S370', 'bool')
    fail(decl+'fn main()->unit{let h=Header(1,2,3,4);}', 'S370', 'Header')
    fail(decl+'fn f(h:Header)->unit{}'+empty, 'S370', 'Header')
    fail(decl+'fn f(xs:[Header;2])->unit{}'+empty, 'S370', 'Header')
    fail(decl+'struct Outer @layout {h:Header}'+empty, 'S370', 'Header')
    fail('struct V{a:i64} fn main()->i64{return sizeof(V);}', 'S370', 'V')
    fail('const X=sizeof(Missing);'+empty, 'S370', 'Missing')
    err = fail(decl+'const X=offsetof(Header,lenght);'+empty, 'S329', 'lenght')
    check(err['suggestions'][0]['name']=='length',err)
    fail('struct T @layout {a:u8,a:u16}'+empty, 'S328')
    fail('struct T @layout {a:u8,b:u32 @offset(2)}'+empty, 'S330', '2', 'multiple')
    fail('struct T @layout {a:i64,b:u32 @offset(4)}'+empty, 'S330', '4', 'multiple')
    fail('struct T @layout {a:u8 @offset(8),b:u8 @offset(1)}'+empty, 'S330', '1')
    # Neither the field end nor final alignment may wrap into signed i64.
    fail('struct T @layout {a:i64 @offset(9223372036854775800)}'+empty,'S330')
    fail('struct T @layout {a:i64,b:u8 @offset(9223372036854775806)}'+empty,'S330')
    fail('struct T @layout {a:u8 @offset(9223372036854775806),b:u16}'+empty,'S330','b')
    fields = ','.join('f'+str(i)+':u8' for i in range(16))
    compile_one('struct T @layout(16,1){'+fields+'}'+empty, 'check')
    compile_one('struct T @layout(17,1){'+fields+',last:u8}'+empty, 'check')
    fail('struct T @layout {'+fields+',f0:u8}'+empty, 'S328','f0')


def exports():
    src = decl+"""@spec {range0:0 7 result:add(x0,4)}
fn payload(x:i64)->i64 {return x+offsetof(Header,length);}
fn main()->i64 {return payload(3);}
"""
    for target in ('linux-x64','windows-x64'):
        proof = compile_one(src, 'proof', target=target)['exports'][0]
        obj = compile_one(src, 'object', target=target)
        header = compile_one(src, 'header', target=target)
        app = compile_one(src, target=target)
        body = bytes.fromhex(proof['hex'])
        offset = proof['offset']
        check(proof['spec']['cases']==8 and b'payload' in header, proof)
        check(obj[offset:offset+len(body)]==body and body in app.read_bytes(), proof)
        if target==host:
            check(invoke([app], work).stdout.strip()==b'7',target)
    for verb in ('check','build','object','header','proof'):
        bad = src.replace('Header,length','Header,next')
        fail = compile_one(bad, verb, 'S324')['contractFailure']
        check((fail['inputs'],fail['expected'],fail['actual'])==([0],4,8),fail)
        compile_one(src.replace('16,8','17,8'),verb,'S370')


if __name__=='__main__':
    with TemporaryDirectory(prefix='struct-layout-', dir=root/'build') as tmp:
        work = Path(tmp)
        compile_one = ModuleBuilder(work, check)
        natural()
        read_external()
        reject()
        exports()
    print(json.dumps(dict(passed=checks,host=host,naturalLayouts=64)))
