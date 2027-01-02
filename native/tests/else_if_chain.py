"""Core .gy conditional chains through the native checker, emitter and runtime."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix, dev_success

checks = 0
serial = 0


def check(ok, detail):
    global checks
    if not ok:
        raise AssertionError(detail)
    checks += 1


def build(source, error=None, target=None):
    global serial
    serial += 1
    path = work/'chain.gy'
    path.write_bytes(source.encode())
    opts = ['--target', target] if target else []
    dst = work/(str(serial) + ('.bin' if target else suffix))
    for args in (['check', path, '--json'], ['build', path, '-o', dst]):
        row = json.loads(invoke([cc, 'dev', *args, *opts], work, int(bool(error))).stdout)
        if error:
            code, token = error
            span = row['span']
            got = path.read_bytes()[span['start']:span['end']]
            check(row['code'] == code and got == token.encode() and not dst.exists(), (row, got))
        else:
            check(row == dev_success(), row)
    return row if error else dst


def expect(app, x, *values):
    out = invoke([app, str(x)], work).stdout.splitlines()
    check(out == [str(v).encode() for v in values], (x, out, values))


def chain(size, wrapped):
    # Every second link can be an explicit single-conditional block.
    body = 'else {v=-1;}'
    for i in reversed(range(size)):
        body = f'if x=={i} {{v={i+1};}} ' + body
        if i:
            body = 'else {' + body + '}' if wrapped and i%2 else 'else ' + body
    return 'fn main(x:i64)->i64{var v=0;' + body + 'return v;}'


with TemporaryDirectory(dir=root/'build', prefix='else-if-') as tmp:
    work = Path(tmp)
    # Conditions have effects and overlap. A sequence of independent ifs
    # would print extra tags, and a speculative division could trap on zero.
    app = build("""fn hit(tag:i64,x:i64)->bool { print(tag); return x<=tag; }
fn main(x:i64)->i64 {
    var result=40;
    if hit(1,x) {let v=10; result=v;}
    else // another condition
    if hit(2,x) {let v=20; result=v;}
    else if hit(3,x) && 9/x>0 {let v=30; result=v;}
    return result;
}""")
    expect(app, 0, 1, 10)
    expect(app, 2, 1, 2, 20)
    expect(app, 3, 1, 2, 3, 30)
    expect(app, 4, 1, 2, 3, 40)

    # A sibling after the inner chain belongs only to the enclosing else.
    app = build("""fn main(x:i64)->i64 {
    var z=0;
    if x<0 {return 1;}
    else {
        if x==0 {z=2;} else if x==1 {z=3;} else {z=4;}
        z=z+10;
    }
    return z;
}""")
    for x, want in [(-1, 1), (0, 12), (1, 13), (2, 14)]:
        expect(app, x, want)

    app = build("""fn main(n:i64)->i64 {
    var z=0;
    for i in 0..n {
        if i==1 {continue;} else if i==5 {break;}
        else if i<3 {z=z+i;} else {z=z-1;}
        z=z+10;
    }
    return z;
}""")
    report = json.loads(invoke([cc, 'inspect', work/'chain.gy', '--symbols'], work).stdout)
    ir = report['functions'][0]['machine']['ir']
    check(ir['scheduledLoops'] == 1, ir)
    for n, want in [(0, 0), (1, 10), (2, 10), (3, 22), (4, 31), (5, 40), (12, 40)]:
        expect(app, n, want)

    # The entry, two blocks per condition and a single shared join fit
    # the hosted IR budget. A separate join per arm would truncate it.
    size = 220
    flat, mixed = (build(chain(size, wrapped)) for wrapped in (False, True))
    check(flat.read_bytes() == mixed.read_bytes(), 'different chain lowering')
    report = json.loads(invoke([cc, 'inspect', work/'chain.gy', '--symbols'], work).stdout)
    ir = report['functions'][0]['machine']['ir']
    check(ir['blocks'] == 2*size+2 and not ir['flags'] & 1, ir)
    for x in (-1, 0, 1, 47, 48, 172, 219, 220):
        expect(flat, x, x+1 if 0 <= x < 220 else -1)

    # Fallback for an exhausted IR table must preserve all target sites.
    large = build(chain(300, False))
    for x in (0, 255, 299, 300):
        expect(large, x, x+1 if x < 300 else -1)

    # Explicit alternate edges also drive the device backends.
    src = ('fn main(a:i64,b:i64)->i64{var z=0;if a<b{z=-1;}else if a==b{z=0;}'
           'else{z=1;}return z;}')
    nested = src.replace('else if', 'else {if').replace('return z;', '}return z;')
    for target in ('bare-x64', 'bare-arm64', 'bare-rv64'):
        a = build(src, target=target)
        b = build(nested, target=target)
        check(a.read_bytes() == b.read_bytes(), target)

    app = build('fn main(x:i64)->i64{if x<0{return 1;}else if x==0{return 2;}else{return 3;}}')
    for x, want in [(-1, 1), (0, 2), (1, 3)]:
        expect(app, x, want)
    build('fn main()->unit{if true{}else if false{}}')

    for body, code, token in [
        ('if true{}else if 2+3 {}', 'S305', '2+3'),
        ('if true{}else if {}', 'S204', '{'),
        ('if true{}else if false print(1);', 'S201', 'print'),
        ('if true{}else if false{}else{}else{}', 'S203', 'else'),
        ('if false{let a=1;}else if a==1{}', 'S303', 'a'),
        ('if false{}else if true{let local=1;}print(local);', 'S303', 'local'),
        ('if false{}else if true{let x=0;let x=1;}', 'S302', 'x'),
        ('if true{}else if false{break;}', 'S314', 'break'),
        ('if true{}else if false{continue;}', 'S315', 'continue'),
        ('if false{}else if true {' + 'if true{'*48 + '}'*49, 'S402', '{'),
    ]:
        build('// 결 🌱\r\nfn main()->unit{' + body + '}', (code, token))
    build('fn main()->i64{if true{return 1;}else if false{return 2;}}', ('S309', 'main'))
    build('fn main()->i64{if true{return 1;}else if false{return 2;}else{return 3;}return 4;}',
          ('S310', 'return'))
    print(json.dumps(dict(passed=checks, host=host, chains=serial)))
