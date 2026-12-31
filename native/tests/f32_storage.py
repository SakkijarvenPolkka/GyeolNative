"""Packed f32 arrays, views, bounds, ownership and cross-target metadata."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, ModuleBuilder

passed = 0
def check(ok, why):
    global passed
    assert ok, why
    passed += 1


def inspect(work, target):
    data = invoke([cc,'inspect',work/'unit.gy','--target',target,'--symbols'],work).stdout
    return {r['name']: r for r in json.loads(data)['functions']}


def arrays(build,work):
    for n in (0,1,2,3,4,5,7,8,9,31,32,33,1023,1024,2047,2048):
        text = f"""
fn make32()->[f32;{n}]{{return [f32_from_bits(0x80000000);{n}];}}
fn make64()->[f64;{n}]{{return [-0.0;{n}];}}
fn main(i:i64)->i64{{
    var a=make32();
    assert(array_len(a)=={n});
    for j in 0..array_len(a) {{
        assert(f32_bits(a[j])==0x80000000);
        a[j]=f32_from_bits(0x7f800001+j);
    }}
    for j in 0..array_len(a) {{assert(f32_bits(a[j])==0x7f800001+j);}}
    if i=={n} {{return f32_bits(array_sum(make32()));}}
    return f32_bits(a[i]);
}}"""
        for target in ('windows-x64','linux-x64'):
            out = build(text,target=target)
            desc = inspect(work,target)
            for ty,words in [('32',1+(n+1)//2),('64',1+n)]:
                f = desc['make'+ty]
                check((f['result'],f['machine']['reservedWords']) == (f'[f{ty};{n}]',words), f)
            if target != host:
                continue
            for i in {-1,0,n-1,n,n+1,2**63-1}:
                if 0 <= i <= n:
                    got = int(invoke([out,str(i)],work).stdout)
                    check(got == (0 if i == n else 0x7f800001+i), (n,i,got))
                else:
                    err = invoke([out,str(i)],work,2)
                    check(err.stderr.startswith(b'R007 ') and not err.stdout, (n,i,err))

    values = """fn rotate(a:[f32;5],n:i64)->[f32;5]{
    if n==0 {return array_replace(a,4,-a[0]);}
    var b=a; b[4]=f32_from_bits(7);
    return rotate(b,n-1);
}
fn edit(a:[]mut f32)->f32 {a[1]=to_f32(42);return -a[2];}
fn frozen(a:[f32;5],s:[]mut f32)->f32 {s[2]=-s[0];return a[2];}
fn read(a:[]f32)->f32 {return a[1];}
fn main()->unit{
    let z=f32_from_bits(0x80000000);
    let nan=f32_from_bits(0x7fa12345);
    var a=[z,nan,to_f32(3),to_f32(4),to_f32(5)];
    let copy=a;
    let w=a[..][1..5];
    assert(f32_bits(read(w))==f32_bits(to_f32(3)));
    assert(f32_bits(frozen(a,a[..]))==f32_bits(to_f32(3)));
    assert(f32_bits(a[2])==0);
    a=array_replace(a,3,edit(w));
    assert(f32_bits(w[1])==0);
    assert(f32_bits(a[3])==f32_bits(to_f32(-4)));
    assert(f32_bits(a[1])==0x7fa12345);
    assert(f32_bits(copy[2])==f32_bits(to_f32(3)));
    assert(array_find(a,to_f32(0))==0);
    assert(array_find(a,nan)==-1 && !array_contains(a,nan));
    assert(array_find(a,to_f32(5))==4 && array_contains(a,z));
    assert(array_len(w[4..])==0 && array_len([to_f32(7);0])==0);
    assert(f32_bits(rotate(copy,5)[4])==0);
    let v=to_f32(16777216);
    assert(f32_bits(array_sum([v,to_f32(1),-v]))==0);
    vec rows:[f32;5];vec_push(rows,a);a[1]=to_f32(33);
    let before=rows[0];rows[0]=copy;
    map table:i64,[f32;5];table[1]=before;
    assert(f32_bits(table[1][1])==0x7fa12345);
    assert(trunc_i64(vec_pop(rows)[2])==3);
    assert(trunc_i64(table[1][3])==-4);
    print(f32_bits(before[0]));
}"""
    for target in ('linux-x64','windows-x64'):
        out = build(values,target=target)
        desc = inspect(work,target)
        for fn,ty in [('rotate','[f32;5]'),('edit','[]mut f32'),('read','[]f32')]:
            check(desc[fn]['parameters'][0]['type']==ty, desc[fn])
        if target==host:
            check(int(invoke([out],work).stdout)==1<<31, 'copy')

    for body,code in [
        ('let x:[f32;0]=[];', 'S305'),
        ('let x=[to_f32(0);2049];','S409'),
        ('let x=[to_f32(0),1.0];','S305'),
        ('let x=[to_f32(0)];let s=x[..];s[0]=to_f32(1);','S304'),
        ('var x=[to_f32(0)];let s:[]mut f64=x[..];','S305'),
        ('var x=[to_f32(0)];let s:[]f32=x[..];s[0]=to_f32(1);','S304'),
        ('var x=[to_f32(0)];x[0]=1.0;','S305'),
        ('var x=[to_f32(0)];let y=array_replace(x,0,1);','S305'),
    ]:
        build('fn main()->unit{'+body+'}',err=code)
    for expr,code in [
        ('array_sum([to_f32(1/k);0])','R001'),
        ('a[0..0][0]','R007'),
        ('a[1..0][0]','R007'),
        ('a[0..2][0]','R007'),
        ('array_replace(a,2,to_f32(1/k))[0]','R001'),
        ('array_replace(a,k-1,to_f32(k))[0]','R007'),
    ]:
        out = build('fn main(k:i64)->i64{var a=[to_f32(0)];return f32_bits('+expr+');}')
        err = invoke([out,'0'],work,2)
        check(err.stderr.startswith(code.encode()+b' ') and not err.stdout,(expr,err))


def vectors(build,work):
    text = """struct Pair{x:f32,y:f64}
struct Batch{values:vec[f32],rows:vec[Pair],idx:i64}
fn append(v:mut vec[f32],a:i64,n:i64)->unit{
    for i in a..n {vec_push(v,f32_from_bits(0x7fa00001+i));}
}
fn make(n:i64)->vec[f32]{vec v:f32;append(v,0,n);return v;}
fn load(v:vec[f32],k:i64)->f32{return v[k];}
fn grow(v:mut vec[f32])->f32{
    let z=to_f32(-0.0);
    for i in 0..73 {vec_push(v,z);}
    return f32_from_bits(0xffd12345);
}
fn main(n:i64)->unit{
    var v=make(n);
    for i in 0..n {
        assert(f32_bits(load(v,i))==0x7fa00001+i);
        v[i]=to_f32(i);
    }
    for i in 0..n {assert(trunc_i64(vec_pop(v))==n-1-i);}
    vec_clear(v);
    vec_push(v,to_f32(12));
    v[0]=grow(v);
    assert(vec_len(v)==74 && f32_bits(v[0])==0xffd12345);
    assert(f32_bits(v[73])==0x80000000);
    vec_clear(v);
    let z=f32_from_bits(0xff800003);
    let pi=3.125;
    vec w:f64;vec k:i64;
    for i in 0..n {vec_push(v,z);vec_push(w,pi);vec_push(k,42);}
    for i in 0..n {assert(f32_bits(v[i])==0xff800003&&w[i]==pi&&k[i]==42);}
    vec rows:Pair;
    vec_push(rows,Pair(z,pi));
    var b=Batch(v,rows,2);
    vec_push(b.values,to_f32(-8));
    b.rows[0].x=b.values[n];
    b.values[n]=-b.rows[0].x;
    assert(b.rows[0].y==pi && b.idx==2);
    print(trunc_i64(vec_pop(b.values)));
    map m:str,f32;
    m["x"]=z;
    print(f32_bits(map_get_or(m,"x",to_f32(1))));
    print(vec_len(b.values));
}"""
    sizes = (0,1,2,3,7,8,9,15,16,17,31,32,33,1023,1024,1025,65537)
    for target in ('linux-x64','windows-x64'):
        out = build(text,target=target)
        if target==host:
            for n in sizes:
                p = invoke([out,str(n)],work)
                check(list(map(int,p.stdout.splitlines())) == [8,0xff800003,n], (n,p))
    for expr in ('v[-1]', 'v[0]', 'vec_pop(v)'):
        out = build('fn main()->i64{vec v:f32;return f32_bits('+expr+');}')
        err = invoke([out],work,2)
        check(err.stderr.startswith(b'R007 ') and not err.stdout, (expr,err))
    for body,code in [
        ('vec_push(v,1.0);','S305'),
        ('v[0]=1;','S305'),
        ('let x:f64=v[0];','S305'),
        ('other(v);','S334'),
        ('both(v,v);','S334'),
    ]:
        build('fn other(x:vec[f64])->unit{} fn both(x:mut vec[f32],y:vec[f32])->unit{}'
              'fn main()->unit{vec v:f32;'+body+'}',err=code)
    for index,value,code in [('0','drop(v)','R007'),('1','to_f32(10/i)','R001')]:
        text = ('fn drop(v:mut vec[f32])->f32{vec_clear(v);return to_f32(0);}'
                'fn main(i:i64)->unit{vec v:f32;vec_push(v,to_f32(2));v['+index+']='+value+';}')
        err = invoke([build(text),'0'],work,2)
        check(err.stderr.startswith(code.encode()+b' ') and not err.stdout,(code,err))


def mixed_growth(build,work):
    # A nested argument grows the same projected owner before the outer
    # push. Unequal initial lengths force alternating refill boundaries.
    text = """struct Trio{a:vec[f32],b:vec[f32],c:vec[f64]}
fn extend(a:mut vec[f32],n:i64)->f32{
    for i in 0..n {vec_push(a,f32_from_bits(0x7f800001+i));}
    return f32_from_bits(0x80000000);
}
fn fill(a:mut vec[f32],b:mut vec[f32],c:mut vec[f64],n:i64)->unit{
    let z=f32_from_bits(0xff800003);
    let s=f32_from_bits(1);
    let q=f64_from_bits(-1);
    for i in 0..n {vec_push(a,z);vec_push(b,s);vec_push(c,q);}
}
fn main(n:i64)->i64{
    vec a:f32;vec b:f32;vec c:f64;
    let x=to_f32(4);
    for j in 0..(n/2) {vec_push(b,x);}
    vec_push(c,0.0);
    var t=Trio(a,b,c);
    vec_push(t.a,extend(t.a,n));
    let k=n+3;
    fill(t.a,t.b,t.c,k);
    for j in 0..k {
        assert(f32_bits(vec_pop(t.a))==0xff800003);
        assert(f32_bits(vec_pop(t.b))==1);
        assert(f64_bits(vec_pop(t.c))==-1);
    }
    assert(f32_bits(vec_pop(t.a))==0x80000000);
    for j in 0..n {assert(f32_bits(t.a[j])==0x7f800001+j);}
    for j in 0..(n/2) {assert(t.b[j]==x);}
    assert(vec_len(t.c)==1 && f64_bits(t.c[0])==0);
    vec_clear(t.a);
    fill(t.a,t.b,t.c,k);
    return vec_len(t.a)+vec_len(t.b)+vec_len(t.c);
}"""
    for target in ('linux-x64','windows-x64'):
        out = build(text,target=target)
        if target == host:
            for n in (0,1,7,8,9,15,16,17,31,32,33,63,64,65,1023,1024,1025,65535,65536,65537):
                count = int(invoke([out,str(n)],work).stdout)
                check(count==3*(n+3)+n//2+1, (n,count))


def main():
    if not __debug__:
        raise SystemExit('Run with Python assertions enabled')
    with TemporaryDirectory(dir=root/'build',prefix='single-') as tmp:
        work = Path(tmp)
        build = ModuleBuilder(work,check)
        arrays(build,work)
        vectors(build,work)
        mixed_growth(build,work)
        print(json.dumps(dict(host=host,passed=passed,builds=build.serial)))


if __name__=='__main__':
    main()
