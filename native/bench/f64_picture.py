"""Verify every pixel in Python, C and Gyeol before timing two renderers.

Use --previous PATH for an interleaved second Gyeol compiler. Each cycle
uses every order once. --cycles 0 performs just the pixel comparisons.
"""
import argparse
from hashlib import sha256
from itertools import permutations
import json
import math
import os
from pathlib import Path
import platform
from statistics import median, quantiles
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
WIN = os.name == 'nt'
COMPILER = ROOT / 'build' / ('gyeol.exe' if WIN else 'gyeol-linux-x64')
SOURCE = Path(__file__).with_suffix('.gy')
CONTROL = Path(__file__).with_suffix('.c')
SCENES = ('mandelbrot', 'sphere')
FLAGS = ['-std=c11', '-O2', '-ffp-contract=off', '-Wall', '-Wextra', '-Werror']


def driver(timed):
    # Gyeol disallows write_bytes in timed builds. Keep the renderer shared.
    result = 'return fingerprint(pixels);' if timed else 'write_bytes(pixels);'
    return f"""fn main(w:i64,h:i64,limit:i64,scene:i64)->{'i64' if timed else 'unit'} {{
    let pixels=bytes(w*h);
    paint(pixels,w,h,limit,scene);
    {result}
}}
"""


def reference(w, h, limit, scene):
    pixels = bytearray()
    scale = 3.2/w
    for j in range(h):
        dy = j+0.5-h*0.5
        for i in range(w):
            px = i+0.5
            if scene == 0:
                cx, cy = px*scale-2.2, dy*scale
                x = y = 0.0
                k = 0
                while k < limit and x*x + y*y <= 4.0:
                    x, y = x*x-y*y+cx, (x+x)*y+cy
                    k += 1
                pixels.append(k)
            else:
                x, y = (2.0*px-w)/h, 2.0*dy/h
                depth = 1.0-x*x-y*y
                if depth <= 0.0:
                    pixels.append(0)
                else:
                    light = x*0.36-y*0.48+math.sqrt(depth)*0.8
                    pixels.append(16+int(239.0*max(0.0, light)))
    return bytes(pixels)


def fingerprint(data):
    h = 2166136261
    for byte in data:
        h = ((h ^ byte)*16777619) & 0xffffffff
    return h


def run(cmd, work):
    env = dict(os.environ, TMP=str(work), TEMP=str(work), TMPDIR=str(work))
    p = subprocess.run(cmd, cwd=work, env=env, capture_output=True, timeout=180)
    if p.returncode or p.stderr:
        raise RuntimeError((cmd, p.returncode, p.stdout[:800], p.stderr[:800]))
    return p.stdout


def prepare(args, work, info):
    def binary(name):
        return work/(name + ('.exe' if WIN else ''))

    c = binary('control')
    info['cCompiler'] = run([args.cc, '--version'], work).decode().splitlines()[0]
    info['cFlags'] = FLAGS
    run([args.cc, *FLAGS, CONTROL, '-o', c, '-lm'], work)
    programs = {'C': (c, c) if args.cycles else (c,)}
    compilers = {'current': args.compiler}
    if args.previous:
        compilers['previous'] = args.previous
    info['compilers'] = {}
    drivers = []
    for timed in range(2 if args.cycles else 1):
        path = work/('timed.gy' if timed else 'raw.gy')
        path.write_bytes(driver(timed).encode('ascii'))
        drivers.append(path)
    for name, path in compilers.items():
        cc = path.resolve()
        info['compilers'][name] = dict(version=run([cc, '--version'], work).decode().strip(),
                                       sha256=sha256(cc.read_bytes()).hexdigest())
        exes = []
        for timed, src in enumerate(drivers):
            exe = binary(name+str(timed))
            run([cc, 'check-many', src, SOURCE, '--json'], work)
            flags = ['--timed'] if timed else []
            run([cc, 'build-many', *flags, '-o', exe, src, SOURCE], work)
            exes.append(exe)
        programs[name] = exes
    info['binaries'] = {name: {mode: sha256(binary.read_bytes()).hexdigest()
                                for mode, binary in zip(('raw', 'timed'), exes)}
                        for name, exes in programs.items()}
    return programs


def execute(work, programs, name, params, timed):
    args = [programs[name][int(timed)], *map(str, params)]
    if name == 'C':
        args.append(str(int(timed)))
    return run(args, work)


def verify(work, programs, params):
    pixels = reference(*params)
    for name in programs:
        got = execute(work, programs, name, params, False)
        if len(got) != len(pixels):
            raise AssertionError((name, params, 'size', len(got), len(pixels)))
        if got != pixels:
            pos = next(i for i, v in enumerate(got) if v != pixels[i])
            row, col = divmod(pos, params[0])
            raise AssertionError(dict(program=name, args=params, pixel=[col, row],
                                      expected=pixels[pos], actual=got[pos]))
    return dict(args=params, pixels=len(pixels), fingerprint=fingerprint(pixels),
                sha256=sha256(pixels).hexdigest())


def cpu_counts():
    # System-wide utilization during sampling, including other applications.
    if WIN:
        import ctypes
        idle, kernel, user = (ctypes.c_uint64() for _ in range(3))
        if ctypes.windll.kernel32.GetSystemTimes(
                ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return idle.value, kernel.value + user.value
    elif Path('/proc/stat').exists():
        fields = list(map(int, Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
        return fields[3]+fields[4], sum(fields)
    return None


def measure(work, programs, frame, cycles):
    samples = []
    times = {name: [] for name in programs}
    start = cpu_counts()
    for order in list(permutations(programs))*cycles:
        row = []
        for name in order:
            data = execute(work, programs, name, frame['args'], True)
            lines = data.splitlines()
            if len(lines) != 2 or int(lines[0]) != frame['fingerprint']:
                raise AssertionError((name, frame, data[:300]))
            ticks, hz = map(int, lines[1].split())
            if ticks <= 0 or hz <= 0:
                raise AssertionError(('invalid clock reading', name, ticks, hz))
            row.append([name, ticks, hz])
            times[name].append(ticks*1000/hz)
        samples.append(row)
    end = cpu_counts()
    load = None
    if start and end and end[1] > start[1]:
        load = 100*(1-(end[0]-start[0])/(end[1]-start[1]))
    ratios = {name: [a/b for a, b in zip(times['current'], times[name])]
              for name in times if name != 'current'}
    return dict(medianMs={name: median(series) for name, series in times.items()},
                quartilesMs={k: quantiles(v, method='inclusive') for k, v in times.items()},
                medianPairedCurrentOver={k: median(v) for k, v in ratios.items()},
                pairedQuartiles={k: quantiles(v, method='inclusive') for k, v in ratios.items()},
                systemBusyPct=load, orderTicksHz=samples)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--compiler', type=Path, default=COMPILER)
    cli.add_argument('--previous', type=Path)
    cli.add_argument('--cc', default='gcc')
    cli.add_argument('--width', type=int, default=640)
    cli.add_argument('--height', type=int, default=360)
    cli.add_argument('--limit', type=int, default=160)
    cli.add_argument('--cycles', type=int, default=3)
    cli.add_argument('--scene', choices=(*SCENES, 'both'), default='both')
    cli.add_argument('--out', type=Path)
    args = cli.parse_args()
    if not (1 <= args.width <= 4096 and 1 <= args.height <= 4096 and
            1 <= args.limit <= 255 and args.cycles >= 0):
        cli.error('dimensions must be in 1..4096, limit in 1..255 and cycles nonnegative')
    if args.out and args.out.exists():
        cli.error('output already exists')
    if Path(args.cc).is_file():
        args.cc = str(Path(args.cc).resolve())
    info = dict(system=platform.system(), machine=platform.machine(), python=platform.python_version(),
                cycles=args.cycles, results={}, sources={f.name: sha256(f.read_bytes()).hexdigest()
                                                       for f in (SOURCE, CONTROL, Path(__file__))})
    with TemporaryDirectory(dir=ROOT/'build', prefix='f64-picture-') as tmp:
        work = Path(tmp)
        programs = prepare(args, work, info)
        for scene, name in enumerate(SCENES):
            if args.scene not in ('both', name):
                continue
            edges = [verify(work, programs, (*dims, scene))
                     for dims in [(1, 1, 1), (17, 13, 255), (64, 33, 63), (65, 31, 64)]]
            target = verify(work, programs, (args.width, args.height, args.limit, scene))
            info['results'][name] = dict(edges=edges, frame=target)
        if args.cycles:
            for result in info['results'].values():
                result['timing'] = measure(work, programs, result['frame'], args.cycles)
    if args.out:
        with args.out.open('x', encoding='utf-8') as stream:
            json.dump(info, stream, indent=2)
            stream.write('\n')
    print(json.dumps(info))


if __name__ == '__main__':
    main()
