"""Run matched Gyeol and GCC matrix products. Each loop order is a separate group."""
import argparse
import json
import os
from pathlib import Path
import platform
import shutil
import struct
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent))
from f64_loops import FLAGS, SUFFIX, WIN, cpu_counts, digest, orders, resources, run, stats

CONTROL = Path(__file__).with_suffix('.c')
MASK = (1 << 64)-1
SMALL = [(0, 5, 2), (2, 0, 5), (2, 5, 0), (1, 1, 1), (3, 2, 7),
         (4, 19, 1), (1, 31, 8), (17, 16, 15), (9, 65, 3)]


def source(kind, order):
    zero = '0.0' if kind == 'f64' else '0'
    bits = 'f64_bits(c[i])' if kind == 'f64' else 'c[i]'
    sample = 'to_f64(x)/32767.0' if kind == 'f64' else 'x*4294967297'
    weights = 'for i in 0..d*n { vec_push(b,sample((i*1237+137*8191)%65519-32759)); }'
    loop = f'''for j in 0..n {{
            var total={zero};
            for k in 0..d {{ total=total+a[i*d+k]*b[k*n+j]; }}
            c[i*n+j]=total;
        }}'''
    if order == 'ikj':
        loop = '''for k in 0..d {
            let x=a[i*d+k];
            for j in 0..n { c[i*n+j]=c[i*n+j]+x*b[k*n+j]; }
        }'''
    if order == 'rows':
        weights = '''for j in 0..n {
        for k in 0..d { vec_push(b,sample(((k*n+j)*1237+137*8191)%65519-32759)); }
    }'''
        loop = f'''let src=i*d;
        for j in 0..n {{
            let base=j*d;
            var total={zero};
            for k in 0..d {{ total=total+b[base+k]*a[src+k]; }}
            c[i*n+j]=total;
        }}'''
    return f"""fn sample(x:i64)->{kind} {{ return {sample}; }}
fn product(a:vec[{kind}],b:vec[{kind}],c:mut vec[{kind}],m:i64,d:i64,n:i64)->unit {{
    for i in 0..m {{
        {loop}
    }}
}}
fn main(m:i64,d:i64,n:i64,rounds:i64)->i64 {{
    vec a:{kind}; vec b:{kind}; vec c:{kind};
    for i in 0..m*d {{ vec_push(a,sample((i*7919+137*97)%65521-32760)); }}
    {weights}
    for i in 0..m*n {{ vec_push(c,{zero}); }}
    var digest=1469598103934665603;
    for r in 0..rounds {{
        if m*d>0 {{ a[r%(m*d)]=sample((r*4051+137*257)%65521-32760); }}
        if r>0 {{ for i in 0..m*n {{ c[i]={zero}; }} }}
        product(a,b,c,m,d,n);
        for i in 0..m*n {{ digest=(digest ^ {bits})*1099511628211; }}
    }}
    return digest;
}}
"""


def reference(kind, m, d, n, rounds):
    def sample(x):
        return x/32767.0 if kind == 'f64' else x*4294967297
    a = [sample((i*7919+137*97)%65521-32760) for i in range(m*d)]
    b = [sample((i*1237+137*8191)%65519-32759) for i in range(d*n)]
    h = 1469598103934665603
    for r in range(rounds):
        if a:
            a[r % len(a)] = sample((r*4051+137*257)%65521-32760)
        for i in range(m):
            for j in range(n):
                total = sample(0)
                for k in range(d):
                    total += a[i*d+k]*b[k*n+j]
                bits = struct.unpack('<Q', struct.pack('<d', total))[0] if kind == 'f64' else total
                h = ((h ^ bits)*1099511628211) & MASK
    return h if h < 1 << 63 else h-(1 << 64)


def build(args, kind, order, compilers, work, group):
    src = work/'input.gy'
    src.write_bytes(source(kind, order).encode('ascii'))
    group['sourceSha256'] = digest(src)
    commands = {name: [cc, 'build', src, '-o'] for name, cc in compilers.items()}
    for level in ('O2', 'O3'):
        flags = ['-'+level if flag == '-O2' else flag for flag in FLAGS]
        if kind == 'i64':
            flags.append('-DINTEGER')
        if order == 'ikj':
            flags.append('-DIKJ')
        if order == 'rows':
            flags.append('-DROWS')
        commands['gcc'+level] = [args.cc, *flags, CONTROL, '-o']
    programs = {}
    builds = group['builds'] = {}
    for name, command in commands.items():
        normal = work/(name+SUFFIX)
        timed = normal
        run([*command, normal], work)
        meta = builds[name] = dict(command=list(map(str, command)), sha256=digest(normal),
                                   fileBytes=normal.stat().st_size, rawBuildMs=[])
        if name in compilers:
            cc = compilers[name]
            run([cc, 'check', src, '--json'], work)
            timed = work/(name+'-timed'+SUFFIX)
            run([*command, timed, '--timed'], work)
            meta['timedSha256'] = digest(timed)
            symbols = run([cc, 'inspect', src, '--symbols'], work)
            (work/(name+'.json')).write_bytes(symbols)
            machine = next(f['machine'] for f in json.loads(symbols)['functions'] if f['name'] == 'product')
            span = machine['body']
            raw = normal.read_bytes()[span['start']:span['end']]
            if not raw or raw not in timed.read_bytes():
                raise ValueError((name, 'timed kernel differs from ordinary build'))
            body = work/(name+'.bin')
            body.write_bytes(raw)
            meta.update(kernelBytes=len(raw), kernelSha256=digest(body), ir=machine['ir'])
        elif not WIN and shutil.which('nm'):
            symbols = run(['nm', '-S', '--defined-only', normal], work).decode()
            meta['kernelBytes'] = next(int(s.split()[1], 16) for s in symbols.splitlines()
                                       if s.endswith(' T product'))
        programs[name] = normal, timed
    schedule = orders(commands)
    for i in range(args.builds):
        for name in schedule[i % len(schedule)]:
            output = work/('build-'+name+str(i)+SUFFIX)
            start = perf_counter_ns()
            run([*commands[name], output], work)
            builds[name]['rawBuildMs'].append((perf_counter_ns()-start)/1e6)
            if not WIN and digest(output) != builds[name]['sha256']:
                raise ValueError((name, 'non-reproducible build'))
            output.unlink()
    for meta in builds.values():
        meta['buildMs'] = stats(meta['rawBuildMs'])
    return programs


def verify(programs, work, params, expected, row):
    args = list(map(str, params))
    row['input'] = params
    outputs = row['ordinaryOutputs'] = {}
    for name, (normal, _) in programs.items():
        extra = ['check'] if name.startswith('gcc') else []
        outputs[name] = int(run([normal, *args, *extra], work))
    if expected is None:
        expected = outputs['gccO2']
    if set(outputs.values()) != {expected}:
        raise ValueError((work, params, expected, outputs))
    row['expected'] = expected


def measure(programs, work, params, expected, cycles, row, increment=False):
    verify(programs, work, params, expected, row)
    if not cycles:
        return
    single = None
    if increment:
        single = row['oneRound'] = {}
        verify(programs, work, (*params[:3], 1), None, single)
        single['orderTicksHz'] = []

    def timed(name, case, log):
        extra = ['time'] if name.startswith('gcc') else []
        lines = run([programs[name][1], *map(str, case['input']), *extra], work).splitlines()
        if len(lines) != 2 or int(lines[0]) != case['expected']:
            raise ValueError((work, case['input'], name, lines))
        ticks, hz = map(int, lines[1].split())
        if ticks <= 0 or hz <= 0:
            raise ValueError((name, ticks, hz))
        log.append([name, ticks, hz])
        return ticks*1000/hz

    start = cpu_counts()
    timings = {key: [] for key in programs}
    increments = {key: [] for key in programs}
    rows = row['orderTicksHz'] = []
    for run_id, order in enumerate(orders(programs)*cycles):
        raw, probe = [], []
        for name in order:
            if increment and run_id % 2 == 0:
                first = timed(name, single, probe)
            elapsed = timed(name, row, raw)
            timings[name].append(elapsed)
            if increment:
                if run_id % 2:
                    first = timed(name, single, probe)
                increments[name].append((elapsed-first)/(params[3]-1))
        rows.append(raw)
        if increment:
            single['orderTicksHz'].append(probe)
    if increment:
        single['runsFirstOn'] = 'even zero-based trials'
        row['additionalRoundMs'] = {name: stats(values) for name, values in increments.items()}
    row['ms'] = {key: stats(values) for key, values in timings.items()}
    row['paired'] = {a+'/'+b: stats([x/y for x, y in zip(timings[a], timings[b])])
                     for a in programs for b in programs if a != b and not a.startswith('gcc')}
    row['load'] = resources(start, work)
    print(work.name, *params, {k: round(v['median'], 4) for k, v in row['ms'].items()}, flush=True)


def experiment(args, report):
    compilers = {'baseline': args.baseline.resolve()}
    if args.candidate:
        compilers['candidate'] = args.candidate.resolve()
        if digest(compilers['baseline']) == digest(compilers['candidate']):
            raise ValueError('identical compilers')
    report['host'] = platform.platform()
    report['gcc'] = run([args.cc, '--version'], args.out).decode().splitlines()[0]
    report['controlSha256'] = digest(CONTROL)
    report['compilers'] = {k: dict(path=str(cc), sha256=digest(cc),
                                   version=run([cc, '--version'], args.out).decode().strip())
                           for k, cc in compilers.items()}
    if hasattr(os, 'sched_getaffinity'):
        report['cpus'] = sorted(os.sched_getaffinity(0))
    groups = report['groups'] = {}
    results = {}
    for kind in args.types:
        for order in args.orders:
            work = args.out/(kind+'-'+order)
            work.mkdir()
            group = groups[work.name] = dict(checks=[], cases=[])
            programs = build(args, kind, order, compilers, work, group)
            for shape in SMALL:
                params = (*shape, 3)
                check = {}
                group['checks'].append(check)
                measure(programs, work, params, reference(kind, *params), 0, check)
            for m, d, n in args.shapes:
                rounds = min(1024, 1+(args.macs-1)//(m*d*n))
                params = (m, d, n, rounds+int(args.increment))
                case = {}
                group['cases'].append(case)
                measure(programs, work, params, results.get((kind, params)), args.cycles, case, args.increment)
                results[kind, params] = case['expected']
    report['complete'] = True


def shape(text):
    dims = tuple(map(int, text.split('x')))
    if len(dims) != 3 or not all(1 <= d <= 32768 for d in dims) or sorted(dims)[1]*max(dims) > (1 << 24):
        raise argparse.ArgumentTypeError('use MxDxN with 1..32768 per dimension, at most 2^24 per matrix')
    return dims


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--candidate', type=Path)
    parser.add_argument('--cc', default='gcc')
    parser.add_argument('--types', choices=['i64', 'f64'], nargs='+', default=['f64', 'i64'])
    parser.add_argument('--orders', choices=['ijk', 'ikj', 'rows'], nargs='+', default=['ijk', 'ikj'])
    parser.add_argument('--increment', action='store_true', help='also pair one round with one plus the requested rounds')
    parser.add_argument('--cycles', type=int, default=0)
    parser.add_argument('--builds', type=int, default=8)
    parser.add_argument('--macs', type=int, default=8000000)
    parser.add_argument('--shapes', type=shape, nargs='+', default=[
        (8,8,8), (31,17,53), (64,64,64), (96,257,71), (192,192,192), (256,256,256)])
    args = parser.parse_args()
    args.cc = shutil.which(args.cc)
    if not args.cc or args.builds < 2 or args.cycles < 0 or args.macs < 1:
        parser.error('require GCC, at least two builds, nonnegative cycles and positive work')
    if len(set(args.types)) != len(args.types) or len(set(args.orders)) != len(args.orders):
        parser.error('supply each element type and loop order once')
    args.out = args.out.resolve()
    args.out.mkdir(parents=True)
    report = dict(complete=False, cycles=args.cycles, builds=args.builds, requestedMACs=args.macs)
    try:
        experiment(args, report)
    finally:
        (args.out/'report.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
