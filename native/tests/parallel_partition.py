"""Exercise the production partition arithmetic through the native compiler."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix


def oracle(index, jobs, count):
    if not 0 <= index <= jobs <= count or jobs <= 0:
        return -1
    width, extra = divmod(count, jobs)
    return width * index + min(index, extra)


def verify_layout():
    # Include the scheduler's proposed OPT_STATE words in the canonical
    # checker, even before they move to arena.gy on the integration branch.
    sys.path.insert(0, str(root / 'bootstrap'))
    from arena import layout
    source = (root / 'src/parallel.gy').read_text('ascii')
    arena = (root / 'src/arena.gy').read_text('ascii')
    local = [s for s in source.splitlines() if s.startswith('const C_PAR_')]
    state, _ = layout(arena + '\n' + '\n'.join(local) + '\n')
    host = (root / 'host/linux.gya').read_text('ascii')
    for name in ('C_PAR_JOBS', 'C_PAR_REJECTION'):
        cell = getattr(state, name)
        assert state.A_OPT_STATE <= cell < state.A_OPT_STATE + state.W_OPT_STATE
        assert f'r14 {8519744 + 8 * cell}\n' in host
    windows = (root / 'host/windows.gya').read_text('ascii')
    for name in ('C_PAR_JOBS', 'C_PAR_REJECTION', 'C_PAR_RANK'):
        cell = getattr(state, name)
        assert state.A_OPT_STATE <= cell < state.A_OPT_STATE + state.W_OPT_STATE
        assert f'r14 {8519744 + 8 * cell}\n' in windows
    words = {k: int(v) for k, v in re.findall(r'^virtual (\S+) (\d+)$', host, re.M)}
    jobs = {k: v for k, v in words.items() if k.startswith('job-')}
    assert jobs and len(jobs) == len(set(jobs.values()))
    for key, addr in jobs.items():
        assert addr % 8 == 0 and words['sources'] + 16 <= addr < words['ctx'] + 4096
        assert all(abs(addr-v) >= 8 for k, v in words.items() if k != key)
    for text,span in [(host,'rdx'),(windows,'rsi')]:
        for name,reg in [('job-prepare',span),('job-row','rcx'),('job-advance','rbx')]:
            body = text.split('frame '+name+' ',1)[1].split('\nend 1',1)[0]
            assert f'test {reg}\n  jl ' in body
            if name == 'job-prepare':
                # The minimum aligned function size is 64 bytes.
                assert f'shr r11 {state.K_LAYOUT_BYTES.bit_length()-6}\n  jne ' in body
    return len(jobs)


def verify(compiler):
    source = (root / 'src/parallel.gy').read_text('ascii')
    code = source[source.index('fn job_cut('):].split('\n}', 1)[0] + '\n}\n'
    code += 'fn main(i:i64,j:i64,n:i64)->i64 { return job_cut(i,j,n); }\n'
    cases = []
    top = (1 << 63) - 1
    for jobs, count in ((1, 1), (2, 3), (4, 4), (4, 17), (7, 16), (8, top)):
        cuts = [oracle(i, jobs, count) for i in range(jobs + 1)]
        assert cuts[0] == 0 and cuts[-1] == count
        assert all(a < b for a, b in zip(cuts, cuts[1:]))
        cases.extend((i, jobs, count) for i in range(jobs + 1))
    cases.extend([(top, top, top), (top-2, top-1, top), (0, 0, 0),
                  (0, -1, 9), (0, 3, 2), (-1, 2, 3), (3, 2, 7), (0, 1, -1)])
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        unit, image = work / 'ranges.gy', work / ('ranges' + suffix)
        unit.write_text(code, encoding='ascii')
        for command in (['check', unit], ['build', unit, '-o', image, '--target', host]):
            result = invoke([compiler, *command], work)
            assert json.loads(result.stdout)['ok'] is True
        for case in cases:
            value = int(invoke([image, *map(str, case)], work).stdout)
            assert value == oracle(*case), (case, value, oracle(*case))
    return len(cases)


if __name__ == '__main__':
    print(json.dumps({'linuxJobWords': verify_layout(), 'parallelPartition': verify(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else cc)}))
