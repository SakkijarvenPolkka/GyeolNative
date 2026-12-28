"""Observe actual job ranges and check them against the reference PE's unwind table."""
from hashlib import sha256
from pathlib import Path
from struct import unpack_from
from subprocess import run
from tempfile import TemporaryDirectory
import argparse
import json
import os
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import copy_compiler, host, invoke, suffix, win
from parallel_weights import partition
from x64_code_growth import inspect


def instrument(source, windows):
    # Read the outer coordinator's final plan after registration and
    # before launch. Keep the program, grouping and emitter untouched.
    start = source.index('frame job-execute ')
    stop = source.index('label job-reap\n', start)
    if windows:
        anchor = '  call job-exchange\n'
        extra = """  imm rcx 2
  getrip rdx job-plan
  lea r8 r12 1
  muli r8 64
  call win:write
"""
    else:
        anchor = '  getrip r13 job-plan\n'
        extra = """  imm rdi 2
  getrip rsi job-plan
  lea rdx r12 1
  muli rdx 16
  imm rax 1
  syscall
  cmp rax rdx
  jne job-failed
"""
    assert source[start:stop].count(anchor) == 1
    return source[:start]+source[start:stop].replace(anchor, extra+anchor)+source[stop:]


def issue(compiler, out, target):
    with TemporaryDirectory(dir=out.parent) as folder:
        root = Path(folder)
        copy_compiler(root)
        windows = target == 'windows-x64'
        path = root/'host'/('windows.gya' if windows else 'linux.gya')
        path.write_bytes(instrument(path.read_text('ascii'), windows).encode('ascii'))
        invoke([compiler, 'rebuild', '-o', out, '--target', target], root, timeout=180)


def programs():
    # Same reachable body lengths, with the largest functions clustered
    # at either end, interleaved and spread evenly.
    large = [220, 240, 260, 280]
    small = [11, 15, 19, 23, 27, 31, 35, 39]
    for tag, sizes in (
            ('front', large+small), ('back', small+large),
            ('mixed', [n for group in zip(large, small[::2], small[1::2]) for n in group]),
            ('flat', [100]*12)):
        rows = ['fn main(a:i64,d:i64)->i64 {var z=a;']
        rows.extend(f'z=f{i}(z,d);' for i in range(len(sizes)))
        rows.append('return z;}')
        for i, n in enumerate(sizes):
            rows.append(f'fn f{i}(x:i64,d:i64)->i64 {{var z=x;')
            rows.extend(['z=z+d;'] * n)
            rows.append('return z;}')
        yield tag, ('\n'.join(rows)+'\n').encode('ascii'), len(sizes)+1, sum(sizes)


def decode(trace, windows, jobs, count, image):
    stride = 64 if windows else 16
    assert len(trace) == 2*(jobs+1)*stride, (len(trace), jobs)
    raw = [unpack_from('<Q', trace, i)[0] for i in range(0, len(trace), stride)]
    # The sizing plan addresses one u64 length per function. Its input
    # is the earlier, unoptimized pass. Resolution sees the final layout.
    sizing = raw[:jobs+1]
    assert sizing[0] == 0 and sizing[-1] == count*8
    assert all(i % 8 == 0 for i in sizing)
    assert all(a < b for a,b in zip(sizing, sizing[1:]))
    resolved = raw[jobs+1:]
    _, functions = inspect(image)
    assert len(functions) >= count
    rows = functions[-count:]
    positions = [a for a, _ in rows]+[rows[-1][1]]
    offsets = [x-positions[0] for x in positions]
    cuts = partition(offsets, jobs)
    spans = [a-resolved[0] for a in resolved]
    assert spans == [offsets[i] for i in cuts], (spans, offsets, cuts)
    # Compare the largest assigned byte interval with equal-count grouping.
    step, extra = divmod(count, jobs)
    uniform = [offsets[i*step+min(i,extra)] for i in range(jobs+1)]
    def peak(split):
        return max(b-a for a,b in zip(split, split[1:]))
    return dict(measure=[n//8 for n in sizing], resolve=cuts, bytes=spans,
                largest=peak(spans), equalCountLargest=peak(uniform))


def verify(compiler, reference, folder):
    folder.mkdir()
    probe = folder/('observed'+suffix)
    issue(compiler, probe, host)
    results = []
    clean = {k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ}
    for tag, code, count, operations in programs():
        src = folder/(tag+'.gy')
        src.write_bytes(code)
        base = folder/(tag+'-baseline.exe')
        invoke([reference, 'build', src, '-o', base, '--target', 'windows-x64'], folder)
        for jobs in (2,3,4):
            row = dict(name=tag, jobs=jobs, source=sha256(code).hexdigest(),
                       image=sha256(base.read_bytes()).hexdigest())
            for label, tool in [('regular',compiler), ('probe',probe)]:
                dest = folder/f'{tag}-{jobs}-{label}.exe'
                cmd = [tool,'build','--jobs',str(jobs),src,'-o',dest,'--target','windows-x64']
                result = run(cmd, cwd=folder, env={**clean,'PATH':''},
                             input=b'', capture_output=True, timeout=90)
                assert result.returncode == 0 and json.loads(result.stdout)['ok'], (cmd,result.stdout)
                assert dest.read_bytes() == base.read_bytes()
                if win:
                    assert int(invoke([dest,'-7','3'],folder).stdout) == -7+operations*3
                if label == 'regular':
                    assert not result.stderr
                    continue
                trace = result.stderr
                (folder/f'{tag}-{jobs}.trace').write_bytes(trace)
                row.update(decode(trace, win, jobs, count, base))
                # A complete program alone cannot establish correct partition.
                bad = bytearray(trace)
                bad[(jobs+2)*(64 if win else 16)] ^= 1
                for damaged in (bad, trace[:-1]):
                    try:
                        decode(damaged, win, jobs, count, base)
                    except AssertionError:
                        continue
                    raise AssertionError('accepted an invalid plan')
            results.append(row)
    assert any(r['largest'] < r['equalCountLargest'] for r in results)
    return dict(comparisons=2*len(results), rejectedPlans=2*len(results), plans=results)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('compiler','reference','out'):
        parser.add_argument('--'+name, type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    data = verify(args.compiler.resolve(), args.reference.resolve(), args.out.resolve())
    (args.out/'plans.json').write_text(json.dumps(data,indent=2)+'\n','utf8')
    print(json.dumps(data))
