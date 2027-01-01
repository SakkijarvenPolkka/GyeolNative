"""Metamorphic CLI gate for owning numeric vectors on hosted x86-64.

Run from native with GNU objdump. Pass --expect public for Preview 44 or
explicitly enable the new local-bindings and/or f32-store obligations.
A missing requested schedule fails even when every output is correct.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fp_loop_audit import decode, executable_ranges, graph, natural_loops
from metamorphic_inputs import (KINDS, INSIDE, REAL, VECTORS, layouts, matrix,
                                matrix_cases, matrix_oracle, signed, values, vector,
                                vector_cases, vector_oracle)
from variants import cc, host, invoke, suffix
from vec_numeric_loops import TARGETS


def digest(raw):
    return sha256(raw).hexdigest()


def inspect_body(tool, path, target, machine):
    # Neither a trace nor flags can establish which instructions were emitted.
    # Decode the executable range and count only reachable innermost loops.
    span = machine['body']
    lo, hi = span['start'], span['end']
    image = path.read_bytes()
    assert any(a <= lo < hi <= b <= len(image) for a, b in executable_ranges(image, target))
    rows, asm = decode(tool, path, image, lo, hi)
    loops = natural_loops(*graph(rows)[:3]).values()
    leaf = []
    for nodes in loops:
        if any(child < nodes for child in loops):
            continue
        ops = Counter(rows[pc].op for pc in nodes)
        for pc in nodes:
            ins = rows[pc]
            for j, arg in enumerate(ins.args):
                if 'dword ptr [' in arg and '*4' in arg:
                    ops['store4' if j == 0 else 'load4'] += 1
                    if ins.op == 'movss':
                        ops['storeSS' if j == 0 else 'loadSS'] += 1
        leaf.append(ops)
    return dict(ir=machine['ir'], body=span, bodyHash=digest(image[lo:hi]),
                imageHash=digest(image), fileBytes=len(image), loops=leaf), asm


def obligations(kind, family, variant, facts):
    """Each expectation has a scope. Never infer support from a sibling type."""
    ir, loops = facts['ir'], facts['loops']
    fast = [ops for ops in loops if not ops['call']]
    checked = [ops for ops in loops if ops['call']]
    flags = ir['flags']
    matrix_loop = family == 'matrix'
    if variant in ('pressure', 'alias', 'commute_sum') or family == 'feedback':
        # Resource limits, a loop-carried dependency or a different reduction
        # tree. Only the result and ordered checks are requirements here.
        return
    stores = kind == 'f32' and (variant == 'ikj' if matrix_loop else family != 'read')
    scheduled = ir['scheduledLoops'] >= 1 and not flags & 1
    if not stores:
        yield 'public', 'scheduled', scheduled
    if kind == 'f32':
        # Neither the eight-word pass nor paired arithmetic applies to binary32.
        # The public checked path must address packed words at four-byte stride.
        if stores:
            yield 'public', 'packed-store', any(ops['store4'] for ops in loops)
            yield 'stores', 'scheduled-store', scheduled and any(ops['storeSS'] for ops in loops)
        else:
            yield 'public', 'ordered-single', any(ops['loadSS'] and ops['mulss'] and
                                                  ops['addss'] for ops in loops)
        return
    if matrix_loop or family in ('read', 'copy', 'scale', 'axpy'):
        yield 'public', 'guarded-and-checked', bool(fast and checked and flags & 8)
    if matrix_loop and variant != 'ikj':
        scope = 'locals' if variant in INSIDE else 'public'
        if kind == 'i64':
            strip = any(ops['imul'] >= 8 for ops in fast)
            tail = any(ops['imul'] == 1 for ops in fast)
        else:
            strip = flags & 4 and any(ops['mulpd'] >= 4 and ops['addpd'] >= 4 for ops in fast)
            tail = any(ops['mulsd'] and ops['addsd'] for ops in fast)
        yield 'public', 'ordered-tail', bool(tail)
        yield scope, 'adjacent-columns', bool(ir['scheduledLoops'] >= 2 and strip)
    elif kind == 'f64' and (variant == 'ikj' or family in ('scale', 'axpy')):
        yield 'public', 'paired', bool(flags & 4 and any(ops['mulpd'] for ops in fast))
    elif kind == 'f64' and family == 'read':
        yield 'public', 'ordered-dot', any(ops['mulsd'] and ops['addsd'] for ops in fast)


def verify_output(kind, expected, result):
    status, stdout, stderr = result
    if isinstance(expected, str):
        assert result == (2, '', expected), (result, expected)
        return
    assert status == 0 and not stderr, (status, stderr)
    observed = list(map(int, stdout.splitlines()))
    assert stdout == ''.join(f'{x}\n' for x in observed), stdout[:120]
    assert len(observed) == len(expected), (len(observed), len(expected))
    for i, (got, x) in enumerate(zip(observed, expected)):
        if got == signed(kind, x):
            continue
        # Only arithmetic constructs the canonical oracle NaN. Storage input
        # words deliberately carry other payloads and must compare bit for bit.
        if kind in REAL and x == REAL[kind].NAN:
            t = REAL[kind]
            if got == signed(kind, got & (2*t.SIGN-1)) and (got & t.MAG) >= t.NAN:
                continue
        raise AssertionError(('word', i, got, signed(kind, x)))
    return observed


class Gate:
    def __init__(self, compiler, tool, folder, out, expect, seed):
        self.compiler, self.tool, self.work, self.out = compiler, tool, folder, out
        self.expect, self.seed = expect, seed
        self.counts, self.baselines = Counter(), {}
        self.failed, self.gaps, self.records = [], [], {}
        self.report = dict(host=host, crossTargetExecution=False, compilerSha256=digest(compiler.read_bytes()),
                           expect=expect, seed=seed, failures=self.failed, unpromisedGaps=self.gaps,
                           counts=self.counts)

    def fail(self, case, stage, why, **kw):
        self.failed.append(dict(case=case, stage=stage, reason=str(why)[:600], **kw))

    def cli(self, verb, src, target, dest=None, error=None):
        args = [self.compiler, verb, src, '--target', target]
        args += ['-o', dest] if dest else ['--json']
        if verb == 'inspect':
            args.append('--symbols')
        if dest:
            assert not dest.exists(), dest
        reply = invoke(args, self.work, int(bool(error)))
        info = json.loads(reply.stdout)
        self.counts[verb] += 1
        if error:
            assert info['ok'] is False and info['code'] == error, info
            assert not dest or not dest.exists(), dest
            self.counts['rejected'] += 1
        else:
            assert info['ok'] is True and (not dest or dest.is_file()), info
        return info

    def reject(self, kind, text):
        name = kind+'-immutable'
        src = self.work/(name+'.gy')
        raw = text.replace('z:mut vec', 'z:vec').encode('ascii')
        at = raw.index(b'z[')
        src.write_bytes(raw)
        self.record_source(name, raw)
        for target in TARGETS:
            try:
                for verb in ('check', 'build'):
                    dest = None if verb == 'check' else self.work/(name+target+suffix)
                    error = self.cli(verb, src, target, dest, 'S304')
                    assert error['span'] == dict(start=at, end=at+1), error
                    self.records[name][target+'-'+verb] = error
            except (AssertionError, OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
                self.fail(name, 'immutable', e, target=target)

    def record_source(self, name, raw):
        assert name not in self.records
        self.records[name] = dict(sourceHash=digest(raw))
        if self.out:
            (self.out/(name+'.gy')).write_bytes(raw)

    def run(self, name, kind, family, variant, program, cases, pad):
        for args, want in cases:
            try:
                p = subprocess.run([program, *map(str, args)], cwd=self.work,
                                   capture_output=True, timeout=8)
                result = (p.returncode, p.stdout.decode('ascii').replace('\r\n','\n'),
                          p.stderr.decode('ascii').replace('\r\n','\n'))
                self.records[name]['runs'].append(dict(args=args, result=result))
                got = verify_output(kind, want, result)
                if got is None:
                    self.counts['traps'] += 1
                    continue
                self.counts['results'] += 1
                self.counts['words'] += len(got)
                if variant == 'alias':
                    continue
                key = (kind, family, args)
                if variant in ('direct', 'ab'):
                    self.baselines[key] = got
                else:
                    assert key in self.baselines, 'missing canonical output'
                    assert got[pad:] == self.baselines[key], 'metamorphic output changed'
                    self.counts['equivalent'] += 1
            except (AssertionError, OSError, ValueError, subprocess.SubprocessError) as e:
                self.fail(name, 'execute', e, args=args)

    def module(self, kind, family, variant, fn, text, cases, pad=0):
        name = '-'.join((kind, family, variant))
        src = self.work/(name+'.gy')
        raw = text.encode('ascii')
        src.write_bytes(raw)
        self.record_source(name, raw)
        record = self.records[name]
        record['runs'] = []
        self.counts['programs'] += 1
        self.counts['plannedRuns'] += len(cases)
        for target in TARGETS:
            dest = self.work/(name+'-'+target+suffix)
            stage = 'check'
            try:
                self.cli('check', src, target)
                stage = 'build'
                self.cli('build', src, target, dest)
                if target == host:
                    self.run(name, kind, family, variant, dest, cases, pad)
                stage = 'inspect'
                info = self.cli('inspect', src, target)
                assert info['target'] == target
                machine, = [f['machine'] for f in info['functions'] if f['name'] == fn]
                assert machine['proof'] is None, machine
                stage = 'decode'
                facts, asm = inspect_body(self.tool, dest, target, machine)
                self.counts['decoded'] += 1
                record[target] = facts
                if self.out:
                    (self.out/(name+'-'+target+'.asm')).write_bytes(asm.encode('utf8'))
                for scope, feature, present in obligations(kind, family, variant, facts):
                    if scope not in ('public', self.expect) and self.expect != 'both':
                        if not present:
                            self.gaps.append(dict(case=name, target=target, scope=scope, feature=feature))
                        continue
                    if present:
                        self.counts['structural'] += 1
                    else:
                        ir = facts['ir']
                        self.fail(name, 'schedule', feature, target=target, scope=scope,
                                  scheduledLoops=ir['scheduledLoops'], flags=ir['flags'])
                if (family, variant) in (('matrix', 'direct'), ('copy', 'ab')):
                    for stage in ('object', 'header', 'proof'):
                        file = self.work/(name+'-'+target+'.'+stage)
                        record[target][stage] = self.cli(stage, src, target, file, 'S350')
            except (AssertionError, OSError, ValueError, KeyError, subprocess.SubprocessError) as e:
                self.fail(name, stage, e, target=target)

    def suite(self):
        for kind in KINDS:
            data = values(kind, self.seed)
            for layout in layouts(kind):
                fn, pad, text = matrix(kind, layout, data, self.seed)
                cases = [(args, matrix_oracle(kind, data, args, text, pad, layout))
                         for args in matrix_cases(self.seed)
                         if layout != 'alias' or (args[1] <= args[2] and args[-1] not in (2, 3))]
                self.module(kind, 'matrix', layout, fn, text, cases, pad)
            for op in VECTORS:
                for reverse in (False, True):
                    text = vector(kind, op, reverse, data)
                    cases = [(args, vector_oracle(kind, data, args, text, op)) for args in vector_cases()]
                    self.module(kind, op, 'ba' if reverse else 'ab', 'transform', text, cases)
            self.reject(kind, vector(kind, 'copy', False, data))
        self.counts['unrun'] = self.counts['plannedRuns'] - sum(len(v.get('runs', []))
                                                               for v in self.records.values())
        self.report.update(ok=not self.failed and self.counts['unrun'] == 0,
                           failed=len(self.failed), observedGaps=len(self.gaps))
        if self.out:
            for name, data in [('evidence', self.records), ('summary', self.report)]:
                (self.out/(name+'.json')).write_text(json.dumps(data, indent=2)+'\n', encoding='utf8')
        return self.report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--expect', required=True, choices=('public', 'locals', 'stores', 'both'),
                        help='always enforce public guarantees, add only explicitly supported extensions')
    parser.add_argument('--seed', type=int, default=17)
    parser.add_argument('--out', type=Path, help='fresh directory for generated source, assembly and CLI results')
    args = parser.parse_args()
    tool = shutil.which('objdump')
    if not __debug__ or not tool:
        parser.error('assertions and GNU objdump are required')
    if args.out:
        args.out.mkdir(parents=True)
    with TemporaryDirectory(prefix='metavec-') as tmp:
        report = Gate(args.compiler.resolve(), tool, Path(tmp), args.out, args.expect, args.seed).suite()
    print(json.dumps(report))
    return int(not report['ok'])


if __name__ == '__main__':
    raise SystemExit(main())
