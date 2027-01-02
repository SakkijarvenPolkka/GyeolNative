"""Independent Preview 42 CLI cases. From native/, run

python3 -I -B -S tests/distinct_assertions.py --compiler build/gyeol-linux-x64
Use --only distinct or --only static_assert to test one feature at a time.
Use --p41-controls only with Preview 41 to exercise the same harness on
nominal records and @layout. These controls cannot certify either new feature.

The diagnostic for a false assertion is S380 at the full condition.
"""
import argparse
from functools import partial
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coff import validate_coff
from exports import validate_elf
from variants import ModuleBuilder, cc, host, invoke, root, dev_success


def source(text):
    return '\ufeff// 결 🌱\r\n' + text.replace('\n', '\r\n')


def change(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


def domains(control):
    decl = ('struct PhysAddr{bits:i64}\nstruct VirtAddr{bits:i64}\n' if control else
            'distinct PhysAddr = i64;\ndistinct VirtAddr = i64;\n')
    unbox = 'p.bits' if control else 'i64(p)'
    convert = 'PhysAddr(v.bits)' if control else 'PhysAddr(i64(v))'
    text = decl + f"""fn make(x:i64)->PhysAddr{{return PhysAddr(x);}}
fn read_phys(p:PhysAddr)->i64{{return {unbox};}}
@spec {{range0:0 7 result:add(x0,1)}}
fn step(x:i64)->i64{{return x+1;}}
fn main(raw:i64)->unit{{
    var p:PhysAddr=make(raw);
    let v:VirtAddr=VirtAddr(read_phys(p));
    let note="주소🌱"; p={convert};
    print(read_phys(p)); print(step(0));
}}
"""
    # Every mutant changes a single expression in the checked positive.
    negatives = [
        ('make(raw)', '`raw`', 'PhysAddr', 'i64', 'main', None),
        ('PhysAddr(x)', '`x`', 'PhysAddr', 'i64', 'make', None),
        ('PhysAddr(x)', '`VirtAddr(x)`', 'PhysAddr', 'VirtAddr', 'make', None),
        (unbox, '`p`', 'i64', 'PhysAddr', 'read_phys', None),
        ('VirtAddr(read_phys(p))', '`p`', 'VirtAddr', 'PhysAddr', 'main', None),
        (convert, '`v`', 'PhysAddr', 'VirtAddr', 'main', None),
        (convert, '`VirtAddr(byte_len("결🌱"))`', 'PhysAddr', 'VirtAddr', 'main', None),
        ('print(read_phys(p))', 'print(read_phys(`v`))', 'PhysAddr', 'VirtAddr', 'read_phys', 1),
        ('print(read_phys(p))', 'print(read_phys(`raw`))', 'PhysAddr', 'i64', 'read_phys', 1),
        ('step(0)', 'step(`p`)', 'i64', 'PhysAddr', 'step', 1),
    ]
    return text, negatives


FRAME = """struct SavedFrame @layout {rip:i64 @offset(120),cs:i64,flags:i64,rsp:i64,ss:i64}
struct Packet @layout {tag:u8,length:u32,tail:u8}
struct Sparse @layout {tag:u8,word:u32 @offset(4294967300)}
"""
# The five saved words follow 120 bytes. Packet has internal and tail padding.
FACTS = [('sizeof(SavedFrame)', 160), ('alignof(SavedFrame)', 8),
         ('offsetof(SavedFrame,rip)', 120), ('offsetof(SavedFrame,ss)', 152),
         ('sizeof(Packet)', 12), ('alignof(Packet)', 4), ('offsetof(Packet,length)', 4),
         ('offsetof(Sparse,word)', 2**32+4), ('sizeof(Sparse)', 2**32+8)]
LEAF = """@spec {range0:0 7 result:add(x0,120)}
@machine_contract {target:x86_64 max_bytes:32}
fn step(x:i64)->i64{return x+offsetof(SavedFrame,rip);}
fn main()->unit{
""" + ''.join(f'    print({expr});\n' for expr, _ in FACTS) + '    print(step(1));\n}\n'
ASSERTIONS = ''.join(f'static_assert({expr} == {n});\n' for expr, n in FACTS)


def false_assertions(text):
    # Preserve the low word in both directions to catch 32-bit truncation.
    for expr, value, wrong in [
        ('sizeof(SavedFrame)', 160, 152), ('alignof(SavedFrame)', 8, 4),
        ('offsetof(SavedFrame,rip)', 120, 128), ('sizeof(Packet)', 12, 9),
        ('offsetof(Packet,length)', 4, 2**32+4),
        ('offsetof(Sparse,word)', 2**32+4, 4),
    ]:
        yield change(text, f'{expr} == {value}', f'`{expr} == {wrong}`')


def check(ok, detail):
    if not ok:
        raise AssertionError(detail)


def run(compiler, work, control, only):
    builder = ModuleBuilder(work, check)
    build = partial(builder, compiler=compiler)
    totals = dict(passed=0, exports=0, executions=0, refusals=0)
    starts = {}

    def export_check(text, target, status):
        path = work/'export.gy'
        path.write_bytes(text.encode())
        result = invoke([compiler, 'dev', 'check', '--export', path, '--json', '--target', target], work, status)
        return json.loads(result.stdout)

    def positive(text, amount, runs, unchecked=None):
        src = source(text)
        for target in ('linux-x64', 'windows-x64'):
            build(src, 'check', target=target)
            assert export_check(src, target, 0) == dev_success()
            app = build(src, target=target)
            obj = build(src, 'object', target=target)
            header = build(src, 'header', target=target).decode('ascii')
            proof = build(src, 'proof', target=target)
            if target == 'linux-x64':
                validate_elf(obj, proof, results={'step': 8})
            else:
                validate_coff(obj, proof, header)
            row, = proof['exports']
            starts[target] = row['offset']
            assert row['symbol'] == 'step' and row['linkSymbol'] in header, row
            assert (row['spec']['result'], row['spec']['cases']) == (f'add(x0,{amount})', 8), row
            body = bytes.fromhex(row['hex'])
            assert body and body in app.read_bytes(), row
            if unchecked is not None:
                # Compile-time layout checks must leave no run-time code.
                plain = source(unchecked)
                build(plain, 'check', target=target)
                assert build(plain, target=target).read_bytes() == app.read_bytes(), target
                assert build(plain, 'object', target=target) == obj, target
            totals['exports'] += 1
            if target == host:
                for args, expected in runs:
                    raw = invoke([app, *args], work).stdout
                    assert list(map(int, raw.splitlines())) == expected, (args, raw, expected)
                    totals['executions'] += 1
            totals['passed'] += 1

    def reject(marked, code, **details):
        # Compute physical offsets from the fixture, including BOM, CRLF
        # and multibyte characters before the token on the same line.
        left, token, right = source(marked).split('`')
        src = left + token + right
        start = len(left.encode())
        span = dict(start=start, end=start+len(token.encode()))
        line = left.count('\n') + 1
        column = len(left.rsplit('\n', 1)[-1].encode()) + 1
        first = export_check(src, host, 1)
        for verb in ('check --export', 'check', 'build', 'object', 'header', 'proof'):
            diag = first if verb == 'check --export' else build(src, verb, code, target=host)
            assert diag['ok'] is False and diag['code'] == code, (verb, diag)
            assert diag['span'] == span, (verb, diag, span, token)
            assert (diag['offset'], diag['line'], diag['column']) == (start, line, column), diag
            assert all(diag[key] == value for key, value in details.items()), (diag, details)
            # The CLI stages ordinary check/build in the internal object.
            # Export modes diagnose offsets in the selected ABI's object.
            # Both origins come from the validated positive artifacts.
            expected_failure = first.get('contractFailure')
            if expected_failure and 'objectOffset' in expected_failure:
                within = expected_failure['objectOffset'] - starts[host]
                assert within >= 0, (within, first)
                origin = 'linux-x64' if verb in ('check', 'build') else host
                expected_failure = dict(expected_failure, objectOffset=starts[origin] + within)
            assert diag.get('contractFailure') == expected_failure, (verb, diag, expected_failure)
        totals['refusals'] += 1
        totals['passed'] += 1
        return first

    if only != 'static_assert':
        text, cases = domains(control)
        values = [0, 42, 2**32+42, -1, -(2**63), 2**63-1]
        positive(text, 1, [([str(n)], [n, 1]) for n in values])
        for old, new, want, got, name, arg in cases:
            reject(change(text, old, new), 'S305', expected=want, actual=got, symbol=name, argIndex=arg)
        if control:
            reject(change(domains(False)[0], 'distinct PhysAddr', '`distinct` PhysAddr'), 'S201')

    if only != 'distinct':
        checked = change(FRAME, 'SavedFrame @layout', 'SavedFrame @layout(160,8)')
        text = (checked if control else FRAME + ASSERTIONS) + LEAF
        positive(text, 120, [([], [n for _, n in FACTS]+[121])], unchecked=FRAME + LEAF)
        if control:
            reject(FRAME + change(ASSERTIONS, 'static_assert(sizeof(SavedFrame)',
                                  '`static_assert`(sizeof(SavedFrame)') + LEAF, 'S201')
        else:
            for bad in false_assertions(text):
                reject(bad, 'S380')
            reject(change(text, 'rip) == 120', '`missing`) == 120'), 'S329')
            reject(change(text, 'sizeof(Packet) == 12', 'sizeof(`Missing`) == 12'), 'S370')
        for old, new, code in [
            ('160,8', '`152`,8', 'S370'), ('160,8', '160,`4`', 'S370'),
            ('@offset(120)', '@offset(`121`)', 'S330'),
        ]:
            reject(change(checked + LEAF, old, new), code)
        bad = change(text, 'x+offsetof(SavedFrame,rip)', 'x`+`offsetof(SavedFrame,cs)')
        failure = reject(bad, 'S324')['contractFailure']
        assert (failure['inputs'], failure['expected'], failure['actual']) == ([0], 120, 128), failure
        limit = reject(change(text, 'max_bytes:32', '`max_bytes`:1'), 'S324')['contractFailure']
        assert limit['reason'] == 'max_bytes' and limit['actual'] > limit['limit'] == 1, limit
    return totals


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--only', choices=('distinct', 'static_assert'))
    parser.add_argument('--p41-controls', action='store_true')
    args = parser.parse_args()
    if not __debug__:
        parser.error('verification requires assertions')
    if not args.compiler.is_file():
        parser.error(f'compiler missing at {args.compiler}')
    (root/'build').mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='p42-', dir=root/'build') as folder:
        result = run(args.compiler.resolve(), Path(folder), args.p41_controls, args.only)
    mode = 'p41-controls' if args.p41_controls else 'p42'
    print(json.dumps(dict(mode=mode, group=args.only or 'both', host=host, **result)))
