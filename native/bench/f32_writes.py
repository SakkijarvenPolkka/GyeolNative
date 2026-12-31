"""Paired process times for equal Gyeol inputs. This is not a pass/fail speed gate."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
from statistics import median
from subprocess import run
import sys
from tempfile import TemporaryDirectory
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parent))
from matmul import source

ROOT = Path(__file__).resolve().parents[1]
HOST = 'windows-x64' if sys.platform == 'win32' else 'linux-x64'
EXE = '.exe' if sys.platform == 'win32' else ''


def digest(p):
    return sha256(p.read_bytes()).hexdigest()


def invoke(work, argv):
    start = perf_counter_ns()
    p = run(list(map(str, argv)), cwd=work, capture_output=True, check=True, timeout=60)
    elapsed = perf_counter_ns()-start
    if p.stderr:
        raise RuntimeError(p.stderr)
    return p.stdout, elapsed


def experiment(work, name, text, versions, cases, trials):
    program = work/(name+'.gy')
    program.write_bytes(text)
    binaries = {}
    for label, cc in versions.items():
        out = work/(name+'-'+label+EXE)
        invoke(work, [cc, 'build', program, '-o', out])
        binaries[label] = out
    result = dict(sourceSHA256=digest(program),
                  imageSHA256={k: digest(p) for k,p in binaries.items()}, cases={})
    names = list(binaries)
    for case, args in cases.items():
        rows = []
        expected = None
        for trial in range(-1, trials):
            order = names[trial % len(names):] + names[:trial % len(names)]
            if trial // len(names) % 2:
                order.reverse()
            ns = {}
            for name_of_build in order:
                data, ns[name_of_build] = invoke(work, [binaries[name_of_build], *args])
                value = int(data)
                if expected is None:
                    expected = value
                if value != expected:
                    raise ValueError((case, trial, name_of_build, value, expected))
            if trial >= 0:
                rows.append(dict(order=order, ns=ns))
        ms = {k: median(r['ns'][k] for r in rows)/1e6 for k in names}
        ratios = {k: median(r['ns'][k]/r['ns']['candidate'] for r in rows)
                  for k in names if k != 'candidate'}
        result['cases'][case] = dict(args=args, digest=str(expected), trials=rows,
                                     medianMs=ms, pairedRatio=ratios)
        print(case, ms, 'paired', ratios, flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', required=True, type=Path, help='Preview 44 compiler')
    parser.add_argument('--candidate', type=Path, default=ROOT/'build'/('gyeol'+EXE if EXE else 'gyeol-linux-x64'))
    parser.add_argument('--earlier', type=Path, help='Optional Preview 43 for the f64 matrix only')
    parser.add_argument('--trials', type=int, default=12)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    if args.trials < 2 or args.out.exists():
        parser.error('Use at least two trials and a new report path')
    tools = {'baseline': args.baseline.resolve(), 'candidate': args.candidate.resolve()}
    if args.earlier:
        tools['earlier'] = args.earlier.resolve()
    with TemporaryDirectory(prefix='vector-compare-', dir=ROOT/'build') as tmp:
        work = Path(tmp)
        compilers = {k: dict(sha256=digest(p), version=invoke(work, [p, '--version'])[0].decode().strip())
                     for k,p in tools.items()}
        data = dict(host=HOST, machine=platform.machine(), compilers=compilers, warmups=1)
        cases = {name: [100000, 200, i]
                 for i,name in enumerate(('axpy', 'scale', 'product', 'from_f64', 'from_i64'))}
        data['vector'] = experiment(work, 'vector', Path(__file__).with_suffix('.gy').read_bytes(),
                                    {k:p for k,p in tools.items() if k != 'earlier'}, cases, args.trials)
        data['matrix'] = experiment(work, 'matrix', source('f64', 'ijk').encode(), tools,
                                    {'ijk': [192, 192, 192, 4]}, args.trials)
        with args.out.open('x', encoding='utf-8') as dest:
            json.dump(data, dest, indent=2)
            dest.write('\n')


if __name__ == '__main__':
    main()
