"""Require real compiler defects to fail the vector gate, in isolated copies only."""
import argparse
from difflib import unified_diff
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, compiler_inputs, copy_compiler, invoke, root, suffix
from vec_numeric_loops import TARGETS


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def snapshot(folder):
    return {name: digest(folder/name) for name in sorted(set(compiler_inputs()))}


def changes(expect):
    # Deliberately wrong rules. The first preserves the canonical six-argument
    # matrix but loses its strip after a live row binding moves the counter.
    yield ('fixed-slot', 'src/loop_columns.gy', 'plan_columns',
           'let outer:i64 = head.data;', '\n    if outer != 8 { return false; }')
    # This changes the data address, not the number of emitted operations.
    yield ('repeated-lanes', 'src/loop_columns.gy', 'column_step',
           'let offset:i64 = i*8;', None)
    types = 'let types:OwnerTypes = projected_types(slot,field);'
    yield ('reject-f32', 'src/collections.gy', 'owner_update', types,
           '\n    if field == 0 && !types.table && types.element == K_F32 { return fail_at(334,name); }')
    # Leave functionality intact but hide a promised direct store from IR.
    kind = 'F32' if expect in ('stores', 'both') else 'F64'
    yield ('opaque-'+kind.lower(), 'src/collections.gy', 'owner_update', types,
           f'\n    if field == 0 && !types.table && types.element == K_{kind} {{ _ = ir_effect(name); }}')


def mutate(text, fn, needle, extra):
    start = text.index('fn '+fn+'(')
    end = text.find('\nfn ', start)
    end = len(text) if end == -1 else end
    assert text.count(needle, start, end) == 1, ('update the mutation anchor', fn, needle)
    at = text.index(needle, start, end)
    new = needle + extra if extra is not None else needle.replace('i*8', '0')
    return text[:at] + new + text[at+len(needle):]


def gate(compiler, out, expect, seed):
    command = [sys.executable, '-I', '-B', '-S', Path(__file__).with_name('metamorphic_vectors.py'),
               '--compiler', compiler, '--expect', expect, '--seed', str(seed), '--out', out]
    status = subprocess.run(command, cwd=root, capture_output=True, timeout=300)
    (out.parent/(out.name+'.stdout')).write_bytes(status.stdout)
    (out.parent/(out.name+'.stderr')).write_bytes(status.stderr)
    assert not status.stderr, (out.name, status.returncode, status.stderr[:300])
    reply = json.loads(status.stdout)
    assert reply['compilerSha256'] == digest(compiler)
    return status.returncode, reply


def witness(name, report):
    failures = report['failures']
    if name == 'fixed-slot':
        probes = [r for r in failures if r['case'] == 'f64-matrix-hoisted'
                  and r['stage'] == 'schedule' and r['reason'] == 'adjacent-columns']
        assert all(r['stage'] == 'schedule' and 'direct' not in r['case'] for r in failures)
    elif name == 'repeated-lanes':
        calls = [r for r in failures if r['case'] == 'f64-matrix-direct' and
                 r['stage'] == 'execute' and 'word' in r['reason']]
        assert calls and all(r['stage'] == 'execute' for r in failures), failures[:3]
        return calls[0]
    elif name == 'reject-f32':
        probes = [r for r in failures if r['case'] == 'f32-copy-ab' and r['stage'] == 'check'
                  and 'S334' in r['reason']]
        assert all(r['case'].startswith('f32-') and '-read-' not in r['case'] for r in failures)
    else:
        kind = name.split('-')[1]
        probes = [r for r in failures if r['case'] == kind+'-copy-ab' and r['stage'] == 'schedule']
        assert all(r['stage'] == 'schedule' and r['case'].startswith(kind+'-') for r in failures)
    assert {r['target'] for r in probes} == set(TARGETS), failures[:4]
    return probes[0]


def run(compiler, expect, seed, work, out):
    baseline = snapshot(root)
    original = digest(compiler)
    (out/'original.json').write_text(json.dumps(baseline, indent=2)+'\n', encoding='utf8')
    code, normal = gate(compiler, out/'normal', expect, seed)
    assert code == 0 and normal['ok'] and not normal['failed'], ('normal control failed', normal)
    report = dict(host=normal['host'], expect=expect, seed=seed, normalExit=code,
                  originalCompiler=original, compilerInputs=len(baseline), killed=[])
    for name, filename, fn, needle, extra in changes(expect):
        folder = work/name
        folder.mkdir()
        copy_compiler(folder)
        assert snapshot(folder) == baseline
        path = folder/filename
        raw = path.read_bytes()
        before = raw.decode('utf8')
        after = mutate(before, fn, needle, extra)
        diff = unified_diff(before.splitlines(True), after.splitlines(True), 'a/'+filename, 'b/'+filename)
        (out/(name+'.diff')).write_bytes(''.join(diff).encode('utf8'))
        try:
            path.write_bytes(after.encode('utf8'))
            changed = snapshot(folder)
            assert [k for k in changed if changed[k] != baseline[k]] == [filename]
            exe = folder/('mutant'+suffix)
            invoke([compiler, 'rebuild', '-o', exe], folder)
            assert digest(exe) != original
            code, reply = gate(exe, out/name, expect, seed)
            assert code == 1 and not reply['ok'] and reply['failed'] > 0, ('survived', name, code)
            counterexample = witness(name, reply)
            if name != 'reject-f32':
                assert reply['counts']['unrun'] == 0
        finally:
            path.write_bytes(raw)
            assert snapshot(folder) == snapshot(root) == baseline and digest(compiler) == original
        restored = folder/('restored'+suffix)
        invoke([compiler, 'rebuild', '-o', restored], folder)
        assert digest(restored) == original
        report['killed'].append(dict(name=name, file=filename, original=baseline[filename],
                                     mutantSource=changed[filename], restored=digest(path),
                                     mutantCompiler=digest(exe), rebuilt=digest(restored),
                                     exit=code, failures=reply['failed'], counts=reply['counts'],
                                     counterexample=counterexample))
    assert snapshot(root) == baseline
    report.update(passed=len(report['killed']), unchanged=True)
    (out/'mutations.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--expect', required=True, choices=('public', 'locals', 'stores', 'both'))
    parser.add_argument('--seed', type=int, default=17)
    parser.add_argument('--out', type=Path, required=True, help='fresh directory for reports and mutation diffs')
    args = parser.parse_args()
    if not __debug__:
        parser.error('run with assertions enabled')
    args.out.mkdir(parents=True)
    with TemporaryDirectory(prefix='metavec-mut-') as tmp:
        print(json.dumps(run(args.compiler.resolve(), args.expect, args.seed, Path(tmp), args.out.resolve())))
