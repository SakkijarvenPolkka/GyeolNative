"""Exercise nominal integer fields and storage widths at public source boundaries."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coff import validate_coff
from exports import validate_elf
from variants import ModuleBuilder, cc, host, invoke, root, suffix, dev_success

checks = 0


def check(ok, why):
    global checks
    assert ok, why
    checks += 1


def mismatch(src, expected, actual):
    err = compile_one(src, 'build', 'S305')
    check((err['expected'], err['actual']) == (expected, actual), err)


def records():
    names = 'distinct Index=i64;distinct Handle=i64;distinct Port=u16;'
    row = 'struct Row{slot:Index,port:Port}'
    main = """
fn move(r:Row)->Row{return Row(Index(i64(r.slot)+1),r.port);}
fn main()->i64 {
    var current=Row(Index(6),Port(65535));
    let original=current;
    current.slot=Index(9);
    var rows=[original,current];
    rows[1].slot=Index(20);
    vec v:Row;
    vec_push(v,move(rows[1]));
    map m:str,Row;
    m["x"]=v[0];
    m["x"].port=Port(6);
    assert(m["x"].slot==Index(21));
    assert(v[0].port==Port(65535));
    return i64(original.slot)+i64(current.slot)+i64(v[0].slot)+i64(m["x"].port);
}
"""
    for src in (names+row+main, row+main+names):
        exe = compile_one(src)
        check(invoke([exe], work).stdout.strip() == b'42', src)
    # Resolve an integer declared in a later file without renumbering types.
    for name, text in (('row', row+main), ('names', names)):
        (work/(name+'.gy')).write_bytes(text.encode())
    multi = work/('multi'+suffix)
    invoke([cc, 'dev', 'build-many', '--jobs', '2', '-o', multi, 'row.gy', 'names.gy'], work)
    check(invoke([multi], work).stdout.strip() == b'42', 'multi')
    for before, after, expected, actual in (
        ('Index(6)', 'Handle(6)', 'Index', 'Handle'),
        ('Index(9)', '9', 'Index', 'i64'),
        ('Index(20)', 'Handle(20)', 'Index', 'Handle'),
        ('Port(6)', '6', 'Port', 'i64'),
        ('m["x"].slot==Index(21)', 'm["x"].slot==Handle(21)', 'Index', 'Handle'),
    ):
        mismatch(row+names+main.replace(before, after), expected, actual)


def layouts():
    decl = """struct Header @layout(16,8) { tag:Tag,port:Port,size:Size,delta:Delta }
distinct Tag=u8; distinct Port=u16; distinct Size=u32; distinct Delta=i64;
distinct Other=u16;
"""
    # Gaps and guard bytes must survive stores. Reads must recover unsigned
    # values without sign extension and preserve the signed word in full.
    prefix = 'fn main()->unit{let b=stdin_bytes();let h=byte_slice(b,8,24);'
    for tag, port, size, delta in ((0, 0, 0, 0), (255, 65535, 4294967295, -9223372036854775808),
                                   (129, 33000, 2181038080, 9223372036854775807)):
        source = decl + prefix
        raw = bytes(range(32))
        expected = bytearray(raw)
        for field, ty, value, fmt, at in (
            ('tag', 'Tag', tag, 'B', 0), ('port', 'Port', port, 'H', 2),
            ('size', 'Size', size, 'I', 4), ('delta', 'Delta', delta, 'q', 8),
        ):
            source += f'store_field(Header,{field},h,{ty}({value}));'
            source += f'let v{at}:{ty}=layout(Header,h).{field};assert(i64(v{at})=={value});'
            struct.pack_into('<'+fmt, expected, 8+at, value)
        exe = compile_one(source+'write_bytes(b);}')
        check(invoke([exe], work, raw=raw).stdout == expected, (tag, port, size, delta))
    for stmt, expected, actual in (
        ('store_field(Header,port,h,Other(1));', 'Port', 'Other'),
        ('store_field(Header,port,h,1);', 'Port', 'i64'),
        ('let x:Other=layout(Header,h).port;', 'Other', 'Port'),
        ('let x:i64=layout(Header,h).tag;', 'i64', 'Tag'),
    ):
        mismatch(decl+prefix+stmt+'}', expected, actual)


def devices():
    decl = """distinct Offset=i64;distinct Length=i64;
distinct Byte=u8;distinct Slot=u16;distinct Index=u32;
struct Descriptor @layout(8,4){slot:Slot,tag:Byte,index:Index}
"""
    body = """
fn step(p:Offset, n:Length)->Offset { return Offset(i64(p)+i64(n)); }
fn main(x:i64,y:i64)->i64 {
    var p=Offset(x);
    p=step(p,Length(y));
    if p==Offset(x) {return i64(Byte(255));}
    if p==Offset(0) {return i64(Slot(65535));}
    return i64(p)+i64(Index(4294967295))+offsetof(Descriptor,index);
}
"""
    for target in ('bare-x64', 'bare-arm64', 'bare-rv64', 'uefi-x64'):
        src = decl+body
        compile_one(src, 'check', target=target)
        image = compile_one(src, target=target)
        again = compile_one(body+decl, target=target)
        check(image.read_bytes() == again.read_bytes(), target)
        for before, after, code in (
            ('step(p,Length(y))', 'step(Length(x),Length(y))', 'S305'),
            ('p==Offset(x)', 'p==Length(x)', 'S305'),
            ('Byte(255)', 'Byte(256)', 'S104'),
            ('Slot(65535)', 'Slot(x)', 'S204'),
            ('Index(4294967295)', 'Index(4294967296)', 'S104'),
            ('return i64(p)+', 'return p+', 'S305'),
        ):
            compile_one(src.replace(before, after), 'build', code, target)
    compile_one('distinct Flag=i64;fn main(x:Flag,y:i64)->i64{return y;}', 'build', 'S362', 'uefi-x64')


def artifacts(original, typed, name, arguments, result):
    """The checked physical signature, public header and proof must all agree."""
    for target in ('linux-x64', 'windows-x64'):
        for verb in ('object', 'proof', 'header'):
            raw = compile_one(original, verb, target=target)
            named = compile_one(typed, verb, target=target)
            check(raw == named, (name, target, verb))
            if verb == 'object':
                obj = named
            elif verb == 'header':
                header = named
            else:
                proof = named
        symbol, = proof['exports']
        check(symbol['symbol'] == name, symbol)
        if target == 'linux-x64':
            validate_elf(obj, proof, {'premultiply_rgba8'}, pcm={'pcm_double'})
            reference = proof
        else:
            validate_coff(obj, proof, header.decode('ascii'), reference)
        view = json.loads(invoke([cc, 'inspect', 'unit.gy', '--symbols', '--json',
                                  '--target', target], work).stdout)
        fn, = (f for f in view['functions'] if f['name'] == name)
        check([a['type'] for a in fn['parameters']] == arguments and fn['result'] == result, fn)


def checked_program(src, name):
    """Check the final byte range in a live application against the exported leaf."""
    for target in ('linux-x64', 'windows-x64'):
        compile_one(src, 'check', target=target)
        out = compile_one(src, 'build', target=target)
        obj = compile_one(src, 'object', target=target)
        proof = compile_one(src, 'proof', target=target)
        header = compile_one(src, 'header', target=target)
        args = ['unit.gy', '--target', target, '--json']
        check(json.loads(invoke([cc, 'dev', 'check', '--export', *args], work).stdout) == dev_success(), target)
        view = json.loads(invoke([cc, 'inspect', '--symbols', *args], work).stdout)
        fn, = (f for f in view['functions'] if f['name'] == name)
        symbol, = proof['exports']
        start = symbol['offset']
        leaf = fn['machine']['leaf']
        code = out.read_bytes()[leaf['start']:leaf['end']]
        check(symbol['symbol'] == name and name.encode() in header, (target, name))
        check(code and code == obj[start:start+len(code)] == bytes.fromhex(symbol['hex']), (target, name))


def rejected_kernel(src):
    # Independently replay the failing alpha channel. A count type cannot
    # change the formula, relax the size limit or allow partial artifacts.
    wrong = src.replace('splat(128)', 'splat(0)')
    over = src.replace('max_bytes: 263', 'max_bytes: 1')
    for target in ('linux-x64', 'windows-x64'):
        for verb in ('check', 'build', 'object', 'proof', 'header'):
            err = compile_one(wrong, verb, 'S324', target)['contractFailure']
            a = err['a']
            check(err['reason'] == 'spec_mismatch' and err['outputByte'] % 4 == 3 and
                  err['expected'] == a and err['actual'] == (a*255*257 >> 16) != a, err)
            err = compile_one(over, verb, 'S324', target)['contractFailure']
            check(err['reason'] == 'max_bytes' and err['actual'] > err['limit'] == 1, err)


def buffers():
    decl = 'distinct Count=i64;distinct Blocks=i64;'
    data = bytes(range(0, 240, 7))+b'\x81\xff'
    for name, stride in (('premultiply_rgba8', 4), ('pcm_double', 2)):
        original = (root/f'examples/{name}.gy').read_text('utf8')
        named = decl+original.replace('byte_len:usize', 'byte_len:Count')
        main = """
fn main(n:i64)->unit {
    let p=stdin_bytes();
    let rc=KERNEL(p,Count(n));
    print(rc);
    write_bytes(p);
}
""".replace('KERNEL', name)
        artifacts(original, named, name, ['*mut u8', 'Count'], 'i32')
        checked_program(named+main, name)
        if stride == 4:
            rejected_kernel(named+main)
        status = 'distinct Status=u8;'+named.replace('->i32', '->Status')
        status_main = main.replace('let rc=', 'let rc:Status=').replace('print(rc)', 'print(i64(rc))')
        artifacts(original, status, name, ['*mut u8', 'Count'], 'Status')
        checked_program(status+status_main, name)
        mismatch(status+status_main.replace('rc:Status=', 'rc:Count='), 'Count', 'Status')
        app = compile_one(named+main)
        checked = compile_one(status+status_main)
        for n in (-1, 0, 1, stride, 16, 16+stride, len(data), len(data)+stride, 2**63-1):
            out = invoke([app, str(n)], work, raw=data).stdout
            check(invoke([checked, str(n)], work, raw=data).stdout == out, (name, n))
            rc, payload = out.split(b'\n', 1)
            valid = 0 <= n <= len(data) and n % stride == 0
            expected = bytearray(data)
            if valid:
                for i in range(0, n, stride):
                    if stride == 4:
                        for k in range(i, i+3):
                            expected[k] = (data[k]*data[i+3]+127)//255
                    else:
                        v, = struct.unpack_from('<h', data, i)
                        struct.pack_into('<h', expected, i, min(32767, max(-32768, 2*v)))
            check(int(rc) == int(not valid) and payload == expected, (name, n, out))
        mismatch(named+main.replace('Count(n)', 'Blocks(n)'), 'Count', 'Blocks')
        mismatch(named+main.replace('Count(n)', 'n'), 'Count', 'i64')
        compile_one(named.replace('data:*mut u8', 'data:Count'), 'build', 'S354')
        for width in ('u8', 'u16', 'u32'):
            short = named.replace('Count=i64', 'Count='+width)
            compile_one(short+main.replace('Count(n)', 'Count(0)'), 'check')


def register_kernels():
    # One physical register can hold eight independent u16 lanes. Preserve
    # the logical element even across an inline kernel and a record field.
    plain = (root/'examples/damage.gy').read_text('utf8').split('fn main')[0]
    decl = 'distinct Pixel=u16;distinct Sample=u16;'
    named = decl+plain.replace('[i64;8]', '[Pixel;8]')
    artifacts(plain, named, 'damage', ['[Pixel;8]']*3, '[Pixel;8]')
    body = """
struct Box{p:Pixel}
fn run(a:[Pixel;8])->[Pixel;8] {
    return damage(a,[Pixel(1);8],[Pixel(8);8]);
}
fn main()->unit {
    var a=[Pixel(0),Pixel(1),Pixel(8),Pixel(9),Pixel(10),Pixel(51),Pixel(32769),Pixel(65535)];
    let copy=a;
    a=run(a);
    for i in 0..array_len(a) {print(i64(a[i]));}
    assert(copy[5]==Pixel(51));
    let box=Box(a[5]);
    a[5]=Pixel(7);
    assert(box.p==Pixel(42));
    assert(a[5]==Pixel(7));
}
"""
    checked_program(named+body, 'damage')
    app = compile_one(named+body)
    values = [int(x) for x in invoke([app], work).stdout.splitlines()]
    check(values == [0, 0, 0, 0, 1, 42, 32760, 65526], values)
    mismatch(named+body.replace('Pixel(1);8', 'Sample(1);8'), '[Pixel;8]', '[Sample;8]')
    mismatch(named+body.replace('Pixel(7);', 'Sample(7);'), 'Pixel', 'Sample')
    mismatch(named+body.replace('Pixel(8);8', '8;8'), '[Pixel;8]', '[i64;8]')
    compile_one(named.replace('b:[Pixel;8]', 'b:[Sample;8]'), 'build', 'S320')
    compile_one(named+body.replace('a=run(a);', 'let s=a[0..1];'), 'build', 'S305')
    compile_one(named+body.replace('Pixel(65535)', 'Pixel(65536)'), 'build', 'S104')
    # The ordinary word-vector ABI reads the low 16 bits independently.
    # Result lanes must have room for every value through 65535.
    for ty in ('u32', 'i64'):
        source = named.replace('Pixel=u16', 'Pixel='+ty)
        code = body.replace('Pixel(32769)', 'Pixel(98305)')
        check([int(x) for x in invoke([compile_one(source+code)], work).stdout.splitlines()] == values, ty)
    compile_one(named.replace('Pixel=u16', 'Pixel=u8'), 'build', 'S202')

    # Two packed words cover the same 128 bits. Use signed i64 for the
    # packed representation, including negative words and high-bit lanes.
    packed = plain.replace('[i64;8]', '[i64;2]')
    data = 'distinct Quad=i64;distinct Other=i64;'+packed.replace('[i64;2]', '[Quad;2]')
    artifacts(packed, data, 'damage', ['[Quad;2]']*3, '[Quad;2]')
    lanes = [(0, 1, 2, 3, 8, 9, 32768, 65535), (0, 2, 1, 1, 2, 3, 7, 13), (1, 0, 0, 4, 2, 1, 3, 5)]

    def words(xs):
        return struct.unpack('<qq', struct.pack('<8H', *xs))

    args = ','.join(f'[Quad({a}),Quad({b})]' for a, b in map(words, lanes))
    body = 'fn main()->unit{let x=damage('+args+');print(i64(x[0]));print(i64(x[1]));}'
    checked_program(data+body, 'damage')
    expected = words([max(0, a-b-c) for a, b, c in zip(*lanes)])
    actual = tuple(map(int, invoke([compile_one(data+body)], work).stdout.splitlines()))
    check(actual == expected, (actual, expected))
    mismatch(data+body.replace('Quad(', 'Other('), '[Quad;2]', '[Other;2]')
    compile_one(data.replace('Quad=i64', 'Quad=u32'), 'build', 'S202')
    pair = '[Quad(12),Quad(30)]'
    typed_pair = ('fn pair()->[Quad;2]{return (('+pair+'));}'
                  'fn main()->i64{var p:[Quad;2]='+pair+';p=('+pair+');'
                  'let q=pair();return i64(p[0])+i64(q[1]);}')
    check(invoke([compile_one(data+typed_pair)], work).stdout.strip() == b'42', typed_pair)
    for unconstrained in (pair, '[Quad(0);2]', '('+pair+')'):
        compile_one(data+'fn main()->unit{let p='+unconstrained+';}', 'build', 'S305')
    # Fully spell the export contract. The sample only requests an
    # application kernel and deliberately omits two export fields.
    plain = (root/'examples/sub32.gy').read_text('utf8').split('fn main')[0]
    plain = plain.replace('max_bytes:', 'target: x86_64 max_branches: 0 max_bytes:')
    decl = 'distinct Amount=u32;distinct Other=u32;'
    named = decl+plain.replace('i64', 'Amount')
    artifacts(plain, named, 'sub32', ['Amount', 'Amount'], 'Amount')
    body = 'fn main()->i64{return i64(sub32(Amount(4294967295),Amount(4)));}'
    checked_program(named+body, 'sub32')
    check(invoke([compile_one(named+body)], work).stdout.strip() == b'4294967291', named)
    mismatch(named+body.replace('Amount(4)', 'Other(4)'), 'Amount', 'Other')
    compile_one(named.replace('Amount=u32', 'Amount=u16'), 'build', 'S350')


def cache():
    # Same-width renames leave the physical signature unchanged. A warm
    # compiler must still type-check the caller before reusing its product.
    unit = (root/'examples/byte_pipeline.gy').read_text('utf8')
    src = ('distinct Count=i64;distinct Width=i64;'+unit.replace('count:usize', 'count:Count')
           .replace('out,array_len(out)', 'out,Count(array_len(out))'))
    clean = compile_one(src)
    path, cache = work/'unit.gy', work/'typed.gic'

    def build(label, jobs, error=False):
        out = work/(label+suffix)
        reply = json.loads(invoke([cc, 'dev', 'build', path, '--jobs', str(jobs), '--incremental', cache,
                                   '-o', out], work, int(error)).stdout)
        if error:
            check(reply['code'] == 'S305' and not out.exists(), reply)
            check((reply['expected'], reply['actual']) == ('Width', 'Count'), reply)
        else:
            check(out.read_bytes() == clean.read_bytes(), reply)
        return reply

    build('cold', 2)
    prior = cache.read_bytes()
    path.write_bytes(src.replace('count:Count', 'count:Width').encode())
    build('mismatch', 2, True)
    check(cache.read_bytes() == prior, 'invalid edit replaced the warm snapshot')
    path.write_bytes(src.encode())
    check(build('repeat', 2)['incremental']['cache'] == 'hit', 'restored snapshot')


with TemporaryDirectory(prefix='distinct-use-', dir=root/'build') as tmp:
    work = Path(tmp)
    compile_one = ModuleBuilder(work, check)
    records()
    layouts()
    devices()
    buffers()
    register_kernels()
    cache()
print(json.dumps(dict(passed=checks, host=host)))
