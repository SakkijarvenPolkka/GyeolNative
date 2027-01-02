"""Exercise checked x64 loop placement and compare the emitted program with Python."""
import argparse
import json
import math
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix, win


def bits(x):
    return struct.unpack('<q', struct.pack('<d', x))[0]


def number(b):
    return struct.unpack('<d', struct.pack('<q', b))[0]


def trunc(x):
    if math.isnan(x):
        return 0
    if x >= 2**63:
        return 2**63-1
    if x <= -2**63:
        return -2**63
    return int(x)


FUNCTIONS = """
fn chain(a:f64,b:f64,c:f64,n:i64)->f64 {
    var x=a;
    for i in 0..n { x=x*b+c; }
    return x;
}
fn order(a:i64,b:i64,n:i64)->unit {
    var x=f64_from_bits(a);
    var y=f64_from_bits(b);
    var flags=0;
    var w=0;
    for i in 0..n {
        if !(x<y) && (x==y || x!=x) { flags=flags+1; }
        if !(x<=y) { flags=flags+2; }
        if x>=y { flags=flags+4; }
        if x>y { flags=flags+8; }
        if x!=y { flags=flags+16; }
        if i==2 { x=-x; continue; }
        if i==5 { break; }
        let saved=x;
        x=y;
        y=saved;
        w=trunc_i64(x);
    }
    print(flags); print(f64_bits(x)); print(f64_bits(y)); print(w);
}
fn exits(n:i64,v:f64)->f64 {
    var i=0;
    var x=v;
    var y=1.5;
    while (i<n && (x<20.0 || y<3.0)) && !(x>25.0) {
        i=i+1;
        if i==3 { y=-y; continue; }
        if i==8 { return x-y; }
        let t=x*y;
        if x>0.0 { y=to_f64(i)+0.5; }
        else { y=to_f64(i)-0.5; }
        x=t+y;
    }
    return x+y;
}
fn adjust(x:f64,n:i64)->f64 { return (x+to_f64(n))/2.0; }
fn convert(a:i64,n:i64)->unit {
    var p=0.0;
    var q=1.0;
    var word=a;
    for k in 0..n {
        p=adjust(p,k);
        q=sqrt_f64(q*q+p);
        word=f64_bits(f64_from_bits(word));
    }
    print(f64_bits(p)); print(f64_bits(q)); print(word);
}
fn load(n:i64)->f64 {
    vec v:f64;
    vec_push(v,2.5); vec_push(v,-3.25);
    var x=9.0;
    var y=7.0;
    for i in 0..n { x=v[i]; y=y+x; }
    return y+x;
}
fn update(n:i64)->f64 {
    var a=[1.5,2.0,3.0,4.0];
    let y=[-2.0,3.0,-4.0,5.0];
    var x=-0.125;
    for i in 0..n {
        a[i]=a[i]*y[i]+x;
        x=x+a[i];
    }
    return x+a[3];
}
fn guarded(n:i64)->i64 {
    let a=[1.5,2.5,3.5];
    var i=0;
    var acc=0.0;
    while i<n && a[i]>0.0 { acc=acc+a[i]; i=i+1; }
    return f64_bits(acc);
}
fn delta(a:f64,b:f64)->f64 {
    if a<b { return (a+b)*0.125; }
    return (a-b)*0.0625;
}
fn blend(a:f64,b:f64,c:f64,d:f64,e:f64,f:f64,g:f64,k:i64)->f64 {
    let x=(a*c+b*d)-(e*f+g);
    if k<3 { return x*0.125; }
    return x*(-0.125);
}
fn live(seed:i64,n:i64)->f64 {
    var x=to_f64(seed)*0.03125;
    var y=0.25;
    var z=0.5;
    for i in 0..n {
        let next=x*y+blend(x+z,y-x,delta(z,y),x-y,z,y,delta(x,z)+0.125,i);
        y=(y+z)*0.25+delta(x,y);
        z=z*0.5+next;
        x=next;
    }
    return x-y+z;
}
fn stage(a:f64,b:f64,c:f64,d:f64,e:f64,f:f64,g:f64,h:f64,n:i64)->f64 {
    if n==2 { return a+c-e+g; }
    return b+d-f+h;
}
fn many(n:i64)->f64 {
    var x=1.5;
    for i in 0..n {
        x=stage(x-0.25,x+0.125,0.25,x,0.5,0.75,x*0.5,x-0.5,i);
    }
    return x;
}
fn record(x:f64,k:i64)->f64 {
    print(k);
    return x*0.25;
}
fn cond(n:i64)->f64 {
    var i=0;
    var x=1.5;
    var y=0.125;
    while i<n && (x<0.0 || record(x,i)<2.0) {
        i=i+1;
        if i==2 { x= -x; continue; }
        if i==4 { return y; }
        y=y-record(x,i+10);
        x=x+y;
    }
    return x-y;
}
fn effect(x:f64,k:i64)->f64 {
    print(k);
    return (x+to_f64(k))*0.5;
}
fn barrier(n:i64)->f64 {
    var x=0.25;
    var y=-0.5;
    for i in 0..n { x=(y-x)+effect(x,i); y=y+x; }
    return x-y;
}
"""


def delta(a, b):
    return (a+b)*0.125 if a < b else (a-b)*0.0625

def live(seed, n):
    x, y, z = seed*0.03125, 0.25, 0.5
    for i in range(n):
        v = ((x+z)*delta(z, y)+(y-x)*(x-y))-(z*y+(delta(x, z)+0.125))
        nx = x*y+v*(0.125 if i<3 else -0.125)
        y = (y+z)*0.25+delta(x, y)
        z = z*0.5+nx
        x = nx
    return x-y+z


def condition(n, output):
    i, x, y = 0, 1.5, 0.125
    while i < n:
        if not x < 0.0:
            output.append(i)
            if not x*0.25 < 2.0:
                break
        i += 1
        if i == 2:
            x = -x
            continue
        if i == 4:
            return y
        output.append(i+10)
        y -= x*0.25
        x += y
    return x-y


def fixture():
    # The live inputs exceed both the register bank and the fixed frame.
    # Hold simultaneous products through a join before consuming any.
    source = [FUNCTIONS, 'fn pressure(n:i64)->unit {']
    size = 36
    for k in range(size):
        source.append(f'var a{k}=to_f64(n+{k})/8.0;')
    source.append('for i in 0..n {')
    for k in range(10):
        source.append(f'let p{k}=a{k}*a{size-1-k};')
    source.append('if (i&1)==0 { a0=-a0; } else { a1=-a1; }')
    for k in range(10):
        source.append(f'a{size-1-k}=a{k}-p{k};')
    source.append('}')
    source.extend(f'print(f64_bits(a{k}));' for k in range(size))
    source.append('} fn main()->unit {')
    want = []
    edge = [0, -(1 << 63), 1, -((1 << 63)-1), bits(-4.25), bits(2.5),
            bits(2.0**63), bits(-2.0**64), bits(math.inf), bits(-math.inf),
            0x7ff0000000000001, 0x7ff8000000000011]
    for j, a in enumerate(edge):
        for b in [a, edge[(j+1) % len(edge)], bits(-0.0), edge[-1]]:
            for n in [0, 1, 3, 7]:
                x, y = number(a), number(b)
                flags = w = 0
                for i in range(n):
                    flags += int(not (x < y) and (x == y or x != x))
                    flags += 2*int(not (x <= y)) + 4*int(x >= y) + 8*int(x > y) + 16*int(x != y)
                    if i == 2:
                        x = -x
                        continue
                    if i == 5:
                        break
                    x, y = y, x
                    w = trunc(x)
                source.append(f'order({a},{b},{n});')
                want.extend([flags, bits(x), bits(y), w])
    for n in [-2, 0, 1, 2, 3, 5, 8, 13]:
        for start in [-2.25, 0.5, 23.0, 0.0]:
            source.append(f'print(f64_bits(exits({n},{start})));')
            x, y, i = start, 1.5, 0
            while (i < n and (x < 20.0 or y < 3.0)) and not (x > 25.0):
                i += 1
                if i == 3:
                    y = -y
                    continue
                if i == 8:
                    want.append(bits(x-y))
                    break
                t = x*y
                y = i+0.5 if x > 0 else i-0.5
                x = t+y
            else:
                want.append(bits(x+y))
        source.append(f'print(f64_bits(chain(0.125,1.25,-0.5,{n})));')
        source.append(f'convert({edge[-2]},{n});')
        v, p, q = 0.125, 0.0, 1.0
        for i in range(n):
            v = v*1.25-0.5
            p = (p+i)/2
            q = math.sqrt(q*q+p)
        want.extend([bits(v), bits(p), bits(q), edge[-2]])
    for n in [0, 1, 2]:
        source.append(f'print(f64_bits(load({n})));')
        want.append(bits([16.0, 12.0, 3.0][n]))
    for n in [0, 1, 3, 4]:
        source.append(f'print(f64_bits(update({n})));')
        values = [1.5, 2.0, 3.0, 4.0]
        x = -0.125
        for i in range(n):
            values[i] = values[i]*[-2.0, 3.0, -4.0, 5.0][i]+x
            x += values[i]
        want.append(bits(x+values[3]))
    for n in [0, 1, 3]:
        source.append(f'print(guarded({n}));')
        want.append(bits(sum([1.5, 2.5, 3.5][:n])))
    for seed, n in [(8, 0), (-6, 1), (-7, 6), (10, 9)]:
        source.append(f'print(f64_bits(live({seed},{n})));')
        want.append(bits(live(seed, n)))
    for n in [0, 1, 2, 3, 6]:
        source.append(f'print(f64_bits(cond({n}))); print(f64_bits(many({n})));')
        want.append(bits(condition(n, want)))
        x = 1.5
        for i in range(n):
            if i == 2:
                x = (x-0.25)+0.25-0.5+x*0.5
            else:
                x = (x+0.125)+x-0.75+(x-0.5)
        want.append(bits(x))
    for n in [0, 1, 4]:
        source.append(f'pressure({n}); print(f64_bits(barrier({n})));')
        values = [(n+k)/8.0 for k in range(size)]
        for i in range(n):
            terms = [values[k]*values[size-1-k] for k in range(10)]
            values[i % 2] *= -1
            for k in range(10):
                values[size-1-k] = values[k]-terms[k]
        want.extend(map(bits, values))
        x, y = 0.25, -0.5
        for i in range(n):
            want.append(i)
            x = (y-x)+(x+i)*0.5
            y += x
        want.append(bits(x-y))
    source.append('}')
    return '\n'.join(source).encode('ascii'), want


def inspect_image(meta, image):
    functions = {fn['name']: fn['machine'] for fn in meta['functions']}
    for name in ('chain', 'order', 'exits', 'convert', 'load', 'update', 'guarded', 'pressure',
                 'live', 'cond', 'barrier'):
        ir = functions[name]['ir']
        assert ir['scheduledLoops'] == 1, (name, ir)
    assert functions['pressure']['ir']['spillSlots'] > 0, functions['pressure']
    for name in ('live', 'cond', 'barrier'):
        ir = functions[name]['ir']
        assert ir['inlinedCalls'] == 0 and ir['spillSlots'] > 0, (name, ir)
    # Decode the signed backwards edge in the actual arithmetic function.
    # The steady-state chain needs no word/XMM transfers between iterations.
    span = functions['chain']['body']
    body = image[span['start']:span['end']]
    back = []
    for i in range(len(body)-5):
        if body[i:i+2] == b'\x0f\x8c':
            begin = i+6+struct.unpack_from('<i', body, i+2)[0]
            if 0 <= begin < i:
                back.append(body[begin:i])
    assert len(back) == 1, body.hex()
    hot = back[0]
    assert b'\xf2\x0f\x59' in hot and b'\xf2\x0f\x58' in hot, hot.hex()
    for rex in (0x48, 0x49):
        for opcode in (0x6e, 0x7e):
            assert bytes([0x66, rex, 0x0f, opcode]) not in hot, hot.hex()
    return functions['pressure']['ir']['spillSlots'], hot.hex()


def check_traps(compiler, work):
    # The index is evaluated first. The RHS must run before the write
    # bounds check, even if both subscripts are outside the array.
    source = """fn main(index:i64)->i64 {
    var a=[0.0,1.0];
    let b=[2.0,3.0];
    for i in 0..1 {
        a[index]=b[index+1]+1.0;
    }
    return f64_bits(a[0]);
}
"""
    src = work/'bounds.gy'
    src.write_bytes(source.encode())
    exe = work/('bounds'+suffix)
    invoke([compiler, 'dev', 'build', src, '-o', exe], work)
    assert int(invoke([exe, '0'], work).stdout) == bits(4.0)
    row = source.splitlines()[4]
    for arg, column in [(-1, row.index('[')+1), (1, row.rindex('[')+1), (2, row.rindex('[')+1)]:
        err = invoke([exe, str(arg)], work, 2).stderr
        assert err.startswith(f'R007 5:{column} '.encode()), err


def check_gir(compiler, work):
    # The product survives a call that reuses the volatile XMM bank.
    src = work/'live.gir'
    src.write_bytes(b"""gir1
fn 0 i64
bb 0 2 1 i64 2 i64
frombits i64 3 1
frombits i64 4 2
mul f64 5 3 4
call f64 6 1 1 4
sub f64 7 5 6
bits f64 8 7
ret i64 8
end
fn 1 f64
bb 1 1 9 f64
add f64 10 9 9
ret f64 10
end
""")
    exe = work/('live'+suffix)
    invoke([compiler, 'dev', 'build', src, '-o', exe], work)
    ir = json.loads(invoke([compiler, 'inspect', src, '--symbols'], work).stdout)['ir']
    assert ir['calls'] == 1 and ir['spills'] >= 1, ir
    for x, y in [(1.5, -2.25), (-0.0, 1.25), (3.125, 0.25), (10.5, -0.0)]:
        got = int(invoke([exe, str(bits(x)), str(bits(y))], work).stdout)
        assert got == bits(x*y-(y+y)), (x, y, got)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    compiler = parser.parse_args().compiler.resolve()
    program, expected = fixture()
    with TemporaryDirectory(dir=root/'build', prefix='xmm-loop-2-') as tmp:
        work = Path(tmp)
        src, exe = work/'residency.gy', work/('residency'+suffix)
        src.write_bytes(program)
        assert json.loads(invoke([compiler, 'dev', 'check', src, '--json'], work).stdout)['ok']
        invoke([compiler, 'dev', 'build', src, '-o', exe], work)
        commands = {'build': [exe]}
        if win:
            commands['run'] = [compiler, 'dev', 'run', src]
        for name, command in commands.items():
            got = list(map(int, invoke(command, work).stdout.splitlines()))
            assert len(got) == len(expected), (name, len(got), len(expected))
            for index, (actual, want) in enumerate(zip(got, expected)):
                assert actual == want, (name, index, actual, want)
        meta = json.loads(invoke([compiler, 'inspect', src, '--symbols'], work).stdout)
        spills, hot = inspect_image(meta, exe.read_bytes())
        check_traps(compiler, work)
        check_gir(compiler, work)
        print(json.dumps(dict(host=host, passed=len(commands)+2, observations=len(expected),
                              spillSlots=spills, chain=hot)))


if __name__ == '__main__':
    main()
