"""Check scalar binary64 lowering in the executable produced by the native CLI."""
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import json,math,struct,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke

passed=0
def check(ok,detail=''):
    global passed
    assert ok,detail
    passed+=1

def bits(x): return struct.unpack('<q',struct.pack('<d',x))[0]
def real(k): return struct.unpack('<d',struct.pack('<q',k))[0]
def matches(raw,want):
    if isinstance(want,bool): return raw==str(want).lower()
    if math.isnan(want): return math.isnan(real(int(raw)))
    return int(raw)==bits(want)

with TemporaryDirectory(dir=root/'build',prefix='scalar-f64-') as folder:
    work=Path(folder)
    app=work/'source.gy'
    def build(name,source):
        app.write_bytes(source.encode())
        check(json.loads(invoke([cc,'dev','check',app,'--json'],work).stdout)['ok'])
        out=work/(name+suffix)
        invoke([cc,'dev','build',app,'-o',out],work)
        return out

    # Inputs are signed bit patterns. Include a product that would round
    # differently if contracted, cancellation and two orders of addition.
    rng=Random(61384)
    edge=[0,-(1<<63),1,-(1<<63)+1,(1<<52)-1,1<<52,bits(1.0),bits(-2.0),
          bits(1.7976931348623157e308),bits(math.inf),bits(-math.inf),
          0x7ff0000000000001,0x7ff8000000000003]
    rows=[(a,b,edge[(i+j)%len(edge)],a) for i,a in enumerate(edge) for j,b in enumerate(edge)]
    rows.extend([(bits(1.0+2**-27),bits(1.0-2**-27),bits(-1.0),3),
                 (bits(1e30),bits(-1e30),bits(1.0),-(1<<63))])
    rows.extend(tuple(rng.randrange(-(1<<63),1<<63) for _ in range(4)) for _ in range(80))
    source="""fn energy(x:f64,y:f64)->f64 {return x*x+y*y;}
fn difference(x:f64,y:f64,z:f64)->f64 {return energy(x,y)-energy(y,z);}
fn ratio(x:f64,y:f64,z:f64,n:i64)->f64 {return (x*y+z)/(to_f64(n)+0.5);}
fn sample(a:i64,b:i64,c:i64,n:i64)->unit {
    let x=f64_from_bits(a);
    let y=f64_from_bits(b);
    let z=f64_from_bits(c);
    var r=x;
    r=energy(x,y);
    print(f64_bits(r));
    r=ratio(x,y,z,n);
    print(f64_bits(r));
    print(f64_bits(sqrt_f64(x*x+y*y)-(-z)));
    print(f64_bits((x-y)-(z-y)));
    print(f64_bits((x+y)+z));
    print(f64_bits(x+(y+z)));
    print(f64_bits(f64_from_bits(a)+to_f64(n)));
    print(x*x+y*y<=z);
    print(-x==y);
    print(x-y!=z);
    print(f64_bits(difference(x,y,z)));
    print(f64_bits(x+(y+energy(y,z))));
    print(f64_bits(x/x));
    print(f64_bits(x-x));
}
fn main()->unit {"""+''.join('sample('+','.join(map(str,row))+');' for row in rows)+'}'
    exe=build('values',source)
    got=invoke([exe],work).stdout.decode().splitlines()
    width=14
    check(len(got)==width*len(rows),len(got))
    for i,(a,b,c,n) in enumerate(rows):
        x,y,z=map(real,(a,b,c))
        total=x*x+y*y
        expected=[total,(x*y+z)/(float(n)+0.5),math.sqrt(total)-(-z),(x-y)-(z-y),
                  (x+y)+z,x+(y+z),real(a)+float(n),total<=z,-x==y,x-y!=z,
                  total-(y*y+z*z),x+(y+(y*y+z*z)),x/x if x else math.nan,x-x]
        row=got[i*width:(i+1)*width]
        check(all(matches(s,w) for s,w in zip(row,expected)),(i,rows[i],row,expected))
    index=json.loads(invoke([cc,'inspect',app,'--symbols'],work).stdout)
    machine={f['name']:f['machine'] for f in index['functions']}
    # The two calls in difference fit together. In sample the extra x
    # and y leave too few registers, so the call must be lowered alone.
    check(machine['sample']['ir']['inlinedCalls']==3,machine['sample'])
    check(machine['difference']['ir']['inlinedCalls']==2,machine['difference'])
    span=machine['difference']['body']
    body=exe.read_bytes()[span['start']:span['end']]
    check(body.count(bytes.fromhex('66 48 0f 7e c0'))==1,body.hex())
    span=machine['energy']['body']
    body=exe.read_bytes()[span['start']:span['end']]
    # A square reuses its load. Only the final value returns via RAX.
    check(bytes.fromhex('f2 0f 59 c0') in body and body.count(bytes.fromhex('66 48 0f 7e c0'))==1,body.hex())

    # A final f64-to-i64 conversion should consume the result directly.
    # Arithmetic may stay in XMM, but the same saturation and NaN rules
    # must apply to isolated expressions and integer subexpressions.
    limits=[bits(math.ldexp(float(sign),64)) for sign in (-1,1)]
    cases=edge+[x+i for x in limits for i in range(-2,3)]
    cases.extend(bits(x) for x in (-3.99,-2.01,1.999,2.0,3.99))
    cases.extend(rng.randrange(-(1<<63),1<<63) for _ in range(64))
    def trunc(x):
        if math.isnan(x): return 0
        if x >= 1<<63: return (1<<63)-1
        if x <= -(1<<63): return -(1<<63)
        return int(x)
    exe=build('convert',"""fn half(x:f64)->i64 {return trunc_i64(x*0.5);}
fn use_bits(a:i64)->unit {
    let x=f64_from_bits(a);
    print(half(x));
    print(3^trunc_i64((x+x)*0.25));
    print(trunc_i64(-x));
    print(trunc_i64(to_f64(trunc_i64(x*0.5))));
}
fn main()->unit {"""+''.join('use_bits('+str(x)+');' for x in cases)+'}')
    expected=[]
    for a in cases:
        x=real(a)
        y=trunc(x*0.5)
        expected.extend((y,3^trunc((x+x)*0.25),trunc(-x),trunc(float(y))))
    got=list(map(int,invoke([exe],work).stdout.split()))
    check(len(got)==len(expected),len(got))
    for i,(a,e) in enumerate(zip(got,expected)):
        check(a==e,(i,cases[i//4],a,e))
    index=json.loads(invoke([cc,'inspect',app,'--symbols'],work).stdout)
    span=next(t['machine']['body'] for t in index['functions'] if t['name']=='half')
    code=exe.read_bytes()[span['start']:span['end']]
    check(code.count(bytes.fromhex('f2 48 0f 2c c0'))==1,code.hex())
    check(bytes.fromhex('66 48 0f 7e c0') not in code,code.hex())

    # These calls have observable effects, including an unused actual,
    # a user function shadowing a builtin and an untaken short circuit.
    helpers="""fn mark(n:i64)->f64 {print(n);return to_f64(n)+0.0;}
fn keep(x:f64,unused:f64)->f64 {return x+x;}
fn report(x:f64)->f64 {print(trunc_i64(x));return x+1.0;}
fn sqrt_f64(x:f64)->f64 {print(7);return x+3.0;}
"""
    exe=build('effects',helpers+"""fn main()->unit {
        var x=keep(mark(1),mark(2));
        x=keep(keep(x,mark(3)),mark(4));
        print(trunc_i64(x));
        print(false && mark(5)*mark(6)>0.0);
        print(trunc_i64(sqrt_f64(x)+mark(8)));
        print(trunc_i64(report(2.0)+report(3.0)));
    }""")
    check(invoke([exe],work).stdout.splitlines()==b'1 2 3 4 8 false 7 8 19 2 3 7'.split())
    for error,expr in [('R007','a[1]'),('R001','to_f64(3/0)')]:
        exe=build(error,helpers+'fn main()->i64{let a=[0.0];return trunc_i64(keep(2.0,'+expr+'));}')
        p=invoke([exe],work,2)
        check(p.stderr.startswith(error.encode()+b' ') and not p.stdout,p)

    # Exercise register homes, fixed and extended frame homes, then
    # overflow the volatile XMM bank with an ordered right subtree.
    init=''.join(f'var v{i}={i}.0;' for i in range(37))
    update=''.join(f'v{i}=v{i}+0.25;' for i in range(37))
    output=''.join(f'print(f64_bits(v{i}));' for i in range(37))
    expr='-v36'
    expected=-36.25
    for i in reversed(range(10)):
        expr=f'v{i}-({expr})'
        expected=i+0.25-expected
    exe=build('depth','fn main()->unit{'+init+update+output+'print(f64_bits('+expr+'));}')
    check(list(map(int,invoke([exe],work).stdout.split()))==[bits(i+0.25) for i in range(37)]+[bits(expected)])

    # Plans captured before IR exhaustion remain valid. Later instructions
    # use the ordinary path and still diagnose an invalid trailing operand.
    prefix='fn main()->i64{var x=0.0;'+'x=x+0.25;'*1120
    exe=build('truncated',prefix+'return f64_bits(x*x+0.5);}')
    check(int(invoke([exe],work).stdout)==bits(280.0**2+0.5))
    app.write_bytes((prefix+'return f64_bits(x+1);}').encode())
    invalid=work/('invalid'+suffix)
    error=json.loads(invoke([cc,'dev','build',app,'-o',invalid],work,1).stdout)
    check(error['code']=='S305' and not invalid.exists(),error)

print(json.dumps(dict(host=host,passed=passed,scalarSamples=len(rows))))
