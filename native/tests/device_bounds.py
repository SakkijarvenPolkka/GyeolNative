"""Check device size arithmetic, physical branch fields and CLI compatibility."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, root, invoke, suffix, dev_success
from freestanding import efi, targets

MIN, MAX = -(1 << 63), (1 << 63)-1
CODE, LAYOUT, PE = 1 << 30, MAX, (1 << 32)-1
SIGN32 = 1 << 31


def actual_functions(sources):
    """Use the shipped arithmetic and encoders, replacing only the output sink."""
    files = {
        'arena': 'arena_fits arena_end',
        'link': 'link_status link_align link_u32',
        'host_scan': 'hs_round',
        'word_x64': 'x64_wide x64_rel32',
        'bare_image': 'native_frame_size native_word_sites native_rel32 bare_extent bare_function_end',
        'aarch64': 'arm_adjust_bytes arm_transfer arm_jump_at',
        'riscv': 'rv_small rv_low rv_high rv_i rv_transfer',
    }
    parts = []
    for unit, names in files.items():
        text = (sources/'src'/(unit+'.gy')).read_text('utf8')
        if unit == 'arena':
            for k in ('K_LAYOUT_BYTES', 'C_CALLBACK', 'C_RESOLVE_PASS'):
                parts.append(re.search(r'^const '+k+r'\s*=[^;]+;', text, re.M)[0])
        for name in names.split():
            start = text.index('fn '+name+'(')
            level = 0
            for i in range(text.index('{', start), len(text)):
                level += (text[i] == '{') - (text[i] == '}')
                if not level:
                    parts.append(text[start:i+1])
                    break
            else:
                raise AssertionError(name)
    # Test resolved instructions in a plain device function.
    parts.append('fn get(cell:i64)->i64 { if cell == C_RESOLVE_PASS { return 1; } return 0; }\n'
                 'fn hs_i(v:i64)->i64 { print(v & 4294967295); return 0; }\n'
                 'fn hs_fail()->i64 { return -1; }')
    return '\n'.join(parts)


def signed(v, width):
    return (v+(1 << (width-1))) % (1 << width) - (1 << (width-1))


def checks():
    for n in [MIN, -1, 0, 3, 4, 511, 512, 513, 4095, 4096, 4097, CODE-1,
              CODE, CODE+1, SIGN32, SIGN32+1, PE-12287, PE-8191, PE, 1 << 32, MAX-1, MAX]:
        for firmware in (False, True):
            size = n if not firmware else ((n+4095)//4096+2)*4096
            yield f'bare_extent({n},{str(firmware).lower()})', (size if 4 <= n and size <= (PE if firmware else LAYOUT) else -1)
    for first in (0, 1024, -1, CODE, CODE+1, MIN, MAX):
        for at in (0, 1024, CODE-(128 << 10), CODE-1, CODE, CODE+1023, CODE+1024, LAYOUT-1, LAYOUT, MAX):
            want = LAYOUT if 0 <= first <= at < LAYOUT else -1
            yield f'bare_function_end({first},{at})', want
    for n, d, t in [(CODE, CODE, 0), (CODE, CODE-1, 1), (CODE, CODE, 1),
                    (CODE+1, 0, 0), (CODE, LAYOUT-CODE, 0), (CODE, LAYOUT-CODE, 1),
                    (CODE, -1, 1), (4, MAX, MAX), (4, 0, MIN)]:
        ok = min(n, d, t) >= 0 and n+d+t <= LAYOUT
        yield f'link_status({n},{d},{t})', 0 if ok else 411
    for n, step, limit in [(MIN, 512, LAYOUT), (0, 0, LAYOUT), (CODE-1, 512, CODE),
                           (CODE+1, 4096, CODE), (LAYOUT-1, 4096, LAYOUT),
                           (PE+1, 4096, LAYOUT), (MAX-4095, 4096, MAX),
                           (MAX, 4096, MAX), (MAX, 1, MAX)]:
        end = (n+step-1)//step*step if n >= 0 and step > 0 else -1
        yield f'link_align({n},{step},{limit})', end if end <= limit else -1
    for prefix, wide in [(8, True), (0, False), (32, False)]:
        bias = 0 if wide else 8
        for words in [MIN, -1, 0, 1, 2, 255, 256, 4095, 4096, (1 << 28)-1,
                      1 << 28, 1 << 31, 1 << 32, (MAX-23)//8, MAX//8, MAX]:
            n = ((prefix+words*8+bias+15)//16)*16-bias
            ok = words >= 0 and n <= (MAX if wide else SIGN32-1)
            yield f'native_frame_size({prefix},{words},{str(wide).lower()})', n if ok else -1
    for n in [MIN, MIN+16, -4096, -4080, -16, -1, 0, 16, 4080, 4096, 8160,
              1 << 31, 1 << 32, MAX-15, MAX]:
        size = max(1, (abs(n)+4079)//4080)*4
        yield f'arm_adjust_bytes({n})', size if n != MIN and n % 16 == 0 else -1
    for a, b in [(0, 0), (100, 4), (0, SIGN32), (SIGN32+4, 0),
                 (0, (LAYOUT-4) & -4), ((LAYOUT-4) & -4, 0),
                 (0, LAYOUT & -4), (LAYOUT & -4, 0), (1, 1),
                 (0, 2), (MIN, 0), (0, MAX), (LAYOUT, 0), (1 << 32, 0)]:
        good = 0 <= min(a, b) and max(a, b)+4 <= LAYOUT and a % 4 == b % 4 == 0
        yield f'word_test({a},{b})', int(good)


def encodings():
    for site, dest in [(0, 4), (SIGN32-4, 0), (SIGN32-3, 0), (0, SIGN32+3), (0, SIGN32+4),
                       (LAYOUT-4, 0), (LAYOUT-4, LAYOUT-1), (0, LAYOUT-1), (LAYOUT-3, 0),
                       (-1, 0), (1 << 32, 0), (0, MAX), (0, LAYOUT), (MAX, MIN)]:
        ok = 0 <= site <= LAYOUT-4 and 0 <= dest < LAYOUT and -SIGN32 <= dest-site-4 < SIGN32
        yield f'native_rel32({site},{dest})', 'x64', ok, dest-site-4, False
    # A late function may still have unresolved zero placeholders. Only
    # sizing can defer the range check. A resolved branch to zero must fail.
    for site, dest, resolve in [(CODE-16, 0, False), (CODE-16, 0, True),
                                (CODE-16, CODE-4, True), (CODE-4, CODE-16, True),
                                (CODE-3, 0, False), (CODE, MAX, False),
                                (LAYOUT & -4, (LAYOUT-4) & -4, True),
                                ((LAYOUT-4) & -4, LAYOUT & -4, False)]:
        valid = min(site, dest) >= 0 and max(site, dest)+4 <= LAYOUT and (site | dest) % 4 == 0
        delta = dest-site if resolve else 0
        expr = f'arm_jump_at({site},{dest},true,{str(resolve).lower()})'
        yield expr, 'arm', valid and -(1 << 27) <= delta < (1 << 27), delta, True
    for machine, lo, hi in [('arm', -(1 << 27), (1 << 27)-4),
                             ('rv', -SIGN32, SIGN32-2052)]:
        for d in [MIN, lo-4, lo, -2048, -4, -1, 0, 2, 4, 2044, 2048, hi, hi+4,
                  LAYOUT, 1 << 32, MAX]:
            for call in (False, True):
                valid = lo <= d <= hi and d % 4 == 0
                yield f'{machine}_transfer({d},{str(call).lower()})', machine, valid, d, call


def decode(machine, words, call):
    # Reconstruct the target from the ISA, including AUIPC sign extension.
    if machine == 'x64':
        return signed(words[0], 32)
    if machine == 'arm':
        assert words[0] >> 26 == (0b100101 if call else 0b000101)
        return signed(words[0], 26)*4
    auipc, jalr = words
    assert auipc & 4095 == 0x317 and jalr & 0xfffff == (0x300e7 if call else 0x30067)
    return signed(auipc & -4096, 32)+signed(jalr >> 20, 12)


def arithmetic(compiler, sources, work):
    plain, fields = list(checks()), list(encodings())
    lines = [actual_functions(sources),
             'fn word_test(a:i64,b:i64)->i64 { if native_word_sites(a,b) { return 1; } return 0; }',
             'fn main()->i64 {']
    lines.extend(f'print({case[0]});' for case in plain+fields)
    lines.append('return 0; }')
    unit = work/'device-calculations.gy'
    unit.write_bytes('\n'.join(lines).encode())
    binary = work/('device-calculations'+suffix)
    for args in [['check', unit, '--json'], ['build', unit, '-o', binary]]:
        assert json.loads(invoke([compiler, 'dev', *args], work).stdout) == dev_success()
    output = [int(x) for x in invoke([binary], work).stdout.splitlines()]
    for i, (expr, want) in enumerate(plain):
        assert output[i] == want, (expr, output[i], want)
    pos = len(plain)
    for expr, machine, valid, delta, call in fields:
        if valid:
            width = 2 if machine == 'rv' else 1
            words = output[pos:pos+width]
            assert decode(machine, words, call) == delta, (expr, words)
            pos += width
        assert output[pos] == (0 if valid else -1), (expr, output[pos])
        pos += 1
    assert output[pos:] == [0], output[pos:]
    return dict(sizes=len(plain), transfers=len(fields), source=sha256(unit.read_bytes()).hexdigest())


def invoke_target(compiler, work, target, label, text, error=None, *, historical=False):
    source = work/(label+'.gy')
    dest = work/(label+('.efi' if target == 'uefi-x64' else '.bin'))
    source.write_bytes(text.encode())
    rows = []
    for args in [['check', source, '--json'], ['build', source, '-o', dest]]:
        p = invoke([compiler, *([] if historical else ['dev']), *args, '--target', target], work, int(bool(error)))
        row = json.loads(p.stdout)
        if error:
            assert not dest.exists() and row['ok'] is False and row['code'] == error, (label, row)
            assert 0 <= row['offset'] < len(text.encode()), (label, row)
        else:
            assert row == ({'ok': True} if historical else dev_success()), (label, row)
        rows.append(row)
    assert rows[0] == rows[1], (label, rows)
    return (None, rows[0]) if error else (dest.read_bytes(), None)


def compare(compiler, reference, work, emulate):
    cases = {
        'calls': ('fn main(a:i64,b:i64)->i64 { if a<0 {return minus(a,b);} return b+a; }\n'
                  'fn minus(a:i64,b:i64)->i64 { return a-b; }',
                  lambda a, b: a-b if a < 0 else b+a),
        'wide': ('fn main(a:i64,b:i64)->i64 { if a<0 {return b ^ -9223372036854775808;} '
                 'return (a ^ 9223372036854775807)+4294967296; }',
                 lambda a, b: b ^ MIN if a < 0 else (a ^ MAX)+(1 << 32)),
        'frame': ('fn main(a:i64,b:i64)->i64 {'+''.join(f'let v{i}=a;' for i in range(540))+
                  'return v539+b;}', lambda a, b: a+b),
    }
    summary = {}
    for target in targets:
        results = summary[target] = {}
        for name, (source, oracle) in cases.items():
            label = target+'-'+name
            raw, _ = invoke_target(compiler, work, target, label, source)
            code = efi(raw) if target == 'uefi-x64' else raw
            item = results[name] = dict(text=sha256(code).hexdigest(), image=sha256(raw).hexdigest())
            if reference:
                old, _ = invoke_target(reference, work, target, label+'-ref', source, historical=True)
                old_code = efi(old) if target == 'uefi-x64' else old
                assert old_code == code, (label, 'device machine code changed')
                assert old == raw, (label, 'complete device image changed')
                item.update(referenceText=sha256(old_code).hexdigest(), identicalImage=old == raw)
            if emulate:
                from fp_target_isolation import execute
                values = [(MIN, -1), (-1, MAX), (0, 0), ((1 << 31)-1, 1 << 32),
                          (1 << 31, 1 << 31), (1 << 32, -1), (MAX, 1)]
                for a, b in values:
                    got = execute(target, code, a, b, b'guard')
                    assert got == (signed(oracle(a, b), 64), b'guard'), (label, a, b, got)
                item['executed'] = len(values)
        if target == 'uefi-x64':
            invalid = [('fn main(a:i64)->i64 {return a;}', 'S362')]
        else:
            invalid = [('@boot('+s+') fn main()->unit{}', 'S362')
                       for s in ['0', '15', '0x8000000000000000', '18446744073709551616']]
        if target in ('bare-arm64', 'bare-rv64'):
            arch = 'aarch64' if target == 'bare-arm64' else 'riscv64'
            invalid.append(('@unsafe fn main(a:i64,b:i64)->i64 {return asm('+arch+
                            ',a,b){word 4294967296;};}', 'S361'))
        for i, (text, error) in enumerate(invalid):
            label = target+'-invalid-'+str(i)
            _, issue = invoke_target(compiler, work, target, label, text, error)
            if reference:
                _, original = invoke_target(reference, work, target, label+'-ref', text, error, historical=True)
                assert issue['span'] == original['span'], (label, issue, original)
        results['rejected'] = len(invalid)
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--compiler', type=Path, default=cc)
    p.add_argument('--sources', type=Path, default=root)
    p.add_argument('--reference', type=Path)
    p.add_argument('--unicorn-dir', type=Path)
    args = p.parse_args()
    if not __debug__:
        p.error('verification requires assertions')
    compiler = args.compiler.resolve()
    reference = args.reference.resolve() if args.reference else None
    if args.unicorn_dir:
        sys.path.insert(0, str(args.unicorn_dir.resolve()))
    with TemporaryDirectory(dir=root/'build', prefix='device-bounds-') as temp:
        work = Path(temp)
        verified = arithmetic(compiler, args.sources.resolve(), work)
        reports = compare(compiler, reference, work, args.unicorn_dir is not None)
        print(json.dumps(dict(compiler=sha256(compiler.read_bytes()).hexdigest(),
                              passed=verified['sizes']+verified['transfers'],
                              arithmetic=verified, targets=reports)))


if __name__ == '__main__':
    main()
