"""Time ordinary byte loops including allocation, initialization and use."""
import argparse
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
compiler = root / 'build' / ('gyeol.exe' if os.name == 'nt' else 'gyeol-linux-x64')
source = root / 'bench/memory.gy'

def command(args):
    p = subprocess.run(args, capture_output=True, text=True, timeout=90)
    if p.returncode:
        raise RuntimeError((args, p.returncode, p.stdout, p.stderr))
    return p.stdout

def expected(n, mode):
    # The byte generator and the index mask repeat every 2048 positions.
    vals = [(i*37 + (i//8) + (i%32 if mode == 1 else 0)) % 256 for i in range(2048)]
    if mode == 2:
        h = 2166136261
        for i in range(n):
            h = ((h ^ vals[i % 2048]) * 16777619) % (1<<32)
        return h
    if mode == 3:
        return n-1
    cutoff = 64+(n&127)
    if mode == 5:
        vals = [x < cutoff for x in vals]
    if mode == 6:
        return n
    if mode == 7:
        vals = [x & 127 for x in vals]
        n //= 2
    if mode == 8:
        vals = [abs((x+128)%256-128) for x in vals]
    if mode == 9:
        vals = [x if x%8 else 0 for x in vals]
    if mode == 10:
        vals = [x < cutoff <= y for x,y in zip(vals, vals[1:]+vals[:1])]
        n -= 1
    return sum(vals)*(n//2048) + sum(vals[:n%2048])

def measure(programs, mode, n, rounds, cycles):
    names = list(programs)
    target = expected(n,mode)*rounds
    raw = {k:[] for k in names}
    order = []
    for i in range(cycles*len(names)):
        row = names[i%len(names):] + names[:i%len(names)]
        if i//len(names) % 2:
            row.reverse()
        order.append(row)
        for name in row:
            lines = command([programs[name],str(n),str(rounds),str(mode)]).splitlines()
            ticks, freq = map(int, lines[1].split())
            if len(lines) != 2 or int(lines[0]) != target or ticks <= 0 or freq <= 0:
                raise AssertionError((name, n, rounds, mode, target, lines))
            raw[name].append([ticks, freq])
    medians = {k:statistics.median(t/f*1000 for t,f in values) for k,values in raw.items()}
    ratios = {k:medians['current']/t for k,t in medians.items() if k!='current'}
    quartiles = {k:statistics.quantiles([t/f*1000 for t,f in values], method='inclusive')
                 for k,values in raw.items()}
    return dict(expected=target, medianMs=medians, currentOver=ratios, quartilesMs=quartiles,
                order=order, ticks=raw)

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--zig',type=Path)
    p.add_argument('--cc',default='cc')
    p.add_argument('--previous',type=Path)
    p.add_argument('--size',type=int,default=1_000_000)
    p.add_argument('--rounds',type=int,default=10)
    p.add_argument('--cycles',type=int,default=2)
    p.add_argument('--out',type=Path)
    args = p.parse_args()
    if not (1 <= args.size <= 16_000_000 and 1 <= args.rounds <= 1000 and args.cycles >= 1):
        p.error('use 1..16000000 bytes, 1..1000 rounds and a positive cycle count')
    cc = [args.zig.resolve(),'cc'] if args.zig else [args.cc]
    version = command([*cc,'--version']).splitlines()[0]
    scalar = (['-fno-vectorize','-fno-slp-vectorize'] if 'clang' in version.lower() or args.zig
              else ['-fno-tree-vectorize'])
    # Disabling vectorization alone can leave several independent scalar
    # accumulators. Keep both controls and record the actual compiler flags.
    flags = {'C-O0':['-O0'],'C-O2':['-O2'],'C-scalar':['-O2',*scalar],
             'C-no-unroll':['-O2',*scalar,'-fno-unroll-loops']}
    info = dict(host=platform.platform(), cCompiler=version, cFlags=flags,
                bytes=args.size, traversals=args.rounds, build={}, results={})
    with tempfile.TemporaryDirectory(dir=root/'build') as directory:
        work = Path(directory)
        programs = {}
        def binary(name):
            programs[name] = work/(name + ('.exe' if os.name == 'nt' else ''))
            return programs[name]
        compilers = {'current':compiler}
        if args.previous:
            compilers['previous'] = args.previous.resolve()
        for name,exe in compilers.items():
            command([exe,'build',source,'-o',binary(name),'--timed'])
            meta = json.loads(command([exe,'inspect',source,'--symbols']))
            info['build'][name] = dict(version=command([exe,'--version']).strip(),
                ir={f['name']:f['machine']['ir'] for f in meta['functions']})
        for name,opts in flags.items():
            command([*cc, '-std=c11','-Wall','-Wextra','-Werror',*opts,
                     root/'bench/memory.c','-o',binary(name)])
        cases=('sum','transform','checksum','find','sumWhile','below','whileMiss',
               'prefixHalf','residual','continue','crossings')
        for mode,key in enumerate(cases):
            info['results'][key] = measure(programs,mode,args.size,args.rounds,args.cycles)
            print(key, json.dumps(info['results'][key]['medianMs'],sort_keys=True))
        if args.out:
            with args.out.open('x',encoding='utf8') as out:
                json.dump(info,out,indent=2)
                out.write('\n')
        else:
            print(json.dumps(info))

if __name__ == '__main__':
    main()
