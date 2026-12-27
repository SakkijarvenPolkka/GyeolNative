"""Check each emitted device function at 64 KiB and 128 KiB through check and build."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, root
from freestanding import efi, targets
from device_bounds import invoke_target

SMALL, LIMIT = 64 << 10, 128 << 10


def architecture(target):
    return {'bare-arm64': 'aarch64', 'bare-rv64': 'riscv64'}.get(target, 'x86_64')


def step(target):
    return 1 if target.endswith('x64') else 4


def instructions(target, size):
    assert size > 0 and size % step(target) == 0
    if target.endswith('x64'):
        return 'nop;'*(size & 1)+'pause;'*(size >> 1)
    return 'nop;'*(size//4)


def function(target, n):
    return ('// 한도 검사\n@unsafe fn main(a:i64,b:i64)->i64 {\n'
            '    return asm('+architecture(target)+',a,b){\n'+instructions(target, n)+'\n};\n}')


def code(target, raw):
    return efi(raw) if target == 'uefi-x64' else raw


def bodies(compiler, work, target):
    unit = step(target)
    sample, _ = invoke_target(compiler, work, target, target+'-sample', function(target, unit))
    overhead = len(code(target, sample))-unit
    assert 0 < overhead < SMALL and overhead % unit == 0
    for limit in (SMALL, LIMIT):
        for delta in (-unit, 0, unit):
            goal = limit+delta
            yield goal, function(target, goal-overhead)


def verify(compiler, work, target, reference, emulate):
    cases = []
    for size, source in bodies(compiler, work, target):
        label = target+'-'+str(size)
        raw, issue = invoke_target(compiler, work, target, label, source, 'S405' if size > LIMIT else None)
        if issue:
            assert '128' in issue['message'] or '131072' in issue['message'], issue
            lo, hi = issue['span']['start'], issue['span']['end']
            assert lo == issue['offset'] and 0 <= lo < hi <= len(source.encode())
            source.encode()[lo:hi].decode()
            cases.append(dict(requested=size, issue=issue))
            continue
        body = code(target, raw)
        assert len(body) == size, (label, len(body))
        row = dict(bytes=size, image=sha256(raw).hexdigest(), text=sha256(body).hexdigest())
        if reference and size <= SMALL:
            prior, _ = invoke_target(reference, work, target, label+'-ref', source)
            assert code(target, prior) == body and prior == raw, label
            row['referenceImage'] = sha256(prior).hexdigest()
        if emulate:
            from fp_target_isolation import execute
            value = -(1 << 32)-3
            result = execute(target, body, value, 1 << 31, b'sentinel')
            assert result == (value, b'sentinel'), (label, result)
            row['returnValue'] = value
        cases.append(row)
    return cases


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--compiler', type=Path, default=cc)
    p.add_argument('--reference', type=Path)
    p.add_argument('--unicorn-dir', type=Path)
    args = p.parse_args()
    if not __debug__:
        p.error('verification requires assertions')
    if args.unicorn_dir:
        sys.path.insert(0, str(args.unicorn_dir.resolve()))
    compiler = args.compiler.resolve()
    reference = args.reference.resolve() if args.reference else None
    with TemporaryDirectory(dir=root/'build', prefix='device-func-') as tmp:
        rows = {t: verify(compiler, Path(tmp), t, reference, bool(args.unicorn_dir)) for t in targets}
    print(json.dumps(dict(passed=sum(map(len, rows.values())), targets=rows,
                          compiler=sha256(compiler.read_bytes()).hexdigest())))


if __name__ == '__main__':
    main()
