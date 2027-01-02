"""Stage mixed GIR arguments, guard a late operand and preserve caller spills."""
from collections import Counter
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke


def program(n, mixed):
    params, operands = [], []
    lines = ['fn 0 i64', f'bb 0 {n} ' + ' '.join(f'{i+1} i64' for i in range(n))]
    top = n
    for i in range(n):
        floating = mixed and i % 2 == 0
        params.append(f'a{i}:' + ('f64' if floating else 'i64'))
        if floating:
            top += 1
            lines.append(f'frombits i64 {top} {i+1}')
        operands.append(str(top if floating else i+1))
    top += 1
    lines.append(f'at 23 10 20 call i64 {top} probe {n} ' + ' '.join(operands))
    # Keep all entry words live across the call, including spilled values.
    for i in range(n):
        lines.append(f'add i64 {top+1} {top} {i+1}')
        top += 1
    lines.extend((f'ret i64 {top}', 'end', ''))
    records = '\n'.join(lines)
    ranges = ' '.join(f'range{i}: 0 1000000' for i in reversed(range(n)))
    claim = f'sub(add(x{n-2},x1),add(x{n-1},x0))'
    right = f'f64_bits(a{n-1})+f64_bits(a0)' if mixed else f'a{n-1}+a0'
    body = f'(a{n-2}+a1)-({right})'
    source = (f'gir1\nlink {len(records)}\n{records}'
              f'@spec {{ {ranges} proof: auto result: {claim} }}\n'
              f'fn probe({",".join(params)})->i64 {{ return {body}; }}\n')
    return source.encode('ascii')


def run(work):
    counts = Counter()
    for n, mixed in ((17, True), (129, False)):
        source = work/f'call{n}.gir'
        source.write_bytes(program(n, mixed))
        packed = source.with_suffix('.gib')
        invoke([cc, 'ir-pack', source, '-o', packed], work)
        values = [i*i+3 for i in range(n)]
        expected = sum(values) + values[-2] + values[1] - values[-1] - values[0]
        for target in ('linux-x64', 'windows-x64'):
            images = []
            for unit in (source, packed):
                exe = work/f'{unit.name}-{target}.exe'
                invoke([cc, 'dev', 'build', unit, '--target', target, '-o', exe], work)
                images.append(exe.read_bytes())
                counts['built'] += 1
                if target == host:
                    assert int(invoke([exe, *map(str, values)], work).stdout) == expected
                    counts['executed'] += 1
                    fault = invoke([exe, *map(str, values[:-1]), '1000001'], work, 2)
                    assert fault.stderr.startswith(b'R008 1023:10:20'), fault.stderr
                    counts['boundsTrap'] += 1
            assert images[0] == images[1]
            counts['identical'] += 1
    return counts


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('enable assertions')
    with TemporaryDirectory() as folder:
        counts = run(Path(folder))
        print(json.dumps(dict(passed=sum(counts.values()), **counts)))
