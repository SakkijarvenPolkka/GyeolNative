"""Compare ordinary binary64 loops with ordered array_sum and strict GCC -O2."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
import shutil
from statistics import median, quantiles
import struct
import sys
from time import sleep

sys.path.insert(0, str(Path(__file__).resolve().parent))
from f64_picture import WIN, cpu_counts, run

CONTROL = Path(__file__).with_suffix('.c')
FLAGS = ['-std=c11', '-O2', '-fno-fast-math', '-ffp-contract=off', '-mno-fma',
         '-Wall', '-Wextra', '-Werror']
SUFFIX = '.exe' if WIN else ''
CASES = {
    'sum': 'for i in 0..array_len(values) { total=total+values[i]; }',
    'builtin': 'total=array_sum(values);',
    'dot': 'for i in 0..array_len(values) { total=total+values[i]*weights[i]; }',
    'polynomial': '''for i in 0..array_len(values) {
            let x=values[i];
            total=total+(((x*0.31-0.17)*x+0.5)*x-0.01);
        }''',
    'recurrence': '''let bias=input*0.003;
        total=input;
        for i in 0..@COUNT@ { total=total*0.998271+bias; }''',
    'oscillator': '''var x=input;
        var v=0.25;
        for i in 0..@COUNT@ {
            v=(v-x*0.015625)*0.9993;
            x=x+v*0.015625;
        }
        total=x+v;''',
}


def source(kind, n):
    setup = ''
    update = ''
    if kind in ('sum', 'builtin', 'polynomial', 'dot'):
        setup = '''var values=[0.0;@COUNT@];
    for i in 0..@COUNT@ { values[i]=to_f64((i*7919+seed*97)%65521-32760)/32767.0; }
    '''
        update = 'values[r%@COUNT@]=input;\n        '
    if kind == 'dot':
        setup += '''var weights=[0.0;@COUNT@];
    for i in 0..@COUNT@ { weights[i]=to_f64((i*1237+seed*8191)%65519-32759)/32767.0; }
    '''
    return f'''fn main(rounds:i64,seed:i64)->i64{{
    {setup}var digest=1469598103934665603;
    for r in 0..rounds {{
        let input=to_f64((r*4051+seed*257)%65521-32760)/32767.0;
        {update}var total=0.0;
        {CASES[kind]}
        digest=(digest ^ f64_bits(total))*1099511628211;
    }}
    return digest;
}}
'''.replace('@COUNT@', str(n))


def reference(kind, n, rounds, seed):
    """Preserve individual binary64 operations, including every addition."""
    values = [((i*7919+seed*97) % 65521-32760)/32767.0 for i in range(n)]
    weights = [((i*1237+seed*8191) % 65519-32759)/32767.0 for i in range(n)]
    digest = 1469598103934665603
    for r in range(rounds):
        value = ((r*4051+seed*257) % 65521-32760)/32767.0
        values[r % n] = value
        total = 0.0
        if kind in ('sum', 'builtin'):
            for x in values:
                total += x
        elif kind == 'dot':
            for x, y in zip(values, weights):
                total += x*y
        elif kind == 'polynomial':
            for x in values:
                total += ((x*0.31-0.17)*x+0.5)*x-0.01
        elif kind == 'recurrence':
            bias = value*0.003
            total = value
            for _ in range(n):
                total = total*0.998271+bias
        elif kind == 'oscillator':
            x, v = value, 0.25
            for _ in range(n):
                v = (v-x*0.015625)*0.9993
                x += v*0.015625
            total = x+v
        else:
            raise ValueError(kind)
        bits = struct.unpack('<Q', struct.pack('<d', total))[0]
        digest = ((digest ^ bits)*1099511628211) & ((1 << 64)-1)
    return digest if digest < 1 << 63 else digest-(1 << 64)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def memory_mib():
    if WIN:
        import ctypes
        status = (ctypes.c_uint64*8)()
        status[0] = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status[2] >> 20
    elif Path('/proc/meminfo').is_file():
        for line in Path('/proc/meminfo').read_text().splitlines():
            if line.startswith('MemAvailable:'):
                return int(line.split()[1]) >> 10
    return None


def resources(start, work):
    end = cpu_counts()
    busy = None
    if start and end and end[1] > start[1]:
        busy = 100.0*(1-(end[0]-start[0])/(end[1]-start[1]))
    return dict(systemBusyPct=busy, availableMiB=memory_mib(),
                diskFreeMiB=shutil.disk_usage(work).free >> 20)


def check_output(cmd, work, wanted):
    lines = run(cmd, work).splitlines()
    if len(lines) != 1 or int(lines[0]) != wanted:
        raise ValueError((cmd, 'expected', wanted, 'got', lines[:3]))


def build(src, cc, label, work):
    normal = work/(label+SUFFIX)
    timed = work/(label+'-timed'+SUFFIX)
    status = json.loads(run([cc, 'check', src, '--json'], work))
    if not status.get('ok'):
        raise ValueError((label, src, status))
    for out, flags in [(normal, []), (timed, ['--timed'])]:
        run([cc, 'build', src, '-o', out, *flags], work)
    symbols = run([cc, 'inspect', src, '--symbols'], work)
    (work/(label+'-inspect.json')).write_bytes(symbols)
    meta = next(fn['machine'] for fn in json.loads(symbols)['functions'] if fn['name'] == 'main')
    span = meta['body']
    body = normal.read_bytes()[span['start']:span['end']]
    if not body or body not in timed.read_bytes():
        raise ValueError((label, src, 'ordinary main bytes absent in timed executable'))
    (work/(label+'-main.bin')).write_bytes(body)
    return normal, timed, dict(normalSha256=digest(normal), timedSha256=digest(timed),
                               mainBytes=len(body), mainSha256=sha256(body).hexdigest(), ir=meta['ir'])


def stats(data):
    return dict(median=median(data), quartiles=quantiles(data, method='inclusive'))


def orders(programs):
    # Balance both execution position and preceding implementation. Reverse
    # the odd-order Latin square too, so every directed pair occurs equally.
    labels = list(programs)
    size = len(labels)
    first = [0]
    for j in range(1, size):
        first.append((j+1)//2 if j % 2 else size-j//2)
    rows = [[labels[(i+k) % size] for k in first] for i in range(size)]
    if size % 2:
        rows += [row[::-1] for row in rows]
    return rows


def require_headroom(sample):
    busy, free = sample['systemBusyPct'], sample['availableMiB']
    if (busy is not None and busy >= 80) or (free is not None and free < 1024):
        raise RuntimeError(('timing deferred under load', sample))


def measure(programs, work, params, expected, cycles, group):
    readings = {name: [] for name in programs}
    initial = cpu_counts()
    sleep(0.5)
    before = group['before'] = resources(initial, work)
    require_headroom(before)
    start = cpu_counts()
    for order in orders(programs)*cycles:
        row = []
        group['orderTicksHz'].append(row)
        for name in order:
            cmd = [programs[name], *params] + (['time'] if name == 'gcc' else [])
            lines = run(cmd, work).splitlines()
            if len(lines) != 2 or int(lines[0]) != expected:
                raise ValueError((cmd, 'timed result mismatch', expected, lines[:3]))
            ticks, hz = map(int, lines[1].split())
            if ticks <= 0 or hz <= 0:
                raise ValueError((cmd, 'invalid clock', ticks, hz))
            row.append([name, ticks, hz])
            readings[name].append(1000*ticks/hz)
    group['during'] = resources(start, work)
    group['ms'] = {name: stats(v) for name, v in readings.items()}
    ratios = group['pairedRatios'] = {}

    def ratio(a, b):
        ratios[a+'/'+b] = stats([x/y for x, y in zip(readings[a], readings[b])])

    for name in programs:
        if name != 'gcc':
            ratio(name, 'gcc')
        if name.startswith('candidate'):
            ratio(name.replace('candidate', 'baseline'), name)
        if name.endswith('.builtin'):
            ratio(name.replace('.builtin', '.sum'), name)


def exercise(args, report):
    root = args.out
    if args.cycles:
        require_headroom(report['initial'])
    compilers = {'baseline': args.baseline}
    if args.candidate:
        compilers['candidate'] = args.candidate
    report['compilers'] = {k: dict(sha256=digest(path),
                                   version=run([path, '--version'], root).decode().strip())
                           for k, path in compilers.items()}
    if args.candidate and digest(args.baseline) == digest(args.candidate):
        raise ValueError('identical baseline and candidate binaries')
    report['gcc'] = dict(sha256=digest(Path(args.cc)), version=run([args.cc, '--version'], root).decode().splitlines()[0],
                         flags=FLAGS, target=run([args.cc, '-dumpmachine'], root).decode().strip())
    for n in args.sizes:
        size_dir = root/str(n)
        size_dir.mkdir()
        controls = {}
        sum_cases = {}
        for kind in CASES:
            work = size_dir/kind
            work.mkdir()
            src = work/'input.gy'
            src.write_bytes(source(kind, n).encode('ascii'))
            control = 'sum' if kind == 'builtin' else kind
            options = ['-DELEMENTS='+str(n), '-D'+control.upper()+'_LOOP']
            case = dict(size=n, loop=kind, sourceSha256=digest(src), gccDefines=options,
                        checks=[], images={}, state='building')
            report['cases'].append(case)
            if control not in controls:
                controls[control] = size_dir/('gcc-'+control+SUFFIX)
                run([args.cc, *FLAGS, *options, CONTROL, '-o', controls[control]], work)
            gcc = controls[control]
            case['gccSha256'] = digest(gcc)
            programs = {'gcc': gcc}
            normal = {}
            for label, cc in compilers.items():
                normal[label], programs[label], case['images'][label] = build(src, cc, label, work)
            case['state'] = 'checking'
            inputs = [(1, args.seed), (3, 0), (5, 2147483647)]
            if args.cycles:
                inputs.append(((args.elements+n-1)//n, args.seed))
            for index, (rounds, seed) in enumerate(inputs):
                expected = reference(kind, n, rounds, seed)
                params = [str(rounds), str(seed)]
                check_output([gcc, *params, 'check'], work, expected)
                for label, cc in compilers.items():
                    check_output([normal[label], *params], work, expected)
                    if WIN and index == 0:
                        check_output([cc, 'run', src, *params], work, expected)
                case['checks'].append(dict(rounds=rounds, seed=seed, digest=expected))
            case['state'] = 'verified'
            print(n, kind, 'verified', flush=True)
            if not args.cycles:
                continue
            if kind in ('sum', 'builtin'):
                sum_cases[kind] = (programs, expected)
                if kind == 'sum':
                    continue
                if sum_cases['sum'][1] != expected:
                    raise ValueError('ordinary and builtin reductions disagree')
                # Interleave the two implementations with the same C binary.
                programs = {'gcc': gcc}
                for form, (images, _) in sum_cases.items():
                    programs.update({k+'.'+form: v for k, v in images.items() if k != 'gcc'})
            label = 'sum+builtin' if kind == 'builtin' else kind
            group = dict(size=n, loop=label, rounds=rounds, seed=seed, digest=expected,
                         orderTicksHz=[])
            report['timings'].append(group)
            measure(programs, work, params, expected, args.cycles, group)
            print(n, label, 'ms', {k: round(v['median'], 5) for k, v in group['ms'].items()}, flush=True)

    for label, compiler in compilers.items():
        if digest(compiler) != report['compilers'][label]['sha256']:
            raise ValueError((label, 'compiler changed during the run'))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--baseline', type=Path, required=True)
    cli.add_argument('--candidate', type=Path)
    cli.add_argument('--cc', default='gcc')
    cli.add_argument('--sizes', type=int, nargs='+', default=[31, 257, 1024])
    cli.add_argument('--cycles', type=int, default=0, help='balanced execution orders per cycle, 0 checks only')
    cli.add_argument('--elements', type=int, default=4194304, help='minimum elements per timed sample')
    cli.add_argument('--seed', type=int, default=137)
    cli.add_argument('--out', type=Path, required=True, help='new directory for executables, sources and report')
    args = cli.parse_args()
    if not all(1 <= n <= 2048 for n in args.sizes) or len(set(args.sizes)) != len(args.sizes):
        cli.error('choose distinct fixed array sizes in 1..2048')
    if args.cycles < 0 or not 1 <= args.elements <= 2147483647 or not 0 <= args.seed <= 2147483647:
        cli.error('choose nonnegative cycles, positive element count and a nonnegative int32 seed')
    args.baseline = args.baseline.resolve(strict=True)
    if args.candidate:
        args.candidate = args.candidate.resolve(strict=True)
    args.cc = shutil.which(args.cc)
    if not args.cc:
        cli.error('cannot find GCC, use --cc PATH')
    args.cc = str(Path(args.cc).resolve())
    args.out = args.out.resolve()
    args.out.mkdir(parents=True)
    start = cpu_counts()
    sleep(0.5)
    report = dict(system=platform.platform(), machine=platform.machine(), cpus=os.cpu_count(),
                  processor=platform.processor(),
                  python=platform.python_version(), initial=resources(start, args.out),
                  sources={p.name: digest(p) for p in (Path(__file__), CONTROL, CONTROL.with_name('f64_picture.py'))},
                  sizes=args.sizes, cycles=args.cycles, elements=args.elements, seed=args.seed,
                  windowsRun=WIN, candidateSupplied=bool(args.candidate), cases=[], timings=[], complete=False)
    try:
        exercise(args, report)
        report['complete'] = True
    except Exception as error:
        report['error'] = str(error)
        raise
    finally:
        report['overall'] = resources(start, args.out)
        with (args.out/'report.json').open('x', encoding='utf8') as out:
            json.dump(report, out, indent=2)
            out.write('\n')


if __name__ == '__main__':
    main()
