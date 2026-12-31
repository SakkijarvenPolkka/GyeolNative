"""Evaluate hosted scalar f32, f64 and explicit widening on identical seeded rows."""
from argparse import ArgumentParser
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory, TemporaryFile
from time import perf_counter_ns
import json
import math
import os
import platform
import struct
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from f64_loops import SUFFIX, WIN, cpu_counts, digest, orders, resources, run, stats

GY = Path(__file__).with_suffix('.gy')
TARGETS = ('linux-x64', 'windows-x64')
HOST = TARGETS[int(WIN)]
MASK = (1 << 64)-1
DEN = 32767*1048573
EDGE = [(0, 0), (0, 7), (1, 0), (1, 1), (2, 3), (7, 9), (8, 7), (9, 8),
        (31, 4), (67, 13), (255, 31), (257, 33), (2049, 5)]
MEASURE = {(127, 1): 250001, (2048, 1): 24001, (384, 1536): 129, (2048, 5632): 49}


def source(mode):
    text = GY.read_text('ascii')
    if mode == 'f64':
        return text.replace('f32', 'f64')
    if mode == 'wide':
        for old, new in (
            ('y:mut vec[f32]', 'y:mut vec[f64]'),
            ('var acc=to_f32(0)', 'var acc=to_f64(0)'),
            ('x[i]*w[base+i]', 'to_f64(x[i])*to_f64(w[base+i])'),
            ('vec y:f32', 'vec y:f64'),
            ('let zero=to_f32(0)', 'let zero=to_f64(0)'),
            ('f32_bits(y[j])', 'f64_bits(y[j])'),
        ):
            assert text.count(old) == (2 if old.startswith('f32_bits') else 1)
            text = text.replace(old, new)
    else:
        assert mode == 'f32'
    return text


def single(x):
    return struct.unpack('<f', struct.pack('<f', x))[0]


def words(values, mode):
    if mode == 'f32':
        return [struct.unpack('<I', struct.pack('<f', x))[0] for x in values]
    return [struct.unpack('<q', struct.pack('<d', x))[0] for x in values]


def reference(k, n, seed):
    """Stream one row at a time. Keep the exact integer dot separately."""
    state = seed

    def draw():
        nonlocal state
        state = (1664525*state+1013904223) & 0xffffffff
        return (state >> 16)-32768

    raw = [draw() for _ in range(k)]
    x = [(v, v/32767, single(v/32767)) for v in raw]
    rows = [dict(f32=[], wide=[], f64=[], exact=[]) for _ in range(2)]
    for _ in range(n):
        a = b = c = 0.0
        u = v = w = 0.0
        exact = first = 0
        for i, (value, full, short) in enumerate(x):
            weight = draw()
            exact += value*weight
            if i == 0:
                first = value*weight
            t = weight/1048573
            p = full*t
            q = short*single(t)
            r = single(q)
            a += p
            b += q
            c = single(c+r)
            u += p if i else -p
            v += q if i else -q
            w = single(w+(r if i else -r))
        for row, values in zip(rows, ((c, b, a, exact), (w, v, u, exact-2*first))):
            for key, value in zip(('f32', 'wide', 'f64', 'exact'), values):
                row[key].append(value)
    return rows


def accuracy(values, row):
    truth = [Fraction(x, DEN) for x in row['exact']]
    err = [float(Fraction(v)-t) for v, t in zip(values, truth)]
    square = math.fsum(x*x for x in err)
    norm = math.fsum(float(t*t) for t in truth)
    return dict(maxAbs=max(map(abs, err), default=0.0), rmse=math.sqrt(square/max(len(err), 1)),
                relL2=math.sqrt(square/norm) if norm else None,
                maxAbsVsF64=max((abs(x-y) for x, y in zip(values, row['f64'])), default=0.0))


def checksum(rounds, vectors):
    value = 1469598103934665603
    for i in range(rounds):
        for word in vectors[i % 2]:
            value = ((value ^ word)*1099511628211) & MASK
    return value if value < 1 << 63 else value-(1 << 64)


def save(path, data):
    with path.open('x', encoding='utf8') as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write('\n')


def prepare(tool, label, mode, work, out):
    src = out/(label+'.gy')
    src.write_bytes(source(mode).encode('ascii'))
    result = dict(sourceSHA256=digest(src), targets={}, mode=mode)
    for target in TARGETS:
        normal = work/(label+target+SUFFIX)
        timed = work/(label+target+'-timed'+SUFFIX)
        args = ['--target', target]
        for task in (['check', src, '--json'], ['build', src, '-o', normal],
                     ['build', src, '-o', timed, '--timed']):
            assert json.loads(run([tool, *task, *args], work)) == {'ok': True}
        info = json.loads(run([tool, 'inspect', src, '--symbols', *args], work))
        assert info['ok'] and info['target'] == target
        save(out/(label+'-'+target+'-inspect.json'), info)
        meta = next(f['machine'] for f in info['functions'] if f['name'] == 'project')
        span = meta['body']
        body = normal.read_bytes()[span['start']:span['end']]
        assert body and body in timed.read_bytes() and meta['proof'] is None
        result['targets'][target] = dict(normalSHA256=digest(normal), timedSHA256=digest(timed),
                                         imageBytes=normal.stat().st_size, projectBytes=len(body),
                                         projectSHA256=sha256(body).hexdigest(), hex=body.hex(), ir=meta['ir'])
    return (work/(label+HOST+SUFFIX), work/(label+HOST+'-timed'+SUFFIX)), result


def compile_trials(tools, programs, work, out, cycles):
    rows = []
    for i, order in enumerate(orders(programs)*cycles):
        for label in order:
            dest = work/(label+'-compile-'+str(i)+SUFFIX)
            start = perf_counter_ns()
            info = run([tools[label], 'build', out/(label+'.gy'), '-o', dest, '--target', HOST], work)
            elapsed = perf_counter_ns()-start
            assert json.loads(info) == {'ok': True}
            assert dest.read_bytes() == programs[label][0].read_bytes()
            rows.append(dict(label=label, ns=elapsed))
    return dict(trials=rows, ms={k: stats([v['ns']/1e6 for v in rows if v['label'] == k])
                                for k in programs} if rows else {})


def rss(cmd, work, expected):
    """Measure a separate single-pass ordinary program, with no timed warmup."""
    import resource
    before = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    with TemporaryFile(dir=work) as stdout, TemporaryFile(dir=work) as stderr:
        child = subprocess.Popen(cmd, cwd=work, stdout=stdout, stderr=stderr, env={})
        pid, code, usage = os.wait4(child.pid, 0)
        child.returncode = os.waitstatus_to_exitcode(code)
        stdout.seek(0)
        stderr.seek(0)
        assert pid == child.pid and child.returncode == 0 and not stderr.read()
        assert int(stdout.read()) == expected
    return dict(peakKiB=usage.ru_maxrss, parentHighKiB=before,
                minor=usage.ru_minflt, major=usage.ru_majflt)


def timing_summary(series):
    """Keep every estimate. Form ratios only on common positive blocks."""
    if not series:
        return {}
    names = list(series[0])
    ms = {name: {key: stats([t[name][key] for t in series])
                 for key in ('oneMs', 'totalMs', 'extraMs')} for name in names}
    # Initialization in the one-round process may stall longer than the
    # entire multi-round invocation. A zero difference cannot divide a
    # ratio. Reject the block across all modes to keep their inputs paired.
    eligible = [i for i, t in enumerate(series) if all(t[n]['extraMs'] > 0 for n in names)]
    ratios = {}
    if len(eligible) >= 2:
        for a, b in [('f64', 'f32'), ('f64', 'wide'), ('P43', 'f64'), ('P43', 'f32'), ('P43', 'wide')]:
            if a in names:
                ratios[a+'/'+b] = stats([series[i][a]['extraMs']/series[i][b]['extraMs']
                                         for i in eligible])
    return dict(ms=ms, pairedTrials=eligible, pairedSpeedup=ratios)


def timings(programs, work, k, n, seed, count, cycles, expected):
    series = []
    square = orders(programs)
    orderings = square*cycles
    start = cpu_counts()
    for index, order in enumerate(orderings):
        trial = {}
        for slot, name in enumerate(order):
            times = {}
            # Reverse paired runs on each pass through the Latin square.
            reverse = (index//len(square)+slot) % 2
            pair = [count, 1] if reverse else [1, count]
            for r in pair:
                cmd = [programs[name][1], *map(str, (k, n, -r, seed))]
                output = run(cmd, work).splitlines()
                assert len(output) == 2 and int(output[0]) == expected[name, r], (name, output[:2])
                ticks, hz = map(int, output[1].split())
                assert ticks > 0 and hz > 0
                times[r] = [ticks, hz]
            one, total = (1000*times[r][0]/times[r][1] for r in (1, count))
            trial[name] = dict(ticksAndHz=times, oneMs=one, totalMs=total,
                               extraMs=(total-one)/(count-1))
        series.append(trial)
    return dict(rounds=count, samples=series, load=resources(start, work), **timing_summary(series))


def evaluate(k, n, count, seed, programs, modes, work, out, cycles, samples):
    group = dict(k=k, n=n, seed=seed, denominator=DEN, observations={}, peakKiB={})
    rows = reference(k, n, seed)
    observed = dict(numerators=[r['exact'] for r in rows])
    expected = {}
    for name, (normal, _) in programs.items():
        mode = modes[name]
        vectors = [words(row[mode], mode) for row in rows]
        observed[name] = []
        for r in (1, 2):
            args = list(map(str, (k, n, r, seed)))
            actual = list(map(int, run([normal, *args], work).splitlines()))
            expected[name, r] = checksum(r, vectors)
            assert actual == [expected[name, r], *vectors[r-1]], (name, k, n, r, actual[:4])
            observed[name].append(actual[1:])
        width = 8 if mode == 'f64' else 4
        expected[name, count] = checksum(count, vectors)
        group['observations'][name] = dict(weightsBytes=k*n*width,
            livePayloadBytes=(k*n+k)*width+n*(4 if mode == 'f32' else 8),
            error=[accuracy(row[mode], row) for row in rows], checksums={
                r: expected[name, r] for r in (1, 2, count)})
        if count > 2 and samples and sys.platform.startswith('linux'):
            cmd = [normal, *map(str, (k, n, -1, seed))]
            data = [rss(cmd, work, expected[name, 1]) for _ in range(samples)]
            # Linux may include the Python launcher before exec. A high
            # watermark below that bound is not evidence of application RSS.
            peak = None
            if all(r['peakKiB'] > r['parentHighKiB'] for r in data):
                peak = median([r['peakKiB'] for r in data])
            group['peakKiB'][name] = dict(runs=data, median=peak)
    save(out/f'rows-{k}x{n}.json', observed)
    if count > 2:
        group['timing'] = timings(programs, work, k, n, seed, count, cycles, expected)
    save(out/f'case-{k}x{n}.json', group)
    return group


def main():
    if not __debug__:
        raise SystemExit('Run with Python assertions enabled')
    p = ArgumentParser(description=__doc__)
    p.add_argument('--compiler', type=Path, default=GY.parents[1]/'build'/('gyeol.exe' if WIN else 'gyeol-linux-x64'))
    p.add_argument('--previous', type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--seed', type=int, default=137)
    p.add_argument('--cycles', type=int, default=0)
    p.add_argument('--rss', type=int, default=0, help='untimed peak memory samples on Linux')
    p.add_argument('--quick', action='store_true', help='omit both large multi-row timing shapes')
    args = p.parse_args()
    if args.cycles < 0 or args.rss < 0 or not 0 <= args.seed <= 0xffffffff:
        p.error('use nonnegative counts and a uint32 seed')
    out = args.out.resolve()
    out.mkdir()
    modes = {'f64': 'f64', 'f32': 'f32', 'wide': 'wide'}
    if args.previous:
        modes = {'P43': 'f64', **modes}
    tools = {k: (args.previous if k == 'P43' else args.compiler).resolve() for k in modes}
    report = dict(host=HOST, system=platform.platform(), python=sys.version, seed=args.seed,
                  affinity=sorted(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else None,
                  compilerSHA256={k: digest(tool) for k, tool in tools.items()}, builds={})
    with TemporaryDirectory(dir=out, prefix='programs-') as tmp:
        work = Path(tmp)
        programs = {}
        for name, tool in tools.items():
            programs[name], report['builds'][name] = prepare(tool, name, modes[name], work, out)
        report['compile'] = compile_trials(tools, programs, work, out, args.cycles)
        save(out/'build.json', report)
        shapes = {shape: 2 for shape in EDGE}
        shapes.update({shape: r for shape, r in MEASURE.items() if not args.quick or shape[1] == 1})
        for (k, n), rounds in shapes.items():
            case = evaluate(k, n, rounds, args.seed, programs, modes, work, out, args.cycles, args.rss)
            print(json.dumps(dict(k=k, n=n, checkedRows=2*n*len(programs), programs=len(programs),
                                  trials=len(case.get('timing', {}).get('samples', [])))), flush=True)


if __name__ == '__main__':
    main()
