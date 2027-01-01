"""Exercise both declaration and field continuations through real codegen."""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix

with TemporaryDirectory(prefix='nominal-pages-', dir=root/'build') as folder:
    work = Path(folder)
    src = work/'types.gy'
    count = 0

    def compile_one(source, error=None, **options):
        global count
        count += 1
        src.write_bytes(source.encode())
        dest = work/(str(count)+suffix)
        args = [cc, 'build', src, '-o', dest]
        for name, value in options.items():
            args.extend(['--'+name, value])
        if error:
            result = json.loads(invoke(args, work, 1).stdout)
            assert result['code'] == error and not dest.exists(), result
            assert json.loads(invoke([cc,'check',src,'--json'],work,1).stdout) == result
            return result
        invoke(args, work)
        return dest

    def run(image, *want):
        values = invoke([image], work).stdout.decode().splitlines()
        assert values == list(map(str,want)), values

    def inspect():
        return json.loads(invoke([cc,'inspect',src,'--symbols','--json'],work).stdout)

    # Mix all three declaration classes. Vary declaration order and reuse
    # member names so that matching only a field hash would be observable.
    n = 1403
    prefix = ''.join(f'struct R{i}{{x:i64}}distinct D{i}=i64;struct L{i} @layout {{x:u8}}\n'
                     for i in range(n))
    layout = 'struct Wire @layout {'+','.join(f'f{i}:u16' for i in range(277))+'}'
    head = prefix + layout + 'struct Last{x:D1402,tail:str}'
    code = """
    fn change(xs:[Last;2])->[Last;2]{
        var result=xs;
        result[1].x=D1402(offsetof(Wire,f276));
        return result;
    }
    fn main()->i64{
        let original=[Last(D1402(40),"saved");2];
        let xs=change(original);
        print(original[1].tail);
        print(i64(original[1].x));
        print(i64(xs[1].x));
        return sizeof(Wire)+R1402(1).x+sizeof(L1402);
    }"""
    image = compile_one(head+code)
    run(image,'saved',40,552,556)
    view = inspect()
    assert len(view['distinctTypes']) == n and len(view['structs']) == n*2+2
    assert view['structs'][-2]['fields'][-1]['offsetBytes'] == 552
    assert view['structs'][-1]['fields'][0]['type'] == 'D1402'
    assert next(f for f in view['functions'] if f['name']=='change')['result'] == '[Last;2]'
    compile_one(head+code, target='windows-x64' if host=='linux-x64' else 'linux-x64')
    for _ in range(2):
        assert compile_one(head+code, incremental='cache').read_bytes() == image.read_bytes()
    changed = head.replace('f276:u16', 'f276:u16 @offset(558)')+code
    cached = compile_one(changed, incremental='cache')
    run(cached,'saved',40,558,562)
    assert compile_one(changed).read_bytes() == cached.read_bytes()
    bad = compile_one(head+code.replace('D1402(40)','D1401(40)'), 'S305')
    assert (bad['expected'], bad['actual']) == ('D1402','D1401'), bad
    compile_one(head+'struct D1402{x:i64}'+code, 'S328')
    compile_one(head.replace('f276:u16','f3:u16')+code,'S328')

    # Force field continuations in two declarations. Their physical offsets
    # differ from the logical order and their snapshots exceed 2048 words.
    width = 2051
    fields = ','.join(f'p{i}:i64' for i in range(width))
    numbers = ','.join(map(str, range(width)))
    wide = 'struct Wide{'+fields+',last:str @offset(17000)}'
    wide += 'struct Other{'+fields+'}'
    values = """
    fn main()->i64{
        let value=Wide(NUMBERS,"wide");
        var rows=[value;2];
        vec v:Wide;
        vec_push(v,value);
        rows[1].p2050=7;
        print(v[0].last);
        print(rows[0].p2050);
        print(rows[1].p2050);
        return Other(NUMBERS).p2049+v[0].p2050;
    }""".replace('NUMBERS',numbers)
    run(compile_one(wide+values),'wide',2050,7,4099)
    bad = compile_one(wide+values.replace('"wide"', 'false'), 'S305')
    assert bad['argIndex'] == width+1, bad
    compile_one(wide.replace('@offset(17000)','@offset(16400)')+values, 'S330')
    compile_one(wide+values.replace('v[0].last','v[0].lost'), 'S329')
    compile_one(wide+values.replace(',"wide"', ''), 'S307')

print(json.dumps(dict(host=host, passed=count, builds=count, declarations=3*n+2, fields=width+1)))
