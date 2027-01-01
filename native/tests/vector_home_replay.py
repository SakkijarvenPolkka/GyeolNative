"""Compare owner evaluation and home placement in two native compilers.

Run python3 -IBS tests/vector_home_replay.py BEFORE AFTER.
Both executables must run on the host. No external packages are required.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import random
import subprocess
import sys

def invoke(cmd, cwd, code=0):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=30)
    assert p.returncode == code, (cmd, code, p.returncode, p.stdout[:512], p.stderr[:512])
    return p.stdout, p.stderr


def build(compiler, folder, label, text, split):
    dst = folder / (label + ('.exe' if sys.platform=='win32' else ''))
    name = folder / 'main.gy'
    if split:
        funcs, main = text.split('fn main(')
        other = folder / 'lib.gy'
        other.write_text(funcs)
        name.write_text('fn main(' + main)
        args = ['build-many', '-o', dst, other, name]
    else:
        name.write_text(text)
        args = ['build', name, '-o', dst]
    assert json.loads(invoke([compiler, *args], folder)[0]) == {'ok': True}
    return dst


def check(compilers, text, cases):
    successes = traps = 0
    for split in (False, True):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            apps = [build(cc, folder, str(i), text, split) for i, cc in enumerate(compilers)]
            for args, expected in cases:
                out = [invoke([exe, *map(str, args)], folder, 2 if expected is None else 0) for exe in apps]
                assert out[0] == out[1], (args, out)
                if expected is None:
                    assert out[0][1].startswith(b'R007 '), (args, out)
                    traps += 1
                else:
                    assert not out[0][1] and list(map(int, out[0][0].split())) == expected, (args, out, expected)
                    successes += 1
    return successes, traps


def nested():
    # Push followed by another push reading its receiver. Nested growth
    # crosses allocator boundaries, and a clear may change the length.
    text = '''
fn grow(v:mut vec[i64],n:i64)->i64 {
    let t=vec_len(v);
    for i in 0..n {vec_push(v,3*i+1);}
    return t+vec_len(v);
}
fn reset(v:mut vec[i64],n:i64)->i64 {
    vec_clear(v);
    if n>0 {vec_push(v,n);}
    return n+17;
}
fn main(n:i64,flag:i64)->unit {
    vec v:i64;
    vec_push(v,33);
    vec_push(v,grow(v,n));
    vec_push(v,vec_pop(v)+vec_len(v));
    print(vec_len(v));
    print(vec_pop(v));
    if flag==1 {vec_push(v,reset(v,n));}
    if flag==2 {vec_clear(v);}
    print(vec_len(v));
    print(vec_pop(v));
}'''
    cases=[]
    for n in (0,1,2,6,7,8,15,16,31,32,127,128,511,512,4095):
        cases.append(([n,0],[n+2,2*n+3,n+1,3*n-2 if n else 33]))
        cases.append(([n,1],[n+2,2*n+3,int(n>0)+1,n+17]))
        cases.append(([n,2],None))
    return text, cases


def packed():
    text = '''
struct Data{flags:vec[bool],values:vec[f32],weights:vec[f64]}
fn newData()->Data {vec b:bool; vec a:f32; vec c:f64;return Data(b,a,c);}
fn main(n:i64,which:i64)->unit {
    var d=newData();
    for i in 0..n {
        vec_push(d.flags,(i&1)==0);
        vec_push(d.values,f32_from_bits(0x3e000001+7*i));
        vec_push(d.weights,f64_from_bits(0x3ff0000000000001+i));
    }
    if which==1 {print(f32_bits(vec_pop(d.values)));}
    if which==2 {print(f64_bits(vec_pop(d.weights)));}
    if which==3 {if vec_pop(d.flags) {print(1);}else{print(0);}}
    print(vec_len(d.flags));print(vec_len(d.values));print(vec_len(d.weights));
}'''
    cases=[]
    for n in (0,1,2,7,8,9,15,16,17,31,32,33,63,64,65,511):
        for k,answer in enumerate((0x3e000001+7*(n-1),0x3ff0000000000001+n-1,n%2),1):
            vals=[n,n,n]
            vals[k%3]-=1
            cases.append(([n,k], [answer,*vals] if n else None))
    return text, cases


def pressure(count):
    # All entry words are needed after multiple loops, including parameters
    # passed in the private call area and force-spilled local indices.
    rng=random.Random(count+781)
    slots=rng.sample(range(1,1000),count)
    names=['word'+str(i) for i in rng.sample(range(10000),count)]
    params=','.join(n+':i64' for n in names)
    init=','.join(map(str,slots))
    text = '''fn alter(v:mut vec[i64],n:i64)->i64 {
    if n<0 {vec_clear(v);}else{for j in 0..n {vec_push(v,j);}}
    return 137;
}
fn run('''+params+''',idx:i64,steps:i64)->i64 {
    vec v:i64;var data=[0;51];
    for j in 0..51 {vec_push(v,j);data[j]=j;}
    var total=0;
    for t in 0..5 {
        v[idx]=alter(v,steps);
        data[idx]=v[idx]+t;
        total=total+data[idx]+vec_len(v);
    }
    return total+''' + '+'.join(name+'*'+str(i+1) for i,name in enumerate(names))+''';
}
fn main(k:i64,n:i64)->i64{return run('''+init+''',k,n);}'''
    base=sum((i+1)*x for i,x in enumerate(slots))
    cases=[]
    for k in (-1,0,15,50,51,53,2**63-1,-2**63):
        for n in (-1,0,1,9,31,101):
            cases.append(([k,n], [base+5*(137+51)+10+15*n] if n>=0 and 0<=k<51 else None))
    return text,cases


if __name__=='__main__':
    assert len(sys.argv)==3, __doc__
    compilers=[Path(s).resolve() for s in sys.argv[1:]]
    totals=[0,0]
    for src,cases in (nested(),packed(),pressure(2),pressure(6),pressure(7),pressure(14),pressure(36)):
        got=check(compilers,src,cases)
        totals=[a+b for a,b in zip(totals,got)]
    print(json.dumps(dict(verified=totals[0],identical_traps=totals[1],pairs=sum(totals))))
