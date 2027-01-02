"""Exercise a two-file arithmetic sweep through build-many and a private cache."""
import argparse
from itertools import product
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_determinism import AFFINE, EXPORTS, HIT, observed
from coff import validate_coff
from exports import validate_elf
from g15_binary_formats import read, spans
from incremental_g03_audit import snapshot
from native_integrity import image_check
from parallel_codegen_g07 import command, digest, image_rows, same
from variants import cc, host, invoke, root, dev_success

UNITS = ['main.gy', 'module.gy']
CASES = 32 * 32 * 64
CALLER = b"""fn main()->unit {
    for x in 0..32 {
        for y in 0..32 {
            for z in 0..64 { print(affine(x, y, %6s)); }
        }
    }
}
"""


def fixture():
    original = (root/'examples/affine.gy').read_bytes()
    assert digest(original) == AFFINE
    leaf = original.split(b'fn main')[0].replace(
        b'add(mul(x0, x1), x2)', b'min(add(mul(x0, x1), x2), 1024)')
    leaf = leaf.replace(b'result:', b'work:7 proof:exhaustive result:')
    return '\ufeff// 결 산술\r\n'.encode() + leaf.replace(b'\n', b'\r\n')


def answers(reverse):
    # The caller varies z fastest. Reversing z preserves the sum and histogram.
    biases = range(63, -1, -1) if reverse else range(64)
    return b''.join(f'{x*y+z}\n'.encode() for x, y, z in product(range(32), range(32), biases))


def replace_input(path, data):
    # Only content changes. A timestamp or size shortcut must miss this edit.
    prior = path.stat()
    assert prior.st_size == len(data)
    path.write_bytes(data)
    os.utime(path, ns=(prior.st_atime_ns, prior.st_mtime_ns))
    assert path.stat().st_mtime_ns == prior.st_mtime_ns


def verify_image(image, windows, leaf):
    # Include file-backed data after the code. Both hosted fixtures have no overlay.
    image_check(image, 'program', windows)
    if windows:
        pe, = read(image, 60, 'I')
        count, optional = read(image, pe+6, 'H12xH')
        table = pe + 24 + optional
        ranges = [read(image, table+40*i+16, 'II')[::-1] for i in range(count)]
    else:
        table, = read(image, 32, 'Q')
        width, count = read(image, 54, 'HH')
        ranges = [read(image, table+width*i+8, 'Q16xQ') for i in range(count)
                  if read(image, table+width*i, 'I') == (1,)]
    assert spans(ranges, len(image)) == len(image), 'unexpected image suffix'
    _, _, ends = image_rows(image, 2)
    start = ends[-1]
    same(image[start:start+len(leaf)], leaf, 'exported leaf')


def verify_export(files, target):
    report = json.loads(files['proof'])
    header = files['header'].decode('ascii')
    if target == 'linux-x64':
        validate_elf(files['object'], report, results={'affine': CASES})
    else:
        validate_coff(files['object'], report, header)
    entry, = report['exports']
    assert entry['symbol'] == 'affine' and entry['linkSymbol'] in header
    assert entry['arithmetic'] == 'exhaustive' and entry['spec']['cases'] == CASES
    assert entry['spec']['domain'] == 'inputRanges' and entry['spec']['evidence'] == 'decoded-x86-64'
    assert entry['spec']['result'] == 'min(add(mul(x0,x1),x2),1024)'
    assert [(r['argument'], r['min'], r['max']) for r in entry['inputRanges']] == [
        (0, 0, 31), (1, 0, 31), (2, 0, 63)]
    leaf = bytes.fromhex(entry['hex'])
    proof = entry['proof']
    assert 0 < len(leaf) == proof['bytes'] <= proof['maxBytes'] == 32
    assert proof['maxBranches'] == proof['branches'] == proof['stackBytes'] == 0
    for label in ('original', 'reverse', 'restore'):
        verify_image(files[label], target == 'windows-x64', leaf)


def exercise(compiler, target, work, trace, *, historical=False):
    caller, module = (work/name for name in UNITS)
    source = fixture()
    caller.write_bytes(CALLER % b'z')
    module.write_bytes(source)
    cache = work/'project.gic'
    suffix = '.exe' if target == 'windows-x64' else '.elf'
    files, workers = {}, {}
    builds = runs = refusals = 0

    def cli(verb, jobs=None, output=None, state=None):
        args = command(compiler, verb, UNITS, target, jobs, output)
        if not historical:
            args.insert(1, 'dev')
        return args + (['--incremental', state.name] if state else [])

    def build(label, expected, jobs=None, state=None, stats=None):
        nonlocal builds, runs
        out = work/(label+suffix)
        assert not out.exists()
        args = cli('build', jobs, out.name, state)
        if trace:
            raw, count = observed(args, work)
            workers[label] = count
            assert count == (2 if jobs == 2 and stats != HIT else 0), (label, count)
        else:
            raw = invoke(args, work).stdout
        reply = json.loads(raw)
        want = {'ok': True} if historical else dev_success()
        if state:
            want['incremental'] = stats
        assert reply == want and reply['ok'] is True, (label, reply)
        if state:
            assert all(type(v) is int for k, v in reply['incremental'].items() if k != 'cache')
        builds += 1
        if target == host:
            got = invoke([out], work).stdout.replace(b'\r\n', b'\n')
            same(got, expected, (target, label, 'ordered answers'))
            runs += 1
        return out.read_bytes()

    def reject(label, bad, expected):
        nonlocal refusals
        replace_input(module, bad)
        token = b'spec' if label == 'budget' else b'+'
        start = bad.index(token, 0 if label == 'budget' else bad.index(b'return'))
        line = bad[:start].count(b'\n') + 1
        column = start - bad.rindex(b'\n', 0, start)
        before = snapshot(cache)
        paths = set(work.iterdir())
        for verb in (*EXPORTS, 'build'):
            options = [(None, None), (2, None), (1, cache), (2, cache)] if verb == 'build' else [(None, None)]
            for jobs, state in options:
                key = label+'-'+verb
                args = cli(verb, jobs, key+suffix, state)
                raw = invoke(args, work, 1).stdout
                info = json.loads(raw)
                assert info['ok'] is False and info['code'] == 'S324', info
                if verb in ('check', 'build'):
                    assert info['fileIndex'] == 2, info
                assert (info['line'], info['column']) == (line, column), info
                assert info['offset'] == start and info['span'] == dict(start=start, end=start+len(token)), info
                assert expected.items() <= info['contractFailure'].items(), info
                same(raw, files.setdefault(key, raw), (key, jobs))
                assert snapshot(cache) == before and set(work.iterdir()) == paths, key
                assert module.read_bytes() == bad, key
                refusals += 1
        replace_input(module, source)

    initial = None
    for label, jobs, next_jobs in (('original', 2, 1), ('reverse', 1, 2), ('restore', 2, 1)):
        reverse = label == 'reverse'
        text = CALLER % (b'63 - z' if reverse else b'z')
        replace_input(caller, text)
        expected = answers(reverse)
        assert json.loads(invoke(cli('check'), work).stdout) == ({'ok': True} if historical else dev_success())
        plain = files[label] = build(label, expected)
        same(build(label+'-parallel', expected, 2), plain, label)
        cold = label == 'original'
        stats = dict(cache='written', invalidated=2 if cold else 1, reusedBodies=0, reusedProofs=int(not cold))
        same(build(label+'-write', expected, jobs, cache, stats), plain, label)
        if cold:
            initial = cache.read_bytes()
            assert initial
            # Argument zero varies fastest in the proof. The shifted domain has
            # the same cardinality and code, but only its last tuple exceeds 1024.
            reject('shift', source.replace(b'0 63', b'1 64'),
                   dict(reason='spec_mismatch', inputs=[31, 31, 64], expected=1024, actual=1025))
            reject('wrong', source.replace(b'value * factor', b'value + factor'),
                   dict(reason='spec_mismatch', inputs=[1, 0, 0], expected=0, actual=1))
            reject('budget', source.replace(b'0 63', b'0 64'),
                   dict(reason='spec_budget', actual=32*32*65, limit=CASES))
        elif reverse:
            assert plain != files['original'] and cache.read_bytes() != initial
        else:
            same(plain, files['original'], 'restored image')
            same(cache.read_bytes(), initial, 'restored snapshot')
        before = snapshot(cache)
        same(build(label+'-hit', expected, next_jobs, cache, HIT), plain, label)
        assert snapshot(cache) == before and caller.read_bytes() == text and module.read_bytes() == source

    other = work/'unrecognized.gic'
    other.write_bytes(b'not a Gyeol snapshot\n')
    unrelated = snapshot(other)
    same(build('bypass', expected, 2, other, dict(HIT, cache='bypass')), plain, 'bypass')
    assert snapshot(other) == unrelated and snapshot(cache) == before
    for verb in EXPORTS[1:]:
        assert json.loads(invoke(cli(verb), work).stdout) == ({'ok': True} if historical else dev_success())
        if verb != 'export':
            files[verb] = (work/verb).read_bytes()
    verify_export(files, target)
    return files, dict(builds=builds, executions=runs, values=runs*CASES, refusals=refusals,
                       workers=workers if trace else None, sha256={k: digest(v) for k, v in files.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--reference', type=Path)
    parser.add_argument('--observe-workers', action='store_true')
    args = parser.parse_args()
    if not __debug__ or sys.platform not in ('linux', 'win32'):
        parser.error('requires assertions on Windows or Linux x64')
    summary = dict(host=host, module=digest(fixture()), caller=digest(CALLER % b'z'),
                   reverse=digest(CALLER % b'63 - z'), casesPerExecution=CASES)
    baseline = {}
    for role, path in (('reference', args.reference), ('compiler', args.compiler)):
        if path is None:
            continue
        compiler = path.resolve(strict=True)
        result = summary[role] = dict(sha256=digest(compiler.read_bytes()))
        for target in ('linux-x64', 'windows-x64'):
            with TemporaryDirectory(dir=root/'build', prefix='bounds-') as folder:
                files, result[target] = exercise(compiler, target, Path(folder), args.observe_workers, historical=role == 'reference')
            if role == 'reference':
                baseline[target] = files
            elif baseline:
                for key, want in baseline[target].items():
                    same(files[key], want, (target, key))
    summary['passed'] = sum(summary['compiler'][target]['builds']
                            for target in ('linux-x64', 'windows-x64'))
    print(json.dumps(summary, sort_keys=True))


if __name__ == '__main__':
    main()
