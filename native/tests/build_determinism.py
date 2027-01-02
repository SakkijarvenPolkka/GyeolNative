"""Compare the Preview 41 affine program across job limits, snapshots and compilers."""
import argparse
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_integrity import linux_children, windows_run
from coff import validate_coff
from exports import validate_elf
from native_integrity import image_check
from parallel_codegen_g07 import command, digest, image_rows, same
from variants import cc, host, invoke, root, dev_success

AFFINE = 'f43d4c8a14f6ac6f140fbbda698a793e477e4d7fdefc1c63293dc41ec68b844f'
EXPORTS = ('check', 'export', 'object', 'header', 'proof')
HIT = dict(cache='hit', invalidated=0, reusedBodies=0, reusedProofs=0)


def observed(args, work):
    if sys.platform == 'win32':
        return windows_run(args, work)
    tool = shutil.which('strace')
    assert tool, 'worker counts require strace on Linux'
    # Count successful launches only. Tiny workers can exit before a sibling's
    # fork returns, causing a kernel restart record with no corresponding PID.
    with TemporaryDirectory(dir=work.parent, prefix='forks-') as directory:
        log = Path(directory)/'child'
        proc = invoke([tool, '-ff', '-qq', '-xx', '-s', '4096', '-z', '-e', 'signal=none',
                       '-e', 'trace=execve,execveat,fork,vfork,clone,clone3', '-o', log, '--', *args], work)
        events = {int(p.suffix[1:]): p.read_text('ascii').splitlines() for p in log.parent.glob('child.*')}
        return proc.stdout, linux_children(events, args[0])


def verify_exports(products, windows):
    obj = products['object']
    header = products['header'].decode('ascii')
    report = json.loads(products['proof'])
    if windows:
        validate_coff(obj, report, header)
    else:
        validate_elf(obj, report, results={'affine': 65536})
    entry, = report['exports']
    assert entry['symbol'] == 'affine' and entry['linkSymbol'] in header, entry
    assert entry['spec']['result'] == 'add(mul(x0,x1),x2)' and entry['spec']['cases'] == 65536
    leaf = bytes.fromhex(entry['hex'])
    for phase in ('cold', 'edit'):
        data = products[phase]
        image_check(data, 'program', windows)
        _, starts, ends = image_rows(data, 2)
        # The second wrapper calls its checked body immediately after its epilogue.
        end = ends[-1]
        assert data.count(leaf) == 1 and data.startswith(leaf, end), phase
        assert any(data[i] == 0xe8 and i+5+int.from_bytes(data[i+1:i+5], 'little', signed=True) == end
                   for i in range(starts[-1], end-4)), phase


def exercise(compiler, target, work, original, trace, *, historical=False):
    windows = target == 'windows-x64'
    suffix = '.exe' if windows else '.elf'
    src = work/'module.gy'
    caches = {n: work/f'{n}.gic' for n in (1, 2)}
    products, workers = {}, {}
    builds = runs = refusals = 0

    def cli(verb, jobs=None, output=None, cache=None):
        args = command(compiler, verb, [src.name], target, jobs, output)
        if not historical:
            args.insert(1, 'dev')
        return args + (['--incremental', cache.name] if cache else [])

    def build(label, value, jobs=None, cache=None, expected=None):
        nonlocal builds, runs
        out = work/(label+suffix)
        assert not out.exists(), out
        args = cli('build', jobs, out.name, cache)
        if trace:
            stdout, count = observed(args, work)
            # Measurement stays serial for this checked leaf. Only resolution uses workers.
            workers[label] = count
            assert count == (2 if jobs == 2 and expected != HIT else 0), (label, count)
        else:
            stdout = invoke(args, work).stdout
        reply = json.loads(stdout)
        want = {'ok': True} if historical else dev_success()
        if cache:
            want['incremental'] = expected
        assert reply == want and reply['ok'] is True, (target, label, reply)
        if cache:
            assert all(type(v) is int for k, v in reply['incremental'].items() if k != 'cache')
        data = out.read_bytes()
        assert data, out
        builds += 1
        if target == host:
            raw = invoke([out], work).stdout
            assert raw.splitlines() == [str(value).encode()], (label, raw)
            runs += 1
        return data

    def reject(data, reason, token, snapshot):
        nonlocal refusals
        src.write_bytes(data)
        start = data.index(token, data.index(b'return') if reason == 'spec_mismatch' else 0)
        for verb in (*EXPORTS, 'build'):
            for jobs in ((None, 1, 2) if verb == 'build' else (None,)):
                key = f'{reason}-{verb}'
                out = work/(f'{key}-{jobs}'+suffix if verb == 'build' else verb)
                args = cli(verb, jobs, out.name, caches.get(jobs))
                raw = invoke(args, work, 1).stdout
                reply = json.loads(raw)
                assert reply['ok'] is False and reply['code'] == 'S324' and not out.exists(), reply
                assert reply['span'] == {'start': start, 'end': start+len(token)}, reply
                failure = reply['contractFailure']
                assert failure['reason'] == reason, reply
                if reason == 'spec_mismatch':
                    assert (failure['inputs'], failure['expected'], failure['actual']) == ([0, 0, 1], 1, -1)
                else:
                    assert failure['limit'] == 1 < failure['actual'], reply
                same(raw, products.setdefault(key, raw), (target, key, jobs))
                for cache in caches.values():
                    same(cache.read_bytes(), snapshot, (key, cache.name))
                refusals += 1

    edited = original.replace(b'12, 3, 5', b'12, 3, 6')
    for phase, data, bias, dirty, proofs in (('cold', original, 5, 2, 0), ('edit', edited, 6, 1, 1)):
        src.write_bytes(data)
        value = 12*3+bias
        plain = products[phase] = build(phase, value)
        written = dict(cache='written', invalidated=dirty, reusedBodies=0, reusedProofs=proofs)
        for jobs, cache in caches.items():
            label = f'{phase}-{jobs}'
            same(build(label, value, jobs), plain, label)
            same(build(label+'-write', value, jobs, cache, written), plain, label+'-write')
        snapshot = caches[1].read_bytes()
        assert snapshot, phase
        same(caches[2].read_bytes(), snapshot, (phase, 'snapshot depends on job limit'))
        if phase == 'edit':
            assert products['cold'] != plain, 'stale image'
            reject(data.replace(b'product + bias', b'product - bias'), 'spec_mismatch', b'-', snapshot)
            reject(data.replace(b'max_bytes: 32', b'max_bytes: 1'), 'max_bytes', b'max_bytes', snapshot)
            src.write_bytes(data)
        for jobs, previous in ((1, 2), (2, 1)):
            label = f'{phase}-hit-{jobs}'
            same(build(label, value, jobs, caches[previous], HIT), plain, label)
            same(caches[previous].read_bytes(), snapshot, label)
        same(src.read_bytes(), data, phase)

    src.write_bytes(original)
    for verb in EXPORTS:
        raw = invoke(cli(verb), work).stdout
        assert json.loads(raw) == ({'ok': True} if historical else dev_success()), (verb, raw)
        if verb in ('object', 'header', 'proof'):
            products[verb] = (work/verb).read_bytes()
    verify_exports(products, windows)
    return products, dict(builds=builds, executions=runs, refusals=refusals,
                          workers=workers if trace else None,
                          sha256={k: digest(v) for k, v in products.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--reference', type=Path, help='also require exact parity with this prior compiler')
    parser.add_argument('--observe-workers', action='store_true', help='require actual child counts')
    args = parser.parse_args()
    if not __debug__ or sys.platform not in ('win32', 'linux'):
        parser.error('requires assertions on Windows or Linux x64')
    original = (root/'examples/affine.gy').read_bytes()
    assert digest(original) == AFFINE, 'expected the unchanged Preview 41 fixture'
    summary = dict(host=host, source=AFFINE)
    baseline = {}
    for role, path in (('reference', args.reference), ('compiler', args.compiler)):
        if path is None:
            continue
        compiler = path.resolve(strict=True)
        result = summary[role] = dict(sha256=digest(compiler.read_bytes()))
        for target in ('linux-x64', 'windows-x64'):
            with TemporaryDirectory(dir=root/'build', prefix='determinism-') as folder:
                products, result[target] = exercise(compiler, target, Path(folder), original, args.observe_workers, historical=role == 'reference')
            if role == 'reference':
                baseline[target] = products
            elif baseline:
                for name, want in baseline[target].items():
                    same(products[name], want, (target, name))
    summary['passed'] = sum(summary['compiler'][target]['builds']
                            for target in ('linux-x64', 'windows-x64'))
    print(json.dumps(summary, sort_keys=True))


if __name__ == '__main__':
    main()
