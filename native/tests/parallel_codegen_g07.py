"""Independent public-CLI gate for x64 parallel builds.

From native, use python -I -B -S tests/parallel_codegen_g07.py --reference P38
--compiler CANDIDATE --out NEW --objdump PATH. --serial-only in place of
--compiler records only the reference and controls. A working GNU objdump
is required. On Linux the observed compiler also runs under strace.
Repeat --fault-compiler PATH for each available test-only S501 worker probe.
Exit 2 denotes incomplete scheduling or publication observations.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coff import validate_coff
from exports import validate_elf
from parallel_observer_g07 import linux_events, observed, orders, require
from variants import host, prologue, epilogue
from x64_code_growth import elf, pe, production

WIN, LIN = 'windows-x64', 'linux-x64'
CHECKED = """// 결
fn bottom(v:i64)->i64 { if v<0 { return v*3; } return v*5+1; }
@spec { range0:0 15 result:add(x0,3) }
@machine_contract { target:x86_64 max_bytes:32 max_stack:0 max_branches:0 }
fn raised(v:i64)->i64 { return v+3; }
fn main(v:i64)->i64 { return left(v)+right(v)+raised(v)+twice(v); }
fn left(v:i64)->i64 { return bottom(v-7)+later(v); }
fn right(v:i64)->i64 { return bottom(v+1)-later(v+3); }
@spec { range0:0 15 result:mul(x0,2) }
@machine_contract { target:x86_64 max_bytes:32 max_stack:0 max_branches:0 }
fn twice(v:i64)->i64 { return v*2; }
fn later(v:i64)->i64 { if v>6 {return v+5;} return v*7; }
"""


def skew(first, count):
    # Identical call graph and arithmetic, different source placement of live work.
    steps = ''.join('v=(v*7+'+str(i%13+1)+')%8191;\n' for i in range(count))
    bulk = 'fn bulk(x:i64)->i64 { var v=x;\n'+steps+'return v; }\n'
    small = ('fn left(x:i64)->i64 { if x<3 { return x+5; } return x-2; }\n'
             'fn right(x:i64)->i64 { return x*3; }\n'
             'fn bridge(x:i64)->i64 { return bulk(x+1)+left(x); }\n'
             'fn recurse(x:i64)->i64 { if x<1 {return 7;} return x+recurse(x-1); }\n')
    top = 'fn main(x:i64)->i64 { return bulk(x)+bridge(x)+right(x)+recurse(x); }\n'
    return top+(bulk+small if first else small+bulk)


def expected(steps, x):
    if steps is None:
        def bottom(v):
            return v*3 if v < 0 else v*5+1

        def later(v):
            return v+5 if v > 6 else v*7

        return bottom(x-7)+later(x)+bottom(x+1)-later(x+3)+x+3+2*x

    def bulk(v):
        for i in range(steps):
            v = (v*7+i%13+1) % 8191
        return v

    return bulk(x)+bulk(x+1)+(x+5 if x < 3 else x-2)+3*x+7+x*(x+1)//2


def digest(raw):
    return sha256(raw).hexdigest()


def same(actual, reference, label):
    if actual != reference:
        where = next((i for i, (a, b) in enumerate(zip(actual, reference)) if a != b),
                     min(len(actual), len(reference)))
        raise AssertionError((label, 'first difference', where, len(actual), len(reference),
                              digest(actual), digest(reference)))


def denied(check, *args):
    try:
        check(*args)
    except AssertionError:
        return
    raise AssertionError(('accepted invalid control', check.__name__))


def execute(cmd, folder):
    return subprocess.run(cmd, cwd=folder, capture_output=True, input=b'', timeout=60)


def result(proc, code=None):
    require(proc.returncode == int(code is not None) and not proc.stderr,
            (proc.args, proc.returncode, proc.stdout[:300], proc.stderr[:300]))
    report = json.loads(proc.stdout)
    if code:
        require(report.get('ok') is False and report.get('code') == code, report)
    else:
        require(report == {'ok': True}, report)
    return report


def units(folder, source, split):
    folder.mkdir()
    paths = ['module.gy']
    (folder/paths[0]).write_bytes(source.encode('utf8'))
    if split:
        # Keep the same declaration order. A second unit changes diagnostic PCs.
        pos = source.index('fn main') if source == CHECKED else source.index('\nfn ')+1
        require(0 < pos < len(source), 'split position')
        paths = ['first.gy', 'last.gy']
        for name, src in zip(paths, (source[:pos], source[pos:])):
            (folder/name).write_bytes(src.encode('utf8'))
    return paths


def command(cc, verb, paths, target, jobs=None, output='image.exe'):
    opts = [] if jobs is None else ['--jobs', str(jobs)]
    if verb == 'build':
        if len(paths) == 1:
            args = ['build', *opts, *paths, '-o', output]
        else:
            args = ['build-many', *opts, '-o', output, *paths]
    elif verb == 'check':
        args = ['check' if len(paths) == 1 else 'check-many', *paths, '--json']
    elif verb == 'export':
        args = ['check', '--export', 'module.gy', '--json']
    else:
        args = [verb, 'module.gy', '-o', verb]
    return [cc, *args, '--target', target]


def checked_files(folder, target):
    obj, header, proof = (folder/verb for verb in ('object', 'header', 'proof'))
    data, text, report = obj.read_bytes(), header.read_text(encoding='utf8'), json.loads(proof.read_bytes())
    exports = report['exports']
    require([e['symbol'] for e in exports] == ['raised', 'twice'], exports)
    if target == WIN:
        validate_coff(data, report, text)
    else:
        validate_elf(data, report, results={'raised': 16, 'twice': 16})
    leaves = []
    for e, expr in zip(exports, ('add(x0,3)', 'mul(x0,2)')):
        require(e['linkSymbol'] in text and e['arithmetic'] == 'exhaustive'
                and e['spec']['result'] == expr and e['spec']['cases'] == 16
                and e['spec']['evidence'] == 'decoded-x86-64', e)
        start, size = e['offset'], e['proof']['bytes']
        leaf = data[start:start+size]
        require(0 < size <= 32 and leaf.hex() == e['hex'], e)
        leaves.append(leaf)
    return leaves


def image_rows(data, count):
    pe_image = data.startswith(b'MZ')
    regions, rows = pe(data) if pe_image else elf(data)
    require(len(regions) == 1, regions)
    offset, size = regions[0]
    code = data[offset:offset+size]
    starts = [offset+m.start() for m in re.finditer(re.escape(prologue), code)]
    ends = [offset+m.end() for m in re.finditer(re.escape(epilogue), code)]
    require(len(starts) == len(ends) == count, (starts, ends))
    if pe_image:
        require([(a+offset, b+offset) for a, b in rows[-count:]] == list(zip(starts, ends)),
                'unwind entries must describe the emitted functions')
    for i, (start, end) in enumerate(zip(starts, ends)):
        require(start % 32 == 0 and offset <= start < end <= offset+size, (start, end))
        if i:
            require(ends[i-1] <= start, (ends, starts))
    return offset, starts, ends


def instruction_check(tool, image, count, leaves):
    """Decode instruction boundaries externally, then resolve the raw fields by hand."""
    data = image.read_bytes()
    base, starts, ends = image_rows(data, count)
    destinations = set(starts)
    for leaf in leaves:
        matches = [end for end in ends if data.startswith(leaf, end)]
        require(len(matches) == 1 and matches[0]+len(leaf) <= ends[-1], ('leaf', matches))
        destinations.add(matches[0])
    raw = subprocess.check_output([tool, '-D', '-z', '-w', '-b', 'binary', '-mi386:x86-64',
                                   '--start-address='+str(starts[0]), '--stop-address='+str(ends[-1]),
                                   image], timeout=45)
    pc, jumps, calls, boundaries = starts[0], [], [], set()
    for line in raw.splitlines():
        parts = line.split(b'\t')
        if len(parts) < 3 or not parts[0].endswith(b':'):
            continue
        at = int(parts[0][:-1], 16)
        code = bytes.fromhex(parts[1].decode('ascii'))
        require(at == pc and code and data[at:at+len(code)] == code, line)
        boundaries.add(at)
        pc += len(code)
        if (code[0] in (0xe8, 0xe9) and len(code) == 5 or
                len(code) == 6 and code[0] == 15 and 0x80 <= code[1] < 0x90):
            delta, = struct.unpack('<i', code[-4:])
            target = pc + delta
            require(base <= target < ends[-1] and target == int(parts[2].split()[-1], 16), line)
            if code[0] == 0xe8:
                require(target < starts[0] or target in destinations, ('call', at, target))
                calls.append((pc, target))
            else:
                jumps.append(target)
    require(pc == ends[-1] and jumps and set(jumps) <= boundaries, ('branches', pc, ends[-1]))
    require(destinations-set(starts) <= {t for _, t in calls}, 'unreferenced checked leaf')
    require(any(t > pc for pc, t in calls) and any(t < pc for pc, t in calls), calls)
    if not leaves:
        require(any(starts[0] <= t < pc for pc, t in calls), 'no backward user call')
    return dict(entries=starts, ends=ends, rel32Calls=calls, rel32Branches=len(jumps))


def offsets(cc, folder):
    # The release's arithmetic is under test. Python's independent signed
    # packing and arbitrary precision sums provide the expected outcomes.
    code = production({'word_x64.gy': 'x64_wide x64_rel32',
                       'arena.gy': 'K_LAYOUT_BYTES arena_fits arena_end',
                       'link.gy': 'link_status'})
    code += """fn main(kind:i64,a:i64,b:i64,c:i64)->i64 {
    if kind==1 { return link_status(a,b,c); }
    if x64_rel32(a,b) {return 1;} return 0;
}
"""
    paths = units(folder, code, False)
    result(execute(command(cc, 'build', paths, host), folder))
    top, word, edge = (1 << 63)-1, 1 << 32, 1 << 31
    checks = []

    def verify(kind, a, b, c, answer):
        args = [kind, a, b, c]
        p = execute([folder/'image.exe', *map(str, args)], folder)
        require(p.returncode == 0 and not p.stderr and p.stdout.strip() == str(answer).encode(),
                (args, answer, p.stdout, p.stderr))
        checks.append([*args, answer])

    pairs = [(pc, pc+delta) for pc in (0, edge, word+17, top-edge)
             for delta in (-edge-1, -edge, -1, 0, edge-1, edge)]
    pairs.extend([(-1, 0), (0, top), (top, 0), (top, top), (word, 0)])
    for pc, target in pairs:
        try:
            struct.pack('<i', target-pc)
            valid = min(pc, target) >= 0
        except struct.error:
            valid = False
        verify(0, pc, target, 0, int(valid))
    limit = edge//2
    for a, b, c in ((limit, limit-4096, 4095), (limit, limit-4096, 4096),
                    (limit, limit-4096, 4097), (limit+1, 0, 0), (0, top, 1),
                    (edge, edge-4096, 4094), (edge, edge-4096, 4095), (edge, edge-4096, 4096),
                    (0, word, 0), (word, word, 4096), (word, top-word, 0), (word, top-word, 1),
                    (0, -1, 0), (limit, 0, -1)):
        verify(1, a, b, c, 0 if min(a, b, c) >= 0 and a+b+c <= top else 411)
    return checks


def test_build(cc, folder, target, name, steps, split, jobs, reference, tool, row):
    source = CHECKED if steps is None else skew(name != 'back', steps)
    paths = units(folder, source, split)
    image = folder/'image.exe'
    verbs = ['check', 'build']
    if name == 'checked':
        # The CLI's export surface is intentionally serial and takes one joined file.
        verbs.extend(('export', 'object', 'header', 'proof'))
    row['commands'] = []
    for verb in verbs:
        args = command(cc, verb, paths, target, jobs)
        row['commands'].append(list(map(str, args)))
        if jobs and verb == 'build':
            proc, workers = observed(args, folder)
            row['workers'] = workers
            result(proc)
            row['orders'] = orders(workers, jobs, 1 if name == 'checked' else 2)
        else:
            result(execute(args, folder))
    artifacts = {'image.exe': image.read_bytes()}
    if name == 'checked':
        artifacts.update((v, (folder/v).read_bytes()) for v in verbs[-3:])
    row['sha256'] = {v: digest(b) for v, b in artifacts.items()}
    if reference is not None:
        require(artifacts.keys() == reference.keys(), list(artifacts))
        for verb, data in artifacts.items():
            same(data, reference[verb], (folder, verb))
    else:
        leaves = checked_files(folder, target) if name == 'checked' else []
        row['layout'] = instruction_check(tool, image, 7 if leaves else 6, leaves)
    if target == host:
        row['executions'] = []
        for x in (0, 2, 3, 7, 15):
            answer = expected(steps, x)
            proc = execute([image, str(x)], folder)
            require(not proc.returncode and not proc.stderr and proc.stdout.strip() == str(answer).encode(),
                    (image, x, answer, proc.stdout, proc.stderr))
            row['executions'].append([x, answer])
    return artifacts


def rejects(cc, folder, target, label, jobs, baseline, row):
    src, code, reason = {
        'arithmetic': (CHECKED.replace('return v+3;', 'return v+2;'), 'S324', 'spec_mismatch'),
        'budget': (CHECKED.replace('max_bytes:32', 'max_bytes:1', 1), 'S324', 'max_bytes'),
        'syntax': (CHECKED+'fn invalid(\n', 'S201', None),
        'occupied': (CHECKED, 'S503', None)
    }[label]
    paths = units(folder, src, label == 'syntax')
    outputs = ['image.exe', 'object', 'header', 'proof']
    if label == 'occupied':
        for name in outputs:
            (folder/name).write_bytes(b'previous data\n')
    original = {f.name: f.read_bytes() for f in folder.iterdir()}
    verbs = ['build', 'object', 'header', 'proof']
    if label != 'occupied':
        verbs.append('check')
        verbs.append('export')
    logs = {}
    for verb in verbs:
        args = command(cc, verb, paths, target, jobs)
        if jobs and verb == 'build' and label == 'occupied':
            proc, workers = observed(args, folder)
            row['workers'] = workers
            row['orders'] = orders(workers, jobs, 1)
        else:
            proc = execute(args, folder)
        msg = result(proc, code)
        if reason:
            failure = msg['contractFailure']
            require(failure['reason'] == reason, failure)
            if reason == 'spec_mismatch':
                require((failure['inputs'], failure['actual'], failure['expected']) == ([0], 2, 3), failure)
            else:
                require(failure['actual'] > failure['limit'] == 1, failure)
        if label == 'syntax' and verb in ('check', 'build'):
            require(msg['fileIndex'] == 2, msg)
        if baseline is not None:
            same(proc.stdout, baseline[verb], (label, verb, 'diagnostic'))
        logs[verb] = proc.stdout
        require({f.name: f.read_bytes() for f in folder.iterdir() if f.name != 'processes.trace'}
                == original, ('artifact on failure', folder, verb))
    row['diagnostics'] = {verb: json.loads(raw) for verb, raw in logs.items()}
    return logs


def publication(cc, folder, expected_files, jobs, row):
    """Two distinct valid writers contend for one name. Never remove a loser."""
    folder.mkdir()
    target = folder/'shared.exe'
    args = []
    for i, source in enumerate((CHECKED, skew(True, 1100))):
        path = f'input{i}.gy'
        (folder/path).write_bytes(source.encode('utf8'))
        args.append(command(cc, 'build', [path], host, jobs, target.name))
    require(expected_files[0] != expected_files[1], 'indistinguishable writers')
    samples, seen = 0, None
    with subprocess.Popen(args[0], cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as a, \
         subprocess.Popen(args[1], cwd=folder, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as b:
        require(a.poll() is None and b.poll() is None, 'writers did not overlap')
        end = time.monotonic()+60
        while a.poll() is None or b.poll() is None:
            if target.exists():
                require(target.stat().st_size in {len(f) for f in expected_files}, 'partial length')
                now = target.read_bytes()
                require(now in expected_files and (seen is None or now == seen), 'partial or replaced image')
                seen, samples = now, samples+1
            require(time.monotonic() < end, 'writer timeout')
            time.sleep(0.0005)
        procs = [subprocess.CompletedProcess(p.args, p.returncode, *p.communicate()) for p in (a, b)]
    exits = [p.returncode for p in procs]
    require(sorted(exits) == [0, 1], [(p.returncode, p.stdout, p.stderr) for p in procs])
    winner = exits.index(0)
    result(procs[winner])
    result(procs[1-winner], 'S503')
    final = target.read_bytes()
    same(final, expected_files[winner], 'winner bytes')
    require(seen is None or final == seen, 'changed publication')
    require({p.name for p in folder.iterdir()} == {'input0.gy', 'input1.gy', target.name}, 'residue')
    row.update(winner=winner, samplesDuringRun=samples, finalSHA256=digest(final))


def worker_fault(probe, folder, good, row):
    """A G09 test compiler with an externally supplied worker fault.

    Its serial output must first match the real reference. Do not modify
    a compiler, inject a fault, or infer worker rejection from S501 alone.
    """
    paths = units(folder, skew(True, 1100), False)
    row['probe'] = digest(probe.read_bytes())
    image = folder/'image.exe'
    result(execute(command(probe, 'build', paths, host, 1), folder))
    same(image.read_bytes(), good, 'negative compiler serial control')
    for i, name in enumerate(('new.exe', image.name)):
        before = {p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()}
        run_dir = folder/str(i)
        run_dir.mkdir()
        cmd = command(probe, 'build', [folder/paths[0]], host, 2, folder/name)
        # A terminal directory listing alone would miss transient truncation.
        target = folder/name
        checks = 0
        with ThreadPoolExecutor(max_workers=1) as pool:
            task = pool.submit(observed, cmd, run_dir)
            while not task.done():
                if i == 0:
                    require(not target.exists(), ('premature publication', name))
                else:
                    require(target.stat().st_size == len(good), ('truncated previous file', name))
                checks += 1
                time.sleep(0.001)
            proc, workers = task.result()
        require(checks, 'unobserved worker failure')
        row[name] = dict(workers=workers, samples=checks, diagnostic=result(proc, 'S501'))
        require(len(workers) >= 2 and all(w['end'] > w['start'] for w in workers),
                ('missing failed round', workers))
        require({p.name: p.read_bytes() for p in folder.iterdir() if p.is_file()} == before,
                ('published after worker failure', name))
        require(all(p.name == 'processes.trace' for p in run_dir.iterdir()), 'probe residue')


def controls(ref, folder, target):
    """Every control corrupts a private copy, never the compiler or expected bytes."""
    for name, data in ref.items():
        denied(same, data[:-1], data, name)
    proof = json.loads(ref['proof'])
    denied(same, ref['proof']+b' ', ref['proof'], 'raw proof whitespace')
    damaged = bytearray(ref['object'])
    damaged[proof['exports'][0]['offset']] ^= 1
    if target == WIN:
        denied(validate_coff, bytes(damaged), proof, (folder/'header').read_text(encoding='utf8'))
    else:
        denied(partial(validate_elf, results={'raised': 16, 'twice': 16}), bytes(damaged), proof)
    p = dict(pid=41, start=11, end=22, exit=0)
    q = dict(pid=19, start=12, end=21, exit=0)
    require(orders([p, q], 2, 1) == [[1, 0]], 'wrong completion order')
    for trace in ([], [p], [p, p], [p, dict(q, exit=1)], [p, dict(q, start=23, end=24)]):
        denied(orders, trace, 2, 1)
    require(orders([p, dict(q, end=22)], 2, 1) == [None], 'invented order')
    trace = """76 123.123451 execve("/test", [], []) = 0
76 123.123452 fork() = 89
76 123.123453 clone(child_stack=NULL, flags=SIGCHLD) = 81
81 123.123454 +++ exited with 0 +++
89 123.123455 +++ exited with 0 +++
76 123.123456 +++ exited with 0 +++""".splitlines()
    require(orders(linux_events(trace), 2, 1) == [[1, 0]], 'Linux event order')
    denied(linux_events, trace[:-2])
    denied(linux_events, trace[:-1])
    denied(linux_events, trace[:2]+trace[3:])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--reference', type=Path, required=True)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--compiler', type=Path)
    group.add_argument('--serial-only', action='store_true')
    parser.add_argument('--objdump', default='objdump')
    parser.add_argument('--fault-compiler', type=Path, action='append', default=[],
                        help='optional G09 test compiler that must reject a parallel worker with S501')
    args = parser.parse_args()
    if args.serial_only and args.fault_compiler:
        parser.error('--fault-compiler requires --compiler')
    require(__debug__, 'the independent object readers require assertions enabled')
    out, ref = args.out.resolve(), args.reference.resolve(strict=True)
    cc = args.compiler.resolve(strict=True) if args.compiler else None
    tool = shutil.which(args.objdump)
    require(tool, ('GNU objdump unavailable', args.objdump))
    tool = Path(tool).resolve()
    out.mkdir(parents=True)
    report = dict(host=host, reference=digest(ref.read_bytes()), objdump=str(tool),
                  objdumpSHA256=digest(tool.read_bytes()),
                  testFiles={p.name: digest(p.read_bytes()) for p in
                             (Path(__file__), Path(__file__).with_name('parallel_observer_g07.py'))},
                  candidate=digest(cc.read_bytes()) if cc else None, cases=[], notRun=[])
    results, images, changes = report['cases'], {}, {}

    def run(key, fn, *params):
        row = dict(key=key, status='failed')
        results.append(row)
        value = fn(*params, row)
        row['status'] = 'passed'
        return value

    def record(key, fn, *params):
        def wrap(*items):
            value = fn(*items[:-1])
            if value is not None:
                items[-1]['detail'] = value
        run(key, wrap, *params)

    try:
        if not cc:
            report['notRun'].append('all candidate and internal worker checks (explicit serial-only)')
        else:
            help_text = execute([cc, '--help'], out)
            record('worker-interface', require, help_text.returncode == 0 and all(
                (v+' [--jobs N]').encode() in help_text.stdout for v in ('build', 'build-many')),
                'candidate does not advertise --jobs for build and build-many')
        record('reference-offsets', offsets, ref, out/'reference-offsets')
        if cc:
            record('candidate-offsets', offsets, cc, out/'candidate-offsets')
        for target in (WIN, LIN):
            examples = [('checked', None, False), ('checked', None, True),
                        ('front', 1100, False), ('back', 1100, False)]
            # Intermediate workloads exercise near-simultaneous completions.
            # Each command still has its own fixed byte-for-byte reference.
            if target == host:
                examples.extend((f'mid{n}', n, False) for n in (512, 640, 768))
            if cc:
                # Prior builds reject the larger body. Compare the new
                # serial emitter with parallel output for that case.
                examples.append(('body', 1600, False))
            for name, steps, split in examples:
                prefix = target+'-'+name+('-split' if split else '')
                key = prefix+'-ref'
                base = run(key, test_build, cc if name == 'body' else ref, out/key, target, name, steps, split, None, None, tool)
                if name == 'checked' and not split:
                    record(prefix+'-controls', controls, base, out/key, target)
                if target == host and not split and name in ('checked', 'front'):
                    images[name] = base['image.exe']
                if cc:
                    requests = (2, 3, 2, 3, 2, 3) if name.startswith('mid') else (None, 1, 2, 3, 2, 3)
                    for k, jobs in enumerate(requests):
                        key = f'{prefix}-{k}-j{jobs}'
                        run(key, test_build, cc, out/key, target, name, steps, split, jobs, base, tool)
                        for phase, order in enumerate(results[-1].get('orders', [])):
                            if order is not None:
                                changes.setdefault((prefix, jobs, phase), set()).add(tuple(order))
            for label in ('arithmetic', 'budget', 'syntax', 'occupied'):
                prefix = target+'-'+label
                key = prefix+'-ref'
                baseline = run(key, rejects, ref, out/key, target, label, None, None)
                if cc:
                    key = prefix+'-j2'
                    run(key, rejects, cc, out/key, target, label, 2, baseline)
        if cc:
            run('publication', publication, cc, out/'publication', [images['checked'], images['front']], 2)
            if results[-1]['samplesDuringRun'] == 0:
                report['notRun'].append('no in-flight observation of the public name during contention')
            for i, probe in enumerate(args.fault_compiler):
                key = f'fault-{i}'
                run(key, worker_fault, probe.resolve(strict=True), out/key, images['front'])
            report['orderChanges'] = [
                dict(input=key, jobs=n, round=phase, orders=sorted(orders_seen))
                for (key, n, phase), orders_seen in changes.items() if len(orders_seen) > 1]
            if not report['orderChanges']:
                report['notRun'].append('same input, same worker count and same round with different exit orders')
        report['status'] = ('serial-only' if not cc else 'incomplete' if report['notRun'] else 'passed')
    except Exception as exc:
        report.update(status='failed', error=repr(exc))
        raise
    finally:
        summary = dict(status=report['status'], passed=sum(r['status'] == 'passed' for r in results),
                       failed=sum(r['status'] == 'failed' for r in results), notRun=report['notRun'])
        report['summary'] = summary
        (out/'report.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf8')
        print(json.dumps(summary))
    return 2 if report['status'] == 'incomplete' else 0


if __name__ == '__main__':
    sys.exit(main())
