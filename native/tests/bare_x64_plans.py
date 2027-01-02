"""Exercise the bare-x64 backend via public builds, snapshots and, optionally, Unicorn.

Only generated programs with bounded accesses to private buffers are executed.
The CPU harness checks the return address, stack and callee-saved registers.
"""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fp_target_isolation import compile_for, execute, word
from variants import cc, invoke, root

TARGET = 'bare-x64'
DATA = bytes((i*151+17) & 255 for i in range(224))


def stream(width, ty, mode):
    # The emulator supplies a pointer 16 bytes into DATA. Use the same
    # buffer with both directions of overlap and non-overlapping copies.
    step = {'forward': 1, 'backward': -1, 'same': 0, 'apart': 12}.get(mode, 0)
    offset = step*width
    if mode == 'fill':
        stmt = 'd[i]=v;'
    elif mode == 'dependent':
        stmt = 'd[i]=i;'
    else:
        stmt = 'd[i]=s[i];'
    src = f'''@unsafe fn main(p:i64,n:i64)->i64 {{
        let d=ptr(*mut {ty},p+({offset}));
        let s=ptr(*{ty},p);
        let v=0-257;
        for i in 0..n {{{stmt}}}
        return n+3;
    }}'''
    vectors = []
    for count in (-(1 << 63), -1, 0, 1, 2, 7, 11):
        data = bytearray(DATA)
        for i in range(count):
            at = 16+i*width
            if mode in ('fill', 'dependent'):
                val = i if mode == 'dependent' else -257
                chunk = (val % (1 << (8*width))).to_bytes(width, 'little')
            else:
                chunk = data[at:at+width]
            data[at+offset:at+offset+width] = chunk
        # A nonpositive range must not dereference even an unmapped address.
        vectors.append((None if count > 0 else 0, count, (count+3, bytes(data))))
    return src, vectors


def arithmetic(bias):
    # Use the same file and cache when editing an eligible leaf. Keep the
    # first argument alive through the nested call and the loop back edge.
    src = f'''fn main(x:i64,n:i64)->i64 {{
        var sum=x;
        var b=n;
        for i in 0..n {{
            if i%3==0 {{b=b+1;}}
            sum=fold(sum,step(x,i),x<<n,b,i,x);
        }}
        return sum;
    }}
    fn step(x:i64,y:i64)->i64 {{let v=x+y;return (v^(v>>17))+{bias};}}
    fn fold(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64)->i64 {{
        return ((a^b)+c)*(d-e)-f;
    }}'''
    vectors = []
    for x in (0, -1, 41, -(1 << 63), (1 << 63)-1):
        for count in (-3, 0, 1, 4, 17, 65):
            total, b = x, count
            for i in range(count):
                if i % 3 == 0:
                    b += 1
                v = word(x+i)
                a = word((v ^ (v >> 17)) + bias)
                total = word(((total ^ a)+(x << (count & 63)))*(b-i)-x)
            vectors.append((x, count, (total, DATA)))
    return src, vectors


def cases():
    for width, ty in ((1, 'u8'), (2, 'u16'), (4, 'u32'), (8, 'i64')):
        for mode in ('same', 'forward', 'backward', 'apart', 'fill', 'dependent'):
            yield ty+'-'+mode, *stream(width, ty, mode)
    for bias in (5, 19):
        yield 'arith-'+str(bias), *arithmetic(bias)
    yield 'zero-trip', '''fn main(x:i64,n:i64)->i64 {
        var t=0;
        for i in 0..n {t=t+x/n+i;}
        return t;
    }''', [(42, n, (sum(42//n+i for i in range(n)), DATA)) for n in (0, 1, 7)]


def verify(compiler, work, emulate):
    cache, src = work/'stream.gic', work/'case.gy'
    rows = {}
    tested = 0
    for label, body, vectors in cases():
        ordinary = compile_for(compiler, work, label, TARGET, [body]).read_bytes()
        src.write_bytes(('// 결\n'+body+'\n').encode())
        for jobs, state in ((2, 'written'), (3, 'hit')):
            out = work/f'{label}-{jobs}.bin'
            cmd = [compiler, 'dev', 'build', '--jobs', str(jobs), src, '-o', out,
                   '--target', TARGET, '--incremental', cache]
            result = json.loads(invoke(cmd, work).stdout)
            assert result['ok'] and result['incremental']['cache'] == state, (label, result)
            assert result['certified'] is False and result['mode'] == 'development'
            assert out.read_bytes() == ordinary, label
        rows[label] = sha256(ordinary).hexdigest()
        if emulate:
            for x, n, expected in vectors:
                got = execute(TARGET, ordinary, x, n, DATA)
                assert got == expected, (label, x, n, got, expected)
                tested += 1
    assert rows['arith-5'] != rows['arith-19']
    prior = cache.read_bytes()
    text = 'fn main(x:i64,n:i64)->i64{return trunc_i64(to_f64(x));}'
    compile_for(compiler, work, 'float', TARGET, [text], 'S362')
    src.write_text(text, encoding='utf8')
    dest = work/'invalid.bin'
    rejected = invoke([compiler, 'dev', 'build', '--jobs', '2', src, '-o', dest,
                       '--target', TARGET, '--incremental', cache], work, 1)
    assert json.loads(rejected.stdout)['code'] == 'S362' and not dest.exists()
    assert cache.read_bytes() == prior
    return dict(programs=len(rows), cachePairs=2*len(rows), executed=tested, images=rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--unicorn-dir', type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error('verification requires assertions')
    if args.unicorn_dir:
        sys.path.insert(0, str(args.unicorn_dir.resolve(strict=True)))
    with TemporaryDirectory(dir=root/'build', prefix='bare-plans-') as directory:
        report = verify(args.compiler.resolve(strict=True), Path(directory), bool(args.unicorn_dir))
    print(json.dumps(report))
