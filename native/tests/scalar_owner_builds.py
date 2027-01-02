"""Exercise scalar proof reuse and collection lifetimes on the public build path."""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
from subprocess import run
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
WIN = sys.platform == 'win32'
HOST = 'windows-x64' if WIN else 'linux-x64'
CC = ROOT / 'build' / ('gyeol.exe' if WIN else 'gyeol-linux-x64')

# Two independently returned indices must survive each other's construction.
# Every caller reads its own row order and frequency table.
SOURCE = '''
struct Index { rows:vec[i64], counts:map[i64,i64] }

fn index(n:i64, seed:i64)->Index {
    vec rows:i64;
    map counts:i64,i64;
    for i in 0..n {
        let key=(seed+i*i)%37;
        vec_push(rows,key);
        counts[key]=map_get_or(counts,key,0)+1;
    }
    return Index(rows,counts);
}

@spec { range0:0 127 range1:0 127 result:sub(max(x0,x1),min(x0,x1)) }
fn distance(a:i64,b:i64)->i64 {
    if a<b {return b-a;}
    return a-b;
}
fn main(n:i64)->i64 {
    let left=index(n,3);
    let right=index(n,4);
    var total=0;
    for i in 0..vec_len(left.rows) {
        let k=left.rows[i];
        total=total+distance(left.counts[k],map_get_or(right.counts,k,0));
    }
    return total;
}
'''


def reference(n, seed):
    keys = [(3+i*i) % 37 for i in range(n)]
    left, right = Counter(keys), Counter((seed+i*i) % 37 for i in range(n))
    return sum(abs(left[k]-right[k]) for k in keys)


def exercise(cc, target, folder, peer):
    unit, cache = folder/'sample.gy', folder/'snapshot.gic'
    suffix = '.exe' if target == 'windows-x64' else '.elf'
    checks = pairs = runs = vetoes = serial = 0

    def build(compiler, *, jobs=None, expected=None, error=None):
        nonlocal serial, checks
        serial += 1
        out = folder / (str(serial)+suffix)
        args = [compiler, *(['dev'] if compiler == cc else []), 'build']
        if jobs:
            args += ['--jobs', str(jobs)]
        args += [unit, '-o', out, '--target', target]
        if expected or error:
            args += ['--incremental', cache]
        proc = run(args, capture_output=True, input=b'', cwd=folder, timeout=90)
        assert proc.returncode == int(bool(error)) and not proc.stderr, (args, proc)
        doc = json.loads(proc.stdout)
        if error:
            assert doc['ok'] is False and doc['code'] == error and not out.exists(), doc
        else:
            assert doc['ok'] is True and out.is_file(), doc
            if expected:
                assert doc['incremental']['cache'] == expected, doc
        checks += 1
        return out

    def compare(compiler, clean, **options):
        nonlocal pairs
        output = build(compiler, **options)
        assert output.read_bytes() == clean.read_bytes(), (target, options)
        pairs += 1

    if peer:
        unit.write_bytes((ROOT/'examples/scalar_proof.gy').read_bytes())
        for compiler in (peer, cc, peer):
            clean = build(compiler)
            compare(compiler, clean, expected='written')
            compare(compiler, clean, expected='hit', jobs=2)
        cache.unlink()

    for seed in (4, 17, 3):
        text = SOURCE.replace('index(n,4)', f'index(n,{seed})')
        unit.write_bytes(text.encode())
        clean = build(cc)
        compare(cc, clean, jobs=2)
        compare(cc, clean, jobs=2, expected='written')
        compare(cc, clean, jobs=1, expected='hit')
        if target == HOST:
            for n in (0, 1, 17, 37, 81, 127):
                proc = run([clean, str(n)], cwd=folder, capture_output=True, timeout=30)
                assert proc.returncode == 0 and not proc.stderr, proc
                assert int(proc.stdout) == reference(n, seed), (seed, n, proc.stdout)
                runs += 1
        snapshot = cache.read_bytes()
        for bad, code in ((text.replace('return b-a;', 'return a-b;'), 'S324'),
                          (text.replace('return Index(rows,counts);',
                                        'let item=Index(rows,counts);vec_push(rows,1);return item;'), 'S334')):
            unit.write_bytes(bad.encode())
            build(cc, jobs=2, error=code)
            assert cache.read_bytes() == snapshot
            vetoes += 1
        unit.write_bytes(text.encode())
        compare(cc, clean, jobs=2, expected='hit')
    return dict(passed=checks+runs, pairs=pairs, runs=runs, refusals=vetoes)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=CC)
    parser.add_argument('--peer', type=Path, help='previous host compiler for cross-version cache tests')
    args = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    compiler = args.compiler.resolve(strict=True)
    peer = args.peer.resolve(strict=True) if args.peer else None
    rows = []
    for target in ('windows-x64', 'linux-x64'):
        with TemporaryDirectory(dir=ROOT/'build', prefix='owner-cache-') as folder:
            rows.append(exercise(compiler, target, Path(folder), peer))
    print(json.dumps({key:sum(r[key] for r in rows) for key in rows[0]}))
