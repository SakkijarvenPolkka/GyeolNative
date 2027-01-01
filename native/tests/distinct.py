"""Exercise hosted nominal integers through the native compiler and both object readers."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root, suffix
from exports import validate_elf
from coff import validate_coff

sample = (root/'examples/distinct.gy').read_text('utf8')
decl = sample[:sample.index('@spec')]
targets = ('linux-x64', 'windows-x64')
verbs = ('check', 'build', 'object', 'header', 'proof')
checks = 0


def check(ok, details):
    global checks
    if not ok:
        raise AssertionError(details)
    checks += 1


def cli(*args, error=None):
    data = json.loads(invoke([cc, *args], work, int(error is not None)).stdout)
    check(data['ok'] == (error is None) and data.get('code') == error, data)
    return data


def part(data, row):
    span = row['span']
    return data[span['start']:span['end']]


def run(image, want, *args):
    value = invoke([image, *args], work).stdout.splitlines()
    check(value == [str(v).encode() for v in want], value)


def check_exports():
    reference = None
    swapped = sample.replace('sector,buffer', 'buffer,sector')
    wrong = sample.replace('return x+1;', 'return x+2;')
    unavailable = sample.replace('next_sector(x:i64)', 'next_sector(x:Sector)')
    path = work/'request.gy'
    path.write_bytes(sample.encode())
    for target in targets:
        flags = ('--target', target)
        cli('check', '--export', path, '--json', *flags)
        product = {v: compile_one(sample, v, target=target) for v in verbs}
        image = product['build']
        if target == host:
            run(image, [42])
        info = cli('inspect', path, '--symbols', '--json', *flags)
        functions = {fn['name']: fn for fn in info['functions']}
        request = functions['request']
        check([p['type'] for p in request['parameters']] ==
              ['Port', 'i64', 'Sector', 'PhysAddr', 'i64', 'i64'], request)
        check(request['result'] == 'Sector' and request['machine']['reservedWords'] == 0, request)
        check([functions['next_sector']['index']] == [r['target'] for r in request['calls']], request)
        if target == host:
            check(cli('query', path, '--function', 'request')['symbol'] == request, request)
        # Validate the actual symbol table and match the program bytes. Only
        # the plain i64 helper is exported or covered by the arithmetic proof.
        raw, proof, header = product['object'], product['proof'], product['header']
        if target == 'linux-x64':
            validate_elf(raw, proof, results={'next_sector': 42})
            reference = proof
        else:
            validate_coff(raw, proof, header.decode('ascii'), reference)
        export, = proof['exports']
        check(export['symbol'] == 'next_sector' and b'request' not in header, export)
        span = functions['next_sector']['machine']['leaf']
        leaf = image.read_bytes()[span['start']:span['end']]
        offset = export['offset']
        check(leaf == raw[offset:offset+len(leaf)] == bytes.fromhex(export['hex']), leaf)
        # No output file may survive any rejection, including header/proof.
        for verb in verbs:
            error = compile_one(swapped, verb, 'S305', target)
            check((error['symbol'], error['argIndex'], error['expected'], error['actual']) ==
                  ('request', 3, 'Sector', 'PhysAddr') and part(swapped.encode(), error) == b'buffer', error)
            failure = compile_one(wrong, verb, 'S324', target)['contractFailure']
            check((failure['inputs'], failure['expected'], failure['actual']) == ([0], 1, 2), failure)
            compile_one(unavailable, verb, 'S350', target)
    for target in ('bare-x64', 'bare-arm64', 'bare-rv64', 'uefi-x64'):
        for verb in ('check', 'build'):
            compile_one(sample, verb, 'S362', target)


def check_conversions():
    # Compare entire images only for these specific pairs. Other optimizations
    # (for example inlining) need not make the same decisions on nominal types.
    simple = 'fn main(x:i64)->i64{return x;}'
    nominal = decl + simple.replace('return x;', 'return i64(VirtAddr(i64(PhysAddr(x))));')
    for target in targets:
        plain = compile_one(simple, target=target)
        typed = compile_one(nominal, target=target)
        check(plain.read_bytes() == typed.read_bytes(), target)
        if target == host:
            for n in (-2**63, -1, 0, 1, 2**63-1):
                run(typed, [n], str(n))
    once = 'fn tick()->i64{print(7);return 42;}fn main()->unit{var x=Sector(1);x=Sector(tick());'
    run(compile_one(decl+once+'if x==Sector(42){print(i64(x));}}'), [7, 42])
    for bits in (8, 16, 32):
        top = 2**bits-1
        head = f'distinct Lane = u{bits};fn main(x:i64)->i64{{return i64(Lane('
        for value in ('0', str(top), hex(top)):
            run(compile_one(head+value+'));}'), [int(value, 0)], '3')
        for value, code in (('-1', 'S104'), (str(top+1), 'S104'), (hex(top+1), 'S104'),
                            ('x', 'S204'), ('1+0', 'S204'), ('(1)', 'S204')):
            src = head+value+'));}'
            err = compile_one(src, 'build', code)
            check(part(src.encode(), err) == value.encode() and err['hint'], err)
    # The ordinary identifier 'distinct' is still contextual.
    run(compile_one('fn distinct(x:i64)->i64{return x;}fn main()->i64{let distinct=42;return distinct(distinct);}'), [42])
    # Exercise a staged ninth argument containing a nested constructor.
    params = ','.join('a%d:Sector'%i for i in range(9))
    wide = decl+'fn last('+params+')->Sector{return a8;}fn main()->i64{return i64(last('
    args = ['Sector(42)']*9
    run(compile_one(wide+','.join(args)+'));}'), [42])
    args[-1] = 'ProcessId(42)'
    check(compile_one(wide+','.join(args)+'));}', 'build', 'S305')['argIndex'] == 9, args)


def check_errors():
    for statement, expected, actual in (
        ('let x:PhysAddr=VirtAddr(2);', 'PhysAddr', 'VirtAddr'),
        ('var x=PhysAddr(2);x=Sector(3);', 'PhysAddr', 'Sector'),
        ('let x:Port=3;', 'Port', 'i64'),
        ('let x:i64=Port(3);', 'i64', 'Port'),
        ('let x=Sector(PhysAddr(2));', 'i64', 'PhysAddr'),
        ('let x=Sector(true);', 'i64', 'bool'),
        ('let x=Sector(2)==PhysAddr(2);', 'Sector', 'PhysAddr'),
        ('let x=Sector(1)+Sector(2);', 'i64', 'Sector'),
        ('let x=1+Sector(2);', 'i64', 'Sector'),
        ('let x=Sector(1)<Sector(2);', 'i64', 'Sector'),
        ('let pid=ProcessId(1);let raw=ptr(*u16,pid);', 'i64', 'ProcessId'),
    ):
        src = decl+'@unsafe fn main()->unit{'+statement+'}'
        err = compile_one(src, 'build', 'S305')
        check((err['expected'], err['actual']) == (expected, actual), err)
    end = 'fn main()->unit{}'
    for body, code in (
        ('fn f(v:VirtAddr)->PhysAddr{return v;}'+end, 'S305'),
        ('fn main()->Sector{return Sector(2);}', 'S308'),
        ('fn main(x:Port)->unit{}', 'S308'),
        ('fn main()->i64{return i64(Sector());}', 'S307'),
        ('fn main()->i64{return i64(Sector(2,3));}', 'S307'),
        ('fn main()->i64{return i64(42);}', 'S204'),
        ('fn main()->i64{return sizeof(Port);}', 'S370'),
        ('fn main()->unit{vec v:Port;}', 'S334'),
        ('fn main()->unit{let a=[Port(2)];}', 'S305'),
        ('fn main()->unit{let a:[Port;1]=[1];}', 'S202'),
        ('@extern("libc.so.6","foo") fn foo(n:Sector)->i64;'+end, 'S363'),
        ('@callback fn cb(n:Sector)->unit{}'+end, 'S363'),
        ('distinct Unchecked = Sector;'+end, 'S202'),
        ('distinct Float = f64;'+end, 'S202'),
        ('distinct Port = i64;'+end, 'S328'),
        ('struct Port{n:i64}'+end, 'S328'),
        ('fn Port()->unit{}'+end, 'S328'),
        ('const Port=1;'+end, 'S335'),
    ):
        compile_one(decl+body, 'build', code)
    compile_one(decl+'struct R{p:Port}'+end, 'build')
    names = ''.join(f'distinct N{i}=i64;' for i in range(128))
    compile_one(names+end, 'check')
    compile_one(names+'struct Extra{x:i64}'+end, 'build')
    compile_one(names+'struct N123{x:i64}'+end, 'build', 'S328')


def check_units():
    first, second = work/'main.gy', work/'types.gy'
    first.write_bytes(('\ufeff// 결\r\nfn main()->i64{let p=PhysAddr(42);return i64(id(p));}\r\n'
                       'fn id(p:PhysAddr)->PhysAddr{return p;}').encode())
    second.write_bytes(('distinct Port=u16; struct Size{x:i64} distinct PhysAddr=i64;'
                        'struct IO @layout{port:u16} distinct VirtAddr=i64;').encode())
    for i, files in enumerate(((first, second), (second, first))):
        cli('check-many', *files, '--json')
        out = work/('multi'+str(i)+suffix)
        cli('build-many', '--jobs', '2', '-o', out, *files)
        run(out, [42])
        view = cli('inspect', *files)
        check([(r['index'], r['name']) for r in view['structs']] == [(0,'Size'),(1,'IO')], view)
        rows = view['distinctTypes']
        check([(r['index'], r['name'], r['base']) for r in rows] ==
              [(0,'Port','u16'),(1,'PhysAddr','i64'),(2,'VirtAddr','i64')], rows)
        for row in rows:
            spelling = 'distinct '+row['name']+'='+row['base']+';'
            check(row['fileIndex'] == 2-i and part(second.read_bytes(), row) == spelling.encode(), row)
    first.write_bytes(first.read_bytes().replace(b'PhysAddr(42)', b'VirtAddr(42)'))
    err = cli('check-many', second, first, '--json', error='S305')
    check(err['fileIndex'] == 2 and err['argIndex'] == 1 and part(first.read_bytes(), err) == b'p', err)
    check('distinctTypes' not in cli('inspect', root/'examples/records.gy'), 'old schema')
    first.write_bytes(b'distinct Broken =')
    second.write_bytes(b'i64; fn main()->unit{}')
    cli('check-many', first, second, '--json', error='S316')


def check_cache():
    source, cache = work/'cache.gy', work/'snapshot.gic'
    source.write_bytes(sample.encode())
    images = []
    for jobs, result in (('2','written'), ('1','hit')):
        out = work/('jobs'+jobs+suffix)
        status = cli('build', '--jobs', jobs, source, '-o', out, '--incremental', cache)
        check(status['incremental']['cache'] == result, status)
        images.append(out.read_bytes())
    check(images[0] == images[1] == compile_one(sample).read_bytes(), 'cache/serial difference')
    prior = cache.read_bytes()
    source.write_bytes(sample.replace('Port = u16', 'Port = u8').encode())
    out = work/('bad'+suffix)
    cli('build', source, '-o', out, '--incremental', cache, error='S104')
    check(not out.exists() and prior == cache.read_bytes(), 'failed edit was published')
    source.write_bytes(sample.replace('Port = u16', 'Port = u32').encode())
    status = cli('build', source, '-o', out, '--incremental', cache)['incremental']
    check(status['invalidated'] == 3 and status['cache'] == 'written', status)
    check(out.read_bytes() == compile_one(source.read_text()).read_bytes(), status)


def check_linked_ir():
    # A numeric GIR call may refer to a plain checked function. The trial
    # never serializes a compiler-private nominal row number into GIB1.
    records = (root/'examples/ir-affine.gir').read_bytes().split(b'\n', 1)[1]
    header = b'gir1\nlink '+str(len(records)).encode()+b'\n'+records
    suffix_text = (root/'examples/affine.gy').read_bytes().split(b'fn main(')[0]
    src, packed = work/'linked.gir', work/'linked.gib'
    src.write_bytes(header+suffix_text)
    cli('ir-pack', src, '-o', packed)
    check(packed.read_bytes().startswith(b'GIB1LINK'), packed)
    for i, path in enumerate((src, packed)):
        out = work/('ir'+str(i)+suffix)
        cli('build', path, '-o', out)
        run(out, [53], '12')
    src.write_bytes(header+decl.encode()+suffix_text)
    for verb in ('build', 'object', 'header', 'proof', 'ir-pack'):
        out = work/('rejected-'+verb+(suffix if verb=='build' else '.out'))
        err = cli(verb, src, '-o', out, error='S349')
        check(part(src.read_bytes(), err) == b'distinct' and not out.exists(), err)


with TemporaryDirectory(prefix='distinct-', dir=root/'build') as folder:
    work = Path(folder)
    compile_one = ModuleBuilder(work, check)
    check_exports()
    check_conversions()
    check_errors()
    check_units()
    check_cache()
    check_linked_ir()
    print(json.dumps(dict(passed=checks, host=host, targets=targets, arithmeticCases=42)))
