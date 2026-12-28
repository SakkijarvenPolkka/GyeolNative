"""Property test across mixed job counts, actual edits and cache state.

The generated two-unit inputs are ordinary user programs. Every helper is
called, the mathematical result is evaluated independently, and all outputs
are compared with an unmodified full build. Keep the folder on failure.
"""
from hashlib import sha256
from pathlib import Path
from random import Random
from time import perf_counter_ns
import argparse
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import invoke, host


def fixture(items):
    main = ['fn main(x:i64)->i64 {var t=x;']
    helpers = []
    for i, (k, scale, mask) in enumerate(items):
        main.append(f't=f{i}(t);')
        if k:
            body = 'var z=x;'+'z=z+x;'*k+f'return (z*{scale})^{mask};'
        else:
            body = f'return (x*{scale})^{mask};'
        helpers.append('fn f%d(x:i64)->i64 {' % i + body + '}')
    main.append('return t;}')
    return ('\ufeff// \uacb0\r\n'+'\r\n'.join(main)+'\r\n').encode(), (
        '\ufeff'+'\n'.join(helpers)+'\n').encode()


def expected(items, x):
    for k, scale, mask in items:
        x = ((x * (1+k) * scale) ^ mask) % (1 << 64)
    return x if x < (1 << 63) else x - (1 << 64)


def compare(work, compiler, reference, steps, seed, cache):
    rng = Random(seed)
    work.mkdir()

    def term():
        return (rng.randrange(25), rng.randrange(1, 32, 2), rng.randrange(1 << 24))

    def digest(path):
        return sha256(path.read_bytes()).hexdigest()

    def pair(image, target, n, first, second, rejected=False, state=None):
        opt = [] if not n else ['--jobs', str(n)]
        tail = [] if not state else ['--incremental', state.name]
        exe = compiler if n else reference
        cmd = [exe, 'build-many', *opt, '-o', image.name, first.name, second.name,
               '--target', target, *tail]
        assert not image.exists()
        t = perf_counter_ns()
        p = invoke(cmd, work, int(rejected))
        elapsed = perf_counter_ns()-t
        reply = json.loads(p.stdout)
        assert reply['ok'] != rejected and image.is_file() != rejected
        return dict(stdout=reply, elapsedNs=elapsed, raw=p.stdout.hex(), command=list(map(str, cmd)),
                    sha256=digest(image) if image.is_file() else None)

    items = [term() for _ in range(13)]
    items[0] = (0, 13, 3)
    left, right = work/'main.gy', work/'helpers.gy'
    snapshot = work/'project.gic'
    counts = (1, 2, 4, 5)
    hits = rejected = executed = builds = reused = 0
    start = perf_counter_ns()
    with (work/'cases.jsonl').open('x', encoding='utf8') as log:
        for i in range(steps):
            operation = rng.choice(['insert', 'remove', 'swap']+['body']*8)
            index = rng.randrange(1, len(items))
            if operation == 'insert' and len(items) < 32:
                items.insert(index, term())
            elif operation == 'remove' and len(items) > 6:
                items.pop(index)
            elif operation == 'swap' and index > 1:
                items[index-1], items[index] = items[index], items[index-1]
            else:
                operation = 'body'
                previous = items[index]
                while items[index] == previous:
                    items[index] = term()
            main, helpers = fixture(items)
            left.write_bytes(main)
            right.write_bytes(helpers)
            target = host if i//24 % 2 == 0 else ('linux-x64' if host == 'windows-x64' else 'windows-x64')
            n = counts[i%len(counts)]
            suffix = '.exe' if target == 'windows-x64' else '.elf'
            source = dict(step=i, operation=operation, index=index, jobs=n, items=items,
                          target=target, main=digest(left), helpers=digest(right))
            print(json.dumps(dict(source=source)), file=log, flush=True)
            original = work/(str(i)+'-reference'+suffix)
            built = work/(str(i)+'-worker'+suffix)
            a = pair(original, target, None, left, right)
            b = pair(built, target, n, left, right)
            builds += 2
            record = dict(step=i, full=a, parallel=b)
            assert a['raw'] == b['raw'] and original.read_bytes() == built.read_bytes()
            if cache:
                path = work/(str(i)+'-edit'+suffix)
                c = pair(path, target, n, left, right, state=snapshot)
                builds += 1
                assert path.read_bytes() == original.read_bytes()
                assert c['stdout']['incremental']['cache'] == 'written'
                reused += c['stdout']['incremental']['reusedBodies']
                record.update(cached=c, snapshot=digest(snapshot))
                if i % 11 == 0:
                    hit = work/(str(i)+'-hit'+suffix)
                    rpt = pair(hit, target, counts[(i+1)%4], left, right, state=snapshot)
                    builds += 1
                    assert rpt['stdout']['incremental']['cache'] == 'hit'
                    assert hit.read_bytes() == original.read_bytes() and digest(snapshot) == record['snapshot']
                    hits += 1
                    record.update(hit=rpt)
            if target == host:
                argument = rng.randrange(-(1 << 63), 1 << 63)
                want = expected(items, argument)
                for app in ([built,path] if cache else [built]):
                    assert int(invoke([app,str(argument)],work).stdout) == want
                    executed += 1
                record.update(argument=argument, value=want)
            if i % 17 == 0:
                right.write_bytes(helpers+b'\nfn invalid(x:i64)->i64 {return "bad";}\n')
                f = work/('invalid'+suffix)
                before = pair(f, target, None, left, right, True)
                after = pair(f, target, n, left, right, True, snapshot if cache else None)
                assert before['raw'] == after['raw'] and not f.exists()
                if cache:
                    assert digest(snapshot) == record['snapshot']
                right.write_bytes(helpers)
                rejected += 1
                record.update(rejection=after)
            print(json.dumps(record), file=log, flush=True)
    summary = dict(seed=seed, compiler=digest(compiler), reference=digest(reference),
                   changes=steps, acceptedBuilds=builds, pairedRejections=rejected,
                   executions=executed, cache=cache, hits=hits, reportedReusedBodies=reused,
                   elapsedNs=perf_counter_ns()-start)
    (work/'summary.json').write_text(json.dumps(summary,indent=2)+'\n', 'utf8')
    return summary


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ('out','compiler','reference'):
        cli.add_argument('--'+name, type=Path, required=True)
    cli.add_argument('--cache', action='store_true')
    cli.add_argument('--steps', type=int, default=500)
    cli.add_argument('--seed', type=int, default=20261227)
    args = cli.parse_args()
    if not __debug__ or args.steps < 1:
        cli.error('enable assertions and provide a positive edit count')
    print(json.dumps(compare(args.out.resolve(), args.compiler.resolve(), args.reference.resolve(),
                             args.steps, args.seed, args.cache)))
