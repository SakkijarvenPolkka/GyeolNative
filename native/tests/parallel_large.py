"""Compare hosted builds across the compact function-ID boundary.

Use a released pre-certification serial issuer and a current native compiler.
For an additional unpinned comparison with a seed-built current issuer,
use --reference-mode dev. Pinned runs always use the published serial issuer.
The candidate always uses dev build. Use --full for release evidence or
--smoke N for a rehearsal with an independently verified receipt and compiler
digest. An unpinned --functions run can only serve as a development check.
The existing independent observer must see both complete rounds.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from parallel_codegen_g07 import LIN, WIN, command, digest, execute, result, same
from parallel_observer_g07 import observed, orders, require
from variants import host


def program(count):
    # The heap order keeps every function reachable. Unequal weights
    # distinguish the left and right subtrees even when x is zero.
    for i in range(1, count+1):
        name = 'main' if i == 1 else f'f{i}'
        if 2*i > count:
            body = f'if x<0{{return {i}-x;}}return {i}+x;'
        else:
            right = f'+2*f{2*i+1}(x)' if 2*i < count else ''
            body = f'return f{2*i}(x){right}+{i};'
        yield f'fn {name}(x:i64)->i64{{{body}}}\n'


def expected(count, x):
    # A node is counted twice for each right edge on the path from
    # the root. Its binary index encodes that path after the leading 1.
    return sum((i + (abs(x) if i > count//2 else 0)) << (i.bit_count()-1)
               for i in range(1, count+1))


def pinned(path, wanted):
    raw = path.read_bytes()
    require(digest(raw) == wanted, ('digest mismatch', str(path)))
    return raw


def wire(proc, expected_reply):
    """Compare the original stdout. Never rewrite an argument or strip a JSON field."""
    require(proc.returncode == 0 and proc.stderr == b'', (proc.args, proc.returncode, proc.stderr))
    require(proc.stdout in (expected_reply + b'\n', expected_reply + b'\r\n'), proc.stdout)
    return proc.stdout.decode('ascii')


def evaluate(image, inputs):
    answers = {}
    for x, value in inputs.items():
        p = execute([image, str(x)], image.parent)
        wire(p, str(value).encode('ascii'))
        answers[str(x)] = int(p.stdout)
    return answers


def schedule(children, jobs):
    # The existing test requires a measurement round and a resolution round.
    finish = orders(children, jobs, 2)
    common = []
    for i in range(0, len(children), jobs):
        batch = children[i:i+jobs]
        common.append(min(w['end'] for w in batch) - max(w['start'] for w in batch))
    return dict(workers=children, orders=finish, commonTicks=common)


def baseline(args, ref, cc, source, inputs):
    """A qualification run needs an independent receipt and both tool hashes."""
    if not args.verification:
        return None
    release = json.loads(pinned(args.verification, args.verification_sha256))
    lock = release['hosts'][host]['workers']
    require(release['ok'] is True and lock['host'] == host and lock['complete'] is True
            and lock['passed'] is True and not lock['workerMismatches'], 'incomplete baseline')
    require(lock['reference'] != args.compiler_sha256, 'independent serial issuer required')
    pinned(ref, lock['reference'])
    pinned(cc, args.compiler_sha256)
    plan = [(s['target'], s['requested']) for s in lock['schedules']]
    require(plan == [(t, j) for t in (LIN, WIN) for j in range(1, 5)], plan)
    require(len(inputs) == len(lock['answer']) and
            {str(k) for k in inputs} == set(lock['answer']), 'reference input coverage')
    if args.full:
        require(args.functions == lock['functions'] and digest(source) == lock['source'], 'source drift')
        require({str(k): v for k, v in inputs.items()} == lock['answer'], 'arithmetic drift')
    else:
        require(args.functions < lock['functions'], 'use --full for the locked workload')
    return lock


def save(folder, args, proc, row, reply):
    row.update(argv=[args[0].name, *args[1:]], exit=proc.returncode)
    (folder/'stdout').write_bytes(proc.stdout)
    (folder/'stderr').write_bytes(proc.stderr)
    row['stdout'] = wire(proc, reply)
    row['stderr'] = proc.stderr.decode('ascii')


# Preserve the published full-run preflight before each reference or
# candidate launch. The host scheduler can still decline excess workers.
def resources(row, reserve, full):
    if full:
        reserve = max(reserve, 2064)
    if sys.platform == 'win32':
        import ctypes
        mem = (ctypes.c_ulonglong * 8)()
        mem[0] = ctypes.sizeof(mem)
        require(ctypes.windll.kernel32.GlobalMemoryStatusEx(mem), 'cannot measure available memory')
        row['availableMiB'] = mem[2] >> 20
        row['commitMiB'] = mem[4] >> 20
        if full:
            require(row['commitMiB'] >= 3400, ('insufficient commit headroom', row))
    else:
        line = next(s for s in Path('/proc/meminfo').read_text().splitlines() if s.startswith('MemAvailable:'))
        row['availableMiB'] = int(line.split()[1]) >> 10
    require(row['availableMiB'] >= reserve, ('insufficient available memory', reserve, row))


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument('--reference', type=Path, required=True)
    cli.add_argument('--reference-mode', choices=('legacy', 'dev'), default='legacy')
    cli.add_argument('--compiler', type=Path, required=True)
    cli.add_argument('--out', type=Path, required=True)
    count = cli.add_mutually_exclusive_group()
    count.add_argument('--functions', type=int)
    count.add_argument('--smoke', type=int)
    count.add_argument('--full', action='store_true')
    cli.add_argument('--verification', type=Path)
    cli.add_argument('--verification-sha256')
    cli.add_argument('--compiler-sha256', help='digest from the independent compiler rebuild')
    cli.add_argument('--reserve-mib', type=int, default=0, help='stop before a build if free RAM falls below this value')
    args = cli.parse_args()
    pins = (args.verification, args.verification_sha256, args.compiler_sha256)
    if (args.full or args.smoke is not None) != all(bool(v) for v in pins) or (any(pins) and not all(pins)):
        cli.error('use --full or --smoke N with all three verification and compiler pin options')
    if any(pins) and args.reference_mode != 'legacy':
        cli.error('pinned runs require the released reference and its original response')
    if args.functions is None:
        args.functions = args.smoke if args.smoke is not None else 70_000
    if args.reserve_mib < 0:
        cli.error('reserve cannot be negative')
    if args.functions < 4 or not __debug__:
        cli.error('enable assertions and use at least four functions for four workers')
    ref = args.reference.resolve(strict=True)
    cc = args.compiler.resolve(strict=True)
    root = args.out.resolve()
    root.mkdir(parents=True)
    inputs = {x: expected(args.functions, x) for x in (-19, 0, 2, 137)}
    source = ''.join(program(args.functions)).encode('ascii')
    path = 'module.gy'
    (root/path).write_bytes(source)
    lock = baseline(args, ref, cc, source, inputs)
    scope = 'full-host' if args.full else 'smoke' if lock else 'development'
    report = dict(host=host, functions=args.functions, source=digest(source),
                  reference=digest(ref.read_bytes()), compiler=digest(cc.read_bytes()), cases=[],
                  scope=scope, certified=False, complete=False, inputs=list(inputs), serial=[],
                  baseline=args.verification_sha256, tickUnit=lock['tickUnit'] if lock else None)
    dev = b'{"ok":true,"certified":false,"mode":"development"}'
    try:
        for target in (LIN, WIN):
            serial = dict(target=target)
            report['serial'].append(serial)
            original = root/(target+'-serial')
            original.mkdir()
            (original/path).write_bytes(source)
            cmd = command(ref, 'build', [path], target)
            if args.reference_mode == 'dev':
                cmd.insert(1, 'dev')
            resources(serial, args.reserve_mib, args.full)
            proc = execute(cmd, original)
            if args.reference_mode == 'dev':
                save(original, cmd, proc, serial, dev)
            else:
                result(proc)
                save(original, cmd, proc, serial, b'{"ok":true}')
            require((original/path).read_bytes() == source, 'serial source changed')
            plain = original/'image.exe'
            require(plain.is_file() and not plain.is_symlink(), plain)
            serial_bytes = plain.read_bytes()
            require(serial_bytes, 'empty serial artifact')
            # Retain the original public audit path alongside per-command evidence.
            with (root/(target+'-serial.exe')).open('xb') as copy:
                copy.write(serial_bytes)
            serial.update(bytes=len(serial_bytes), sha256=digest(serial_bytes))
            if args.full:
                require(serial['sha256'] == lock['artifactHashes'][target], ('serial drift', target))
            for jobs in range(1, 5):
                folder = root/f'{target}-{jobs}'
                folder.mkdir()
                (folder/path).write_bytes(source)
                cmd = command(cc, 'build', [path], target, jobs)
                cmd.insert(1, 'dev')
                row = dict(target=target, jobs=jobs)
                report['cases'].append(row)
                resources(row, args.reserve_mib, args.full)
                proc, children = observed(cmd, folder)
                row['workers'] = children
                save(folder, cmd, proc, row, dev)
                require((folder/path).read_bytes() == source, ('changed source', target, jobs))
                image = folder/'image.exe'
                require(image.is_file() and not image.is_symlink(), image)
                data = image.read_bytes()
                same(data, serial_bytes, (target, jobs))
                row.update(bytes=len(data), sha256=digest(data), byteEqual=True)
                if target == host:
                    row['outputs'] = evaluate(image, inputs)
                row.update(schedule(children, jobs))
                print(json.dumps(row), flush=True)
        pinned(cc, report['compiler'])
        pinned(ref, report['reference'])
        require([(r['target'], r['jobs']) for r in report['cases']] ==
                [(t, j) for t in (LIN, WIN) for j in range(1, 5)], 'missing builds')
        report['complete'] = True
    except Exception as error:
        report['error'] = str(error)[:800]
        raise
    finally:
        (root/'report.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf8')
    print(json.dumps(dict(passed=len(report['cases']), host=host, functions=args.functions, scope=scope,
                          source=report['source'], workers=[len(r['workers']) for r in report['cases']],
                          executions=sum(len(r.get('outputs', {})) for r in report['cases']))))


if __name__ == '__main__':
    main()
