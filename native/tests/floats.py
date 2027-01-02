"""Native binary64 regression tests against the host's IEEE operations and repr."""
from decimal import Decimal,localcontext
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import json,math,struct,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,suffix,invoke,host
seed=162662
rng=Random(seed)
count=0
def check(ok,detail=''):
    global count
    assert ok,detail
    count+=1
def signed(x): return (x+(1<<63))%(1<<64)-(1<<63)
def bits(x): return struct.unpack('<q',struct.pack('<d',x))[0]
def value(k): return struct.unpack('<d',struct.pack('<q',signed(k)))[0]
def spell(x):
    text=repr(x)
    if 'e' in text:
        mantissa,power=text.split('e')
        return mantissa+'e'+str(int(power))
    return text

with TemporaryDirectory(dir=root/'build',prefix='float-') as tmp:
    work=Path(tmp)
    app=work/'main.gy'
    lib=root/'stdlib/real.gy'
    serial=0
    def build(source,extra=(),target=''):
        global serial
        app.write_bytes(source.encode())
        serial+=1
        out=work/(str(serial)+suffix)
        command=[cc,'dev','build-many','-o',out,app,*extra]
        if target: command+=['--target',target]
        invoke(command,work)
        return out
    def actual(exe):
        return invoke([exe],work).stdout.decode('utf8').splitlines()
    def compare(exe,expected,label):
        got=actual(exe)
        check(len(got)==len(expected),(label,len(got),len(expected),got[:4]))
        mismatch=next(((i,a,b) for i,(a,b) in enumerate(zip(got,expected)) if a!=b),None)
        check(mismatch is None,(label,mismatch))
    def reject(source,code,span=None):
        app.write_bytes(source.encode())
        p=invoke([cc,'dev','check',app,'--json'],work,1)
        d=json.loads(p.stdout)
        check(d['code']==code,d)
        if span:
            r=d['span']
            check(app.read_bytes()[r['start']:r['end']]==span.encode(),(d,span))
        return d

    # Includes exact halfway values just below and above the zero, min
    # normal, and integer precision boundaries. Fractions past 780 digits
    # force the sticky-bit path. Compare raw bits including negative zero.
    decimals=['0.0','-0.0','1.50','1E+3','0.1','-1.2E-98','9007199254740993.0',
              '1.7976931348623157e308','1.7976931348623158e308','4.94e-324',
              '2.2250738585072014e-308','2.2250738585072011e-308','123e-9999999999999',
              '-0e9999999999999','0.'+'0'*1800+'1e1801','9'+'0'*1800+'e-1800']
    with localcontext() as ctx:
        ctx.prec=3000
        eps=Decimal('1e-1200')
        for k in [0,1,2,(1<<52)-1,1<<52,bits(1.0),bits(1.0)+1,bits(1e-170),bits(1e23)]:
            halfway=(Decimal.from_float(value(k))+Decimal.from_float(value(k+1)))/2
            decimals.extend(format(halfway+v,'f') for v in (-eps,Decimal(0),eps))
    for i in range(420):
        x=value(rng.getrandbits(64))
        if math.isfinite(x): decimals.append(repr(x))
        if i%3==0:
            sig=''.join(str(rng.randrange(10)) for _ in range(1+rng.randrange(120)))
            decimals.append(sig+'e'+str(rng.randint(-330,306)-len(sig)))
    decimals=[s+'.0' if s.isdigit() else s for s in decimals]
    for start in range(0,len(decimals),90):
        chunk=decimals[start:start+90]
        source='fn main()->unit{'+''.join('print(f64_bits('+v+'));' for v in chunk)+'}'
        compare(build(source),[str(bits(float(v))) for v in chunk],('decimal',start))

    for token in ['1e309','-1.7976931348623159e308','1e-','1.','1.2.3','.5','1.1e+bad']:
        d=reject('// 한글\nfn main()->i64{return trunc_i64('+token+');}','S110',token.lstrip('-'))
        check('f64' in d.get('hint',''),d)
    for bad in ['1.0 % 2.0','1.0 & 1','1.0 << 2','1.0 ^ 3','~1.5','!1.5','1.0+1','true==2.0',
                'to_f64(2.5)','trunc_i64(2)','sqrt_f64(false)','f64_bits(0)','f64_from_bits(0.0)']:
        reject('fn main()->i64{let x='+bad+';return 0;}','S305')
    for body in ['var a=1.0;a=a%0.0','var a=1.0;a=a+1','let b:i64=1.0','let b:f64=1',
                 'vec v:f64; vec_push(v,1)','map m:str,f64; m["x"]=m["x"]+1']:
        reject('fn main()->i64{'+body+';return 0;}','S305')
    reject('fn main()->f64 { return 1.0; }','S308','main')
    reject('fn main()->unit{print(1.0);}','S341','1.0')
    reject('fn main()->i64 { return trunc_i64(); }','S307')
    reject('fn main()->i64 { return trunc_i64(1.0,2.0); }','S307')
    reject('struct f64{x:i64} fn main()->i64 { return 2; }','S328')
    d=reject('fn main()->i64{let price=1.0; let pricy=1; return trunc_i64(pricx+1.0);}','S303','pricx')
    check([(r['name'],r['compatible']) for r in d['suggestions']]==[('price',True),('pricy',False)],d)

    typed="""const RATE=-1.25;
struct Vec2{x:f64,y:f64}
fn scale(a:f64)->f64 {return RATE*a;}
fn sum(a:f64,b:f64,c:f64,d:f64,e:f64,f:f64,g:f64,h:f64)->f64 { return a+b+c+d+e+f+g+h; }
fn fold(n:i64,x:f64)->f64{if n==0{return x;}return fold(n-1,x+0.5);}
fn main()->unit{
    var a=[Vec2(1.0,2.0);2];
    a[0].x=a[0].x*scale(2.0);
    a[1].y=a[1].y-0.5;
    let old=a;
    a[0].x=a[0].x+1.0;
    vec v:f64;
    vec_push(v,old[0].x);
    v[0]=v[0]/-2.0;
    map totals:str,f64;
    let index = "결";totals[index]=map_get_or(totals,index,0.0)+a[1].y;
    print(f64_bits(v[0]));
    print(f64_bits(totals["결"]));
    let z=sum(1.0,2.0,3.0,4.0,5.0,6.0,7.0,fold(16,0.0));
    print(trunc_i64(z));
    print(f64_bits(-(-0.0)));
    print(f64_bits(-0.0));
    var t=1.5;
    for i in 0..100 { t=t+to_f64(i); }
    print(f64_bits(t));
}"""
    exe=build(typed)
    compare(exe,list(map(str,[bits(1.25),bits(1.5),36,0,-(1<<63),bits(4951.5)])),'ABI')
    info=json.loads(invoke([cc,'inspect',app,'--symbols'],work).stdout)
    check(info['structs'][0]['fields'][0]['type']=='f64',info['structs'])
    check(next(f for f in info['functions'] if f['name']=='sum')['result']=='f64')
    for target in ('linux-x64','windows-x64'):
        first=build(typed,target=target).read_bytes()
        second=build(typed,target=target).read_bytes()
        check(first==second,target)
        for opcode in ('58','5c','59','5e'):
            check(bytes.fromhex('f2 0f '+opcode+' c1') in first,(target,opcode))

    values=[0,-(1<<63),1,2,(1<<52)-1,1<<52,bits(-1.0),bits(1.0),bits(0.1),bits(-0.1),
            bits(float('inf')),bits(float('-inf')),bits(float('nan')),0x7ff0000000000001,
            bits(1.7976931348623157e308),bits(-1.7976931348623157e308),bits(float(1<<63)),
            bits(float(-(1<<63))),bits(float((1<<63)-1024)),bits(-42.875)]
    pairs=[(a,b) for a in values for b in values]
    pairs.extend((signed(rng.getrandbits(64)),signed(rng.getrandbits(64))) for _ in range(1400))
    logic="""fn pair(a:i64,b:i64)->unit{
        let x=f64_from_bits(a);
        let y=f64_from_bits(b);
        print(f64_bits(x));
        print(f64_bits(to_f64(a)));
        print(trunc_i64(x));
        print(x==y); print(x!=y); print(x<y); print(x<=y); print(x>y); print(x>=y);
        print(f64_bits(x+y));print(f64_bits(x-y));print(f64_bits(x*y));print(f64_bits(x/y));
        print(f64_bits(sqrt_f64(x)));
    }"""
    for start in range(0,len(pairs),256):
        chunk=pairs[start:start+256]
        exe=build(logic+'fn main()->unit{'+''.join(f'pair({a},{b});' for a,b in chunk)+'}')
        got=actual(exe)
        check(len(got)==14*len(chunk),len(got))
        for i,(a,b) in enumerate(chunk):
            x,y=value(a),value(b)
            cut=0 if math.isnan(x) else int(min((1<<63)-1,max(-(1<<63),x)))
            prefix=[str(a),str(bits(float(a))),str(cut)]+[str(r).lower() for r in
                    (x==y,x!=y,x<y,x<=y,x>y,x>=y)]
            row=got[14*i:14*i+14]
            assert row[:9]==prefix,(x,y,row,prefix)
            if y==0:
                div=math.nan if math.isnan(x) or x==0 else math.copysign(math.inf,-1 if (a^b)<0 else 1)
            else: div=x/y
            expected=[x+y,x-y,x*y,div,math.sqrt(x) if x>=0 else math.nan]
            for raw,want in zip(row[9:],expected):
                assert (math.isnan(value(int(raw))) if math.isnan(want) else int(raw)==bits(want)),(x,y,raw,want)
        check(True)
    sample=list(values)
    for k in range(-1074,1024,7):
        t=bits(math.ldexp(1.0,k))
        sample.extend((t-1,t,t+1))
    for k in range(-323,309,3):
        t=bits(float('1e'+str(k)))
        sample.extend((t-1,t,t+1))
    sample.extend(signed(rng.getrandbits(64)) for _ in range(3000))
    # Multiple calls share the same executable and therefore reuse cursors.
    for start in range(0,len(sample),500):
        chunk=sample[start:start+500]
        data='['+','.join(map(str,chunk))+']'
        src='import real; fn main()->unit{let xs='+data+';for i in 0..array_len(xs){print(real.text(f64_from_bits(xs[i])));}}'
        compare(build(src,[lib]),[spell(value(k)) for k in chunk],('format',start))

print(json.dumps(dict(host=host,passed=count,decimalLiterals=len(decimals),arithmeticPairs=len(pairs),
                      formattingCases=len(sample),seed=seed)))
