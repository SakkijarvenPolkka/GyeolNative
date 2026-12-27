"""Matched serial full builds. Each observation starts a fresh native process.

No filesystem cache eviction and no incremental build API. Report all pairs,
including slow runs, and check the executable bytes and actual outputs.
"""
import argparse
import ctypes as ct
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
from time import perf_counter_ns

WIN = sys.platform == 'win32'


def make(lines):
    """One edit changes the result. All helper functions are reachable."""
    groups = math.ceil((lines-2)/1003)
    ops = lines-2-3*groups
    if not 1 <= groups <= ops:
        raise ValueError('need at least six lines')
    text = ['fn main(x:i64,d:i64)->i64{var r=x;']
    text.extend(f'r=f{i}(r,d);' for i in range(groups))
    text.append('return r;}')
    q, extra = divmod(ops, groups)
    for i in range(groups):
        text.append(f'fn f{i}(x:i64,d:i64)->i64{{var r=x;')
        count = q + int(i < extra)
        if i == groups//2:
            text.append('r=r+1;')
            count -= 1
        text.extend(['r=r+d;']*count)
        text.append('return r;}')
    src = ('\n'.join(text)+'\n').encode('ascii')
    assert src.count(b'\n') == lines and src.count(b'r=r+1;') == 1
    return src, src.replace(b'r=r+1;', b'r=r+2;'), ops


def system():
    if WIN:
        idle, kernel, user = [ct.c_uint64() for _ in range(3)]
        if not ct.windll.kernel32.GetSystemTimes(ct.byref(idle),ct.byref(kernel),ct.byref(user)):
            raise OSError('GetSystemTimes')
        return idle.value, kernel.value + user.value
    fields = list(map(int,Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
    return fields[3]+fields[4], sum(fields)


def windows_peak(p):
    class Counters(ct.Structure):
        _fields_ = [('cb',ct.c_uint32), ('faults',ct.c_uint32)] + [
            (k,ct.c_size_t) for k in ('peak','working','peakPaged','paged','peakNP',
                                      'nonpaged','file','peakFile','private')]
    counters = Counters()
    counters.cb = ct.sizeof(counters)
    handle = ct.c_void_p(int(p._handle))
    if not ct.windll.psapi.GetProcessMemoryInfo(handle,ct.byref(counters),counters.cb):
        raise OSError('GetProcessMemoryInfo')
    return counters.peak


def measure(compiler, src, output):
    assert not output.exists()
    args = [compiler, 'build', src.name, '-o', output.name]
    before = system()
    start = perf_counter_ns()
    with subprocess.Popen(args,cwd=src.parent,stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE,stderr=subprocess.STDOUT) as proc:
        # Drain the single output pipe before wait4 to retain per-child rusage.
        if WIN:
            out, _ = proc.communicate()
            elapsed = perf_counter_ns()-start
            peak = windows_peak(proc)
        else:
            out = proc.stdout.read()
            pid, status, usage = os.wait4(proc.pid, 0)
            elapsed = perf_counter_ns()-start
            assert pid == proc.pid
            proc.returncode = os.waitstatus_to_exitcode(status)
            peak = usage.ru_maxrss * 1024
    idle, total = (a-b for a,b in zip(system(),before))
    if proc.returncode or not json.loads(out)['ok']:
        raise RuntimeError((args,proc.returncode,out[:500]))
    assert output.is_file() and peak > 0
    return dict(wallNs=elapsed, peakBytes=peak,
                systemBusyPct=round(100*(1-idle/total),2) if total>0 else None)


def execute(path, ops, change):
    for x, d in [(7,3),(-9,-11)]:
        r = subprocess.run([path,str(x),str(d)],cwd=path.parent,stdin=subprocess.DEVNULL,
                           capture_output=True,timeout=60)
        assert r.returncode == 0 and not r.stderr and int(r.stdout) == x+(ops-1)*d+change, r


def distribution(data):
    median = statistics.median(data)
    result = dict(n=len(data),median=median,min=min(data),max=max(data))
    if len(data)>1:
        q = statistics.quantiles(data,n=4,method='inclusive')
        result.update(q1=q[0],q3=q[2])
    return result


def summarize(records):
    out = {}
    for stage in ('initial','edited'):
        both = [r[stage] for r in records]
        stats = {}
        for key in ('base','next'):
            times = [r[key]['wallNs']/1e6 for r in both]
            stats[key] = dict(wallMs=distribution(times),firstMs=times[0],
                              peakMiB=max(r[key]['peakBytes'] for r in both)/(1<<20))
        ratios = [r['next']['wallNs']/r['base']['wallNs'] for r in both]
        stats['ratio'] = distribution(ratios)
        stats['ratioOfMedians'] = stats['next']['wallMs']['median']/stats['base']['wallMs']['median']
        loads = [r[key]['systemBusyPct'] for r in both for key in ('base','next')
                 if r[key]['systemBusyPct'] is not None]
        stats['busyPct'] = distribution(loads) if loads else None
        out[stage] = stats
    return out

def run():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',type=Path,required=True)
    parser.add_argument('--candidate',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--lines',type=int,required=True)
    parser.add_argument('--pairs',type=int,required=True)
    args = parser.parse_args()
    if not __debug__ or args.pairs < 1 or sys.platform not in ('win32','linux'):
        parser.error('enable assertions and specify a positive pair count on Windows or Linux')
    folder = args.out.resolve()
    folder.mkdir()
    compilers = {'base':args.baseline.resolve(), 'next':args.candidate.resolve()}
    hashes = {key:sha256(path.read_bytes()).hexdigest() for key,path in compilers.items()}
    original, edited, ops = make(args.lines)
    inputs = {'initial':original,'edited':edited}
    header = dict(lines=args.lines,operations=ops,host=sys.platform,cpu=platform.machine(),
                  inputs={k:sha256(v).hexdigest() for k,v in inputs.items()},compilers=hashes,
                  memory='peak working set' if WIN else 'wait4 ru_maxrss',
                  cache='fresh process per full build, OS file caches retained')
    records = []
    src = folder/'input.gy'
    baseline = {}
    with (folder/'pairs.jsonl').open('x',encoding='ascii') as raw:
        for i in range(args.pairs):
            order = ('base','next') if i%2==0 else ('next','base')
            pair = dict(id=i,order=order,initial={},edited={})
            for key in order:
                for change, (stage, source) in enumerate(inputs.items(), 1):
                    src.write_bytes(source)
                    name = f'{i:04}-{key}-{change}'+('.exe' if WIN else '')
                    exe = folder/name
                    row = measure(compilers[key],src,exe)
                    row['bytes'] = exe.stat().st_size
                    row['sha256'] = sha256(exe.read_bytes()).hexdigest()
                    assert baseline.setdefault(stage,row['sha256']) == row['sha256'], (key,i,row)
                    execute(exe,ops,change)
                    pair[stage][key] = row
            assert baseline['initial'] != baseline['edited']
            raw.write(json.dumps(pair)+'\n')
            raw.flush()
            records.append(pair)
    assert hashes == {k:sha256(v.read_bytes()).hexdigest() for k,v in compilers.items()}
    # Keep both sources and all raw observations with the verified products.
    (folder/'original.gy').write_bytes(original)
    summary = dict(**header,pairs=len(records),outputs=baseline,metrics=summarize(records))
    with (folder/'report.json').open('x',encoding='ascii') as f:
        json.dump(summary,f,indent=2)
    print(json.dumps(summary))


if __name__ == '__main__':
    run()
