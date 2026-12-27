"""Check complete x64 function sizes around 64 and 128 KiB using a real ABI call."""
from pathlib import Path
import argparse
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from abi_stage1_g10 import digest, execute, function_spans
from variants import host


SMALL = 64*1024
LIMIT = 128*1024
TARGETS = ('windows-x64', 'linux-x64')


def source(target, shapes):
    library = 'WS2_32.dll' if target == 'windows-x64' else 'libc.so.6'
    lines = [f'@extern("{library}","htonl") fn swap(x:u32)->u32;',
             'struct Frame @layout(16,8){tag:u8,size:u32,handle:i64}',
             '@unsafe fn main(x:i64)->i64{return step0(x,sizeof(Frame)*1048576);}']
    for i, (calls, adds, increments) in enumerate(shapes):
        body = 'r=r+swap(k);'*calls+'r=r+k;'*adds+'r=r+1;'*increments
        lines.append(f'@unsafe fn step{i}(s:i64,k:i64)->i64{{var r=s;{body}return r;}}')
    return ('\n'.join(lines)+'\n').encode()


def emit(compiler, cwd, target, content, row, reject=False):
    cwd.mkdir(parents=True)
    (cwd/'frame.gy').write_bytes(content)
    app = cwd/('probe.exe' if target == TARGETS[0] else 'probe.elf')
    row['inputSHA256'] = digest(cwd/'frame.gy')
    for name, args in [('build', ['-o', app.name]), ('check', ['--json']), ('inspect', ['--json'])]:
        status, stdout, stderr = execute(cwd, compiler, [name, 'frame.gy', *args, '--target', target], name)
        row[name] = status
        assert not stderr, stderr
        data = json.loads(stdout)
        if reject:
            assert not app.exists(), ('unexpected executable', app)
            assert status['exit'] == 1 and not data['ok'] and data['code'] == 'S405', (
                status, stdout[:340])
            row[name]['error'] = data['code']
        else:
            assert status['exit'] == 0 and data['ok'] and app.is_file(), (status, stdout[:340])
    if reject:
        return None, None
    assert data['target'] == target
    row['appSHA256'] = digest(app)
    spans = function_spans(app.read_bytes(), target, data)
    row['functions'] = {name: b-a for name, (a, b) in spans.items()}
    return app, row['functions']


def calibrate(compiler, work, target, row):
    # Derive actual instruction costs from the released compiler on each
    # target. Use two independent additions to cover all byte residues.
    # Stay in the same lowering path as the boundary functions. Small
    # bodies can keep a register live over consecutive additions, whereas
    # the P37 fallback past the IR budget emits longer memory operations.
    samples = (1500, 1501, 1650)
    shapes = [(n, a, b) for n in samples for a, b in ((0, 0), (1, 0), (0, 1))]
    _, sizes = emit(compiler, work, target, source(target, shapes), row)
    base = sizes['step0']
    call = sizes['step3']-base
    add = sizes['step1']-base
    increment = sizes['step2']-base
    fixed = base-samples[0]*call
    costs = fixed, call, add, increment
    assert min(costs) > 0
    for i, (n, a, b) in enumerate(shapes):
        assert sizes[f'step{i}'] == fixed+n*call+a*add+b*increment
    return costs


def shape(size, costs):
    fixed, call, add, increment = costs
    for n in range((size-fixed)//call, 0, -1):
        remainder = size-fixed-n*call
        for a in range(remainder//add+1):
            b, rem = divmod(remainder-a*add, increment)
            if rem == 0:
                return n, a, b
    raise ValueError(('unreachable size', size, costs))


def run_case(target, size, costs, baseline, candidate, work, row):
    counts = shape(size, costs)
    row['shape'] = counts
    code = source(target, [counts])
    if size <= SMALL:
        ref, lengths = emit(baseline, work/'p37', target, code, row.setdefault('p37', {}))
        assert lengths['step0'] == size, lengths
    trial = row.setdefault('candidate', {})
    app, lengths = emit(candidate, work/'candidate', target, code, trial, size > LIMIT)
    if size > LIMIT:
        return
    assert lengths['step0'] == size and max(lengths.values()) == size, lengths
    if size <= SMALL:
        assert ref.read_bytes() == app.read_bytes(), ('small image changed', target, size)
        for verb in ('build', 'check', 'inspect'):
            assert (ref.parent/(verb+'.stdout')).read_bytes() == (app.parent/(verb+'.stdout')).read_bytes(), verb
        row['p37Equal'] = True
    if target != host:
        return
    n, a, b = counts
    # htonl(0x01000000) is 1 on our little-endian x64 targets.
    for label, exe in [('candidate', app)]+([('p37', ref)] if size <= SMALL else []):
        for x in (-2**32-1, 0, 2**31):
            key = 'run'+str(x)
            status, stdout, stderr = execute(exe.parent, exe, [str(x)], key)
            row[label][key] = status
            wanted = x+n+a*2**24+b
            assert not status['exit'] and not stderr and int(stdout) == wanted, (
                target, size, x, wanted, stdout, stderr)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path, required=True)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    baseline = args.baseline.resolve(strict=True)
    candidate = args.compiler.resolve(strict=True)
    out = args.out.resolve()
    out.mkdir()
    result = dict(host=host, baseline=digest(baseline), compiler=digest(candidate),
                  calibration={}, cases={}, failures=[])
    for target in TARGETS:
        record = result['calibration'][target] = {}
        costs = calibrate(baseline, out/target/'calibrate', target, record)
        record['costs'] = costs
        for boundary in (SMALL, LIMIT):
            for delta in (-1, 0, 1):
                size = boundary+delta
                key = f'{target}/{size}'
                row = result['cases'][key] = dict(ok=False)
                try:
                    run_case(target, size, costs, baseline, candidate, out/key, row)
                    row['ok'] = True
                except (AssertionError, KeyError, OSError, ValueError) as err:
                    row['problem'] = repr(err)[:1000]
                    result['failures'].append(key)
                    print(key, row['problem'][:300], file=sys.stderr, flush=True)
                (out/'report.json').write_bytes((json.dumps(result, indent=2)+'\n').encode())
    assert digest(baseline) == result['baseline'] and digest(candidate) == result['compiler']
    result['ok'] = not result['failures']
    (out/'report.json').write_bytes((json.dumps(result, indent=2)+'\n').encode())
    print(json.dumps(dict(cases=len(result['cases']), failures=result['failures'], host=host,
                          compiler=result['compiler'])))
    return int(not result['ok'])


if __name__ == '__main__':
    raise SystemExit(main())
