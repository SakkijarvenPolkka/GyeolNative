"""Check real imports, a callback and a constant table as hosted code crosses 4 MiB."""
from pathlib import Path
import argparse
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from abi_stage1_g10 import digest, execute, function_spans
from abi_body_g10 import SMALL, TARGETS, shape
from foreign import audit
from variants import host, root

LIMIT = 4*1024*1024
COUNT = 80
TABLE = [-2**63, -2**31, 2**24, 2**31-1, 2**31, 2**32-1, 2**32, 2**63-1]


def program(target, shapes):
    library = 'WS2_32.dll' if target == 'windows-x64' else 'libc.so.6'
    support = (root/'examples/ffi'/('thread-'+target.split('-')[0]+'.gy')).read_text('utf8')
    lines = ['const N=['+','.join(map(str, TABLE))+'];',
             'struct Header @layout(16,8){kind:u8,size:u32,handle:i64}',
             f'@extern("{library}","htonl") fn swap(x:u32)->u32;', support,
             '@callback fn worker(p:*mut i64)->i64{p[0]=swap(p[0]);return 0;}',
             '@unsafe fn main(x:i64)->i64{let storage=bytes(40);',
             'let data=ptr(*mut i64,addr(storage));let k=sizeof(Header)*1048576;',
             'data[0]=k;run_worker(addr(worker),data,ptr(*mut i64,addr(storage)+32));',
             'assert(data[0]==1);var r=x+data[0];']
    lines += [f'r=step{i}(r,k);' for i in range(len(shapes))]
    lines.append('return r;}')
    for i, (loads, calls, adds, inc) in enumerate(shapes):
        body = 'r=r+swap(k);'*calls+'r=r+array_find(N,k);'*loads+'r=r+k;'*adds+'r=r+1;'*inc
        lines.append(f'@unsafe fn step{i}(s:i64,k:i64)->i64{{var r=s;{body}return r;}}')
    return '\n'.join(lines)


def invoke(compiler, folder, target, text, row):
    folder.mkdir(parents=True)
    (folder/'input.gy').write_bytes(text.encode())
    row['input'] = digest(folder/'input.gy')
    exe = folder/('program.exe' if target == TARGETS[0] else 'program.elf')
    status, stdout, stderr = execute(folder, compiler,
        ['build', 'input.gy', '-o', exe.name, '--target', target], 'build')
    row['build'] = status
    assert status['exit'] == 0 and not stderr and json.loads(stdout)['ok'], (status, stderr, stdout[:320])
    raw = exe.read_bytes()
    row['output'] = digest(exe)
    libs = {}
    for lib, sym in re.findall(r'@extern\("([^"]+)","([^"]+)"\)', text):
        libs.setdefault(lib, []).append(sym)
    audit(raw, target, list(libs.items()))
    status, stdout, stderr = execute(folder, compiler, ['inspect', 'input.gy', '--json', '--target', target], 'inspect')
    row['inspect'] = status
    assert status['exit'] == 0 and not stderr, (status, stderr, stdout[:320])
    return exe, function_spans(raw, target, json.loads(stdout))


def calibrate(compiler, work, target, row):
    samples = [(loads, 1, 0, 0) for loads in (350, 375, 400, 425, 440)]
    tails = [(0, 1500, 0, 0), (0, 1501, 0, 0), (0, 1500, 1, 0), (0, 1500, 0, 1)]
    shapes = samples+tails+[(1, 1, 0, 0)]*(COUNT+1-len(samples)-len(tails))
    _, spans = invoke(compiler, work, target, program(target, shapes), row)
    start = spans['main'][0]-24*1024
    assert start == (1024 if target == TARGETS[0] else 32768)
    prefix = spans['step0'][0]-start
    lengths = [spans[f'step{i}'][1]-spans[f'step{i}'][0] for i in range(len(samples)+len(tails))]
    base, following, add, inc = lengths[-4:]
    call = following-base
    costs = base-1500*call, call, add-base, inc-base
    assert min(costs) > 0
    row.update(prefix=prefix, sizes=lengths, costs=costs)
    return start, prefix, list(zip(samples, lengths[:len(samples)])), costs


def plan(size, prefix, options, costs):
    # Only the last function can end off the 32-byte entry boundary.
    # Interpolate by mixing whole, independently measured lookup functions.
    choices = []
    for left, n in options:
        for right, m in options:
            if m <= n or m > SMALL:
                continue
            for i in range(COUNT+1):
                tail = size-prefix-i*((n+31)//32*32)-(COUNT-i)*((m+31)//32*32)
                if 55000 <= tail < SMALL:
                    choices.append((abs(60000-tail), tail, [left]*i+[right]*(COUNT-i)))
    _, tail, items = min(choices)
    return items+[(0, *shape(tail, costs))], tail


def check(compiler, folder, target, size, settings, row):
    start, prefix, options, costs = settings
    shapes, tail = plan(size, prefix, options, costs)
    text = program(target, shapes)
    exe, spans = invoke(compiler, folder, target, text, row)
    begin, end = spans[f'step{COUNT}']
    maximum = max(b-a for a, b in spans.values())
    row.update(live=end-start, tailBytes=end-begin, maxFunctionBytes=maximum)
    assert spans['step0'][0]-start == prefix and end-begin == tail
    assert end == max(b for a, b in spans.values()) and end-start == size and maximum <= SMALL, row
    if target == host:
        k = 16*1048576
        delta = 1+sum(loads*TABLE.index(k)+calls+adds*k+inc for loads, calls, adds, inc in shapes)
        for x in (-2**63, -2**32-1, 0, 2**63-1):
            label = 'run'+str(x)
            status, stdout, stderr = execute(folder, exe, [str(x)], label)
            row[label] = status
            wanted = (x+delta+2**63) % 2**64-2**63
            assert status['exit'] == 0 and not stderr and int(stdout) == wanted, (x, wanted, status, stderr, stdout)
    return exe


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    out = args.out.resolve()
    out.mkdir()
    reference = args.baseline.resolve(strict=True)
    cc = args.compiler.resolve(strict=True)
    result = dict(host=host, baseline=digest(reference), compiler=digest(cc),
                  calibration={}, rows={}, failures=[])
    for target in TARGETS:
        cal = result['calibration'][target] = {}
        settings = calibrate(reference, out/target/'measure', target, cal)
        for size in (LIMIT-1, LIMIT, LIMIT+1):
            key = f'{target}/{size}'
            row = result['rows'][key] = dict(ok=False)
            print(key, flush=True)
            try:
                if size <= LIMIT:
                    old = check(reference, out/key/'p37', target, size, settings, row.setdefault('p37', {}))
                new = check(cc, out/key/'candidate', target, size, settings, row.setdefault('candidate', {}))
                if size <= LIMIT:
                    assert new.read_bytes() == old.read_bytes()
                    for name in ('input.gy', 'build.stdout', 'inspect.stdout'):
                        assert (old.parent/name).read_bytes() == (new.parent/name).read_bytes(), name
                    row['p37Equal'] = True
                row['ok'] = True
            except (AssertionError, KeyError, OSError, ValueError) as error:
                result['failures'].append(key)
                row['problem'] = repr(error)[:1000]
                print(key, row['problem'][:280], file=sys.stderr, flush=True)
            (out/'report.json').write_bytes((json.dumps(result, indent=2)+'\n').encode())
    assert digest(reference) == result['baseline'] and digest(cc) == result['compiler']
    result['ok'] = not result['failures']
    (out/'report.json').write_bytes((json.dumps(result, indent=2)+'\n').encode())
    print(json.dumps(dict(cases=len(result['rows']), failures=result['failures'], compiler=result['compiler'])))
    return int(not result['ok'])


if __name__ == '__main__':
    raise SystemExit(main())
