"""Counted word pushes, host execution and fallback diagnostics."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, root, host, invoke, suffix

compiler = Path(sys.argv[1]).resolve(strict=True) if len(sys.argv) > 1 else cc
checked = 0
serial = 0


def check(value, detail):
    global checked
    assert value, detail
    checked += 1


def build(text, scheduled):
    global serial
    serial += 1
    src = work/f'p{serial}.gy'
    src.write_bytes(text.encode())
    info = json.loads(invoke([compiler, 'inspect', src, '--symbols'], work).stdout)
    methods = {row['name']: row['machine']['ir'] for row in info['functions']}
    for name, count in scheduled.items():
        check(methods[name]['scheduledLoops'] == count, (name, methods[name]))
    exe = src.with_suffix(suffix)
    invoke([compiler, 'build', src, '-o', exe], work)
    return exe


def expect(exe, args, values):
    result = invoke([exe, *map(str, args)], work)
    lines = list(map(int, result.stdout.splitlines()))
    check(lines == values, (args, lines, values))


with TemporaryDirectory(dir=root/'build', prefix='vector-fill-') as folder:
    work = Path(folder)
    # All positions of the input, counter, descriptor and limit can occupy
    # nonvolatile homes. Reuse cleared memory and check every appended word.
    fill = build("""fn append_words(v:mut vec[i64],lo:i64,x:i64,hi:i64)->unit {
    for j in lo..hi {vec_push(v,x);}
}
fn main(lo:i64,hi:i64,x:i64)->unit {
    vec v:i64;
    vec_push(v,17);
    append_words(v,lo,x,hi);
    assert(v[0]==17);
    print(vec_len(v));
    for i in 1..vec_len(v) {assert(v[i]==x);}
    vec_clear(v);
    append_words(v,lo,0-x,hi);
    for i in 0..vec_len(v) {assert(v[i]==0-x);}
    print(vec_len(v));
}""", {'append_words': 1})
    lo64, hi64 = -(1 << 63), (1 << 63)-1
    for lo, hi in [(hi64, lo64), (lo64, lo64), (hi64-12, hi64), (lo64, lo64+33)]:
        size = max(hi-lo, 0)
        expect(fill, [lo, hi, lo64], [size+1, size])
    sizes = [0, 1, 2, 6, 7, 8, 9, 15, 16, 17, 31, 32, 33, 255, 256, 257, 65537, 160801]
    for size in sizes:
        expect(fill, [-7, size-7, hi64-size], [size+1, size])

    # One range, four distinct initial capacities. RDI holds the first
    # descriptor. Raw f64 bits include negative zero and a NaN payload.
    mixed = build("""fn main(n:i64,raw:i64)->unit {
    vec a:i64; vec b:bool; vec c:f64; vec d:i64;
    vec_push(a,41);
    for j in 0..12 {vec_push(b,false);}
    for j in 0..33 {vec_push(d,j);}
    let real=f64_from_bits(raw);
    let word=raw^n;
    for j in 0..n {
        vec_push(a,-1); vec_push(b,true); vec_push(c,real); vec_push(d,word);
    }
    assert(a[0]==41 && !b[11] && d[32]==32);
    for j in 0..n {
        assert(a[j+1]==-1 && b[j+12]);
        assert(f64_bits(c[j])==raw && d[j+33]==word);
    }
    print(vec_len(a)); print(vec_len(b)); print(vec_len(c)); print(vec_len(d));
}""", {'main': 2})
    for i, size in enumerate(sizes):
        expect(mixed, [size, (lo64, 0x7ff8000000000042, 0, -77)[i%4]],
               [size+1, size+12, size, size+33])

    # Evaluate both bounds once and observe the order. Preserve the
    # counter's register home when the argument vectors already contain data.
    bounds = build("""fn bound(log:mut vec[i64],v:i64)->i64 {vec_push(log,v);return v;}
fn main(n:i64)->unit {
    vec v:i64;
    for j in bound(v,-3)..bound(v,n) {vec_push(v,71);}
    print(v[0]);print(v[1]);print(vec_len(v));
    for j in 2..vec_len(v) {assert(v[j]==71);}
}""", {})
    for end in (-5, -3, -2, 5, 8190):
        expect(bounds, [end], [-3, end, 2+max(0, end+3)])

    effects = build("""fn step(v:mut vec[i64],x:i64)->unit {
    for j in 0..x {vec_push(v,j);}
    for j in 0..x {vec_push(v,vec_len(v));}
    for j in 0..x {vec_push(v,11);vec_push(v,-11);}
    for j in 0..x {if j==3 {break;}vec_push(v,7);}
}
fn main(n:i64)->unit {
    vec v:i64; step(v,n);
    print(vec_len(v));
    for i in 0..vec_len(v) {print(v[i]);}
}""", {'step': 0})
    for size in (0, 1, 2, 3, 4, 15, 33):
        words = list(range(2*size)) + [11, -11]*size + [7]*min(size, 3)
        expect(effects, [size], [len(words), *words])

    # An edit can change a saved literal or make a former invariant depend
    # on the induction variable. Compare the actual clean and cached images.
    edit = work/'edit.gy'
    template = """fn main(n:i64)->i64 {
    vec v:i64;
    for j in 0..n {vec_push(v,WORD);}
    return v[n-1];
}"""
    for i, (word, value) in enumerate([('33', 33), ('-9', -9), ('j', 4096), ('n', 4097)]):
        edit.write_bytes(template.replace('WORD', word).encode())
        clean = work/(f'clean{i}'+suffix)
        invoke([compiler, 'build', edit, '-o', clean], work)
        for jobs in (1, 4):
            cached = work/(f'cached{i}-{jobs}'+suffix)
            invoke([compiler, 'build', '--jobs', str(jobs), edit, '-o', cached,
                    '--incremental', work/'state'], work)
            check(cached.read_bytes() == clean.read_bytes(), (word, jobs))
        expect(clean, [4097], [value])

    # A later trapping push must not be hoisted ahead of the previous one.
    source = """fn main(n:i64)->unit {
    vec v:i64;
    for i in 0..n {
        vec_push(v,5);
        print(vec_len(v));
        vec_push(v,19/(i-2));
    }
}"""
    trap = build(source, {'main': 0})
    expect(trap, [0], [])
    expect(trap, [2], [1, 3])
    result = invoke([trap, '5'], work, 2)
    col = source.splitlines()[5].index('/')+1
    check(result.stderr.startswith(f'R001 6:{col} '.encode()), result.stderr)
    check(result.stdout.splitlines() == [b'1', b'3', b'5'], result.stdout)

print(json.dumps(dict(host=host, passed=checked, programs=serial)))
