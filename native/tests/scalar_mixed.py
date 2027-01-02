"""Verify mixed scalar register assignments, casts and caller-visible signatures."""
import argparse
from copy import deepcopy
from itertools import permutations, product
import json
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_auto import Suite, TARGETS, LOW, HIGH
from variants import cc, host, invoke, root

DEMO = (root/'examples/scalar_mixed.gy').read_text('ascii')
TYPES = {'i': 'i64', 'f': 'f32', 'r': 'f64'}
MASK = (1 << 32) - 1


def signatures(full):
    for count in range(1, 7):
        # Both orders of each type pair, and every position of each type
        # in a three-type cycle. Optionally enumerate the full product.
        shapes = (product(TYPES, repeat=count) if full else
                  sorted({(p*2)[:count] for p in permutations(TYPES)}))
        for args in shapes:
            for out in TYPES:
                yield out + ''.join(args)


def generate(sig):
    """Use every argument in a position-sensitive checksum of its bits."""
    out = sig[0]
    ranges, params, args, c_args = [], [], [], []
    bindings = []
    expr, claim, expected = '', '', 0
    for i, kind in enumerate(sig[1:]):
        ty = TYPES[kind]
        bounds = f'0 {MASK}' if kind == 'f' else f'{LOW} {HIGH}'
        ranges.append(f'range{i}:{bounds}')
        params.append(f'a{i}:{ty}')
        word = f'a{i}' if kind == 'i' else f'{ty}_bits(a{i})'
        claim = f'bxor(shl({claim},1),x{i})' if i else f'x{i}'
        expr = f'(({expr} << 1) ^ {word})' if i else word
        if len(sig) > 7:
            bindings.append(f'let partial{i} = {expr};')
            expr = f'partial{i}'
        value = 2*i+3
        args.append({'i': str(value), 'f': f'to_f32({value})', 'r': f'{value}.0'}[kind])
        c_args.append(str(value))
        bits = struct.pack({'i': '<q', 'f': '<f', 'r': '<d'}[kind], value)
        expected = (expected << 1) ^ int.from_bytes(bits, 'little')
    if out == 'f':
        expected &= MASK
        claim = f'band({claim},{MASK})'
    else:
        expected = (expected - LOW) % (1 << 64) + LOW
    if out != 'i':
        expr = f'{TYPES[out]}_from_bits({expr})'
    source = (f'@spec {{{" ".join(ranges)} result:{claim}}}\n'
              f'fn mix{sig}({",".join(params)})->{TYPES[out]} {{{" ".join(bindings)}return {expr};}}\n')
    call = f'mix{sig}({",".join(args)})'
    c_call = f'mix{sig}({",".join(c_args)})'
    if out != 'i':
        call = f'{TYPES[out]}_bits({call})'
        c_call = f'bits_{out}({c_call})'
    check = f'if ((uint64_t){c_call} != UINT64_C({expected % (1 << 64)})) return 1;'
    return source, f'print({call});\n', expected, check


def native_calls(suite, files, target, checks):
    work = suite.work
    (work/'exports.h').write_bytes(files['header'].read_bytes())
    (work/'call.c').write_text("""
#include "exports.h"
static inline uint32_t bits_f(float x) {
    return _mm_cvtsi128_si32(_mm_castps_si128(_mm_set_ss(x)));
}
static inline uint64_t bits_r(double x) {
    return _mm_cvtsi128_si64(_mm_castpd_si128(_mm_set_sd(x)));
}
int main(void) {
""" + '\n'.join(checks) + '\nreturn 0;\n}\n', encoding='ascii')
    obj, extra = files['object'], []
    if target == 'windows-x64':
        # The checked COFF adapters and the leaves share one .text section.
        subprocess.run(['objcopy', '-O', 'elf64-x86-64', '-j', '.text', obj, 'coff.o'],
                       cwd=work, check=True)
        obj, extra = work/'coff.o', ['-mabi=ms', '-D_WIN64', '-Wl,-z,noexecstack']
    for debug in ([], ['-DGYEOL_DEBUG']):
        subprocess.run(['gcc', '-O2', '-Wall', '-Wextra', '-Werror', *extra, *debug,
                        'call.c', obj, '-o', 'caller'], cwd=work, check=True)
        invoke([work/'caller'], work)
        suite.counts['nativeCalls'] += len(checks)


def matrix(suite, target, batch, gcc):
    decls, calls, values, checks = zip(*(generate(sig) for sig in batch))
    program = ''.join(decls) + 'fn main()->i64 {\n' + ''.join(calls) + 'return 0;}\n'
    files = suite.compile(program, target, ('proof', 'object', 'header', 'build'))
    suite.replay(files, manifest=True, version=8 if any(len(sig)>7 for sig in batch) else 7)
    prefix = 'gyeol_v1_' + ('s' if target == 'linux-x64' else 'w')
    rows = json.loads(files['proof'].read_bytes())['exports']
    assert len(rows) == len(batch)
    for row, sig in zip(rows, batch):
        assert row['linkSymbol'].startswith(prefix + sig + '_')
    suite.counts['signatures'] += len(rows)
    if target == host:
        result = invoke([files['build']], suite.work)
        actual = list(map(int, result.stdout.split()))
        assert len(actual) == len(values)+1 and actual[-1] == 0
        for sig, got, expected in zip(batch, actual, values):
            assert got == expected, (sig, got, expected)
        suite.counts['executed'] += len(batch)
    if gcc:
        native_calls(suite, files, target, checks)


def demo(suite, target, gcc):
    files = suite.compile(DEMO, target)
    suite.replay(files, manifest=True, version=7)
    if target == host:
        actual = invoke([files['build']], suite.work).stdout
        assert list(map(int,actual.split())) == [0x4008000000000000 ^ 45 ^ 0x40800000, 8, 1]
    if gcc:
        native_calls(suite, files, target, [
            'if (gyeol_valid_pair(1,-9,1,0,2,1)) return 2;',
            'if (gyeol_valid_pair(1,-8,1,0,-0.,1)) return 3;',
            'if (pair(1,7,4,4,2,15) != (INT64_C(0x4008000000000000)^45^0x40800000)) return 4;',
            'if (combine(0x40000000,6) != 8) return 5;',
            'if (apply(2,INT64_C(0x4000000000000000)) != 4) return 6;',
        ])
    raw = json.loads(files['proof'].read_bytes())
    view = suite.cmd([cc, 'inspect', files['source'], '--symbols', '--json', '--target', target])
    for row in raw['exports']:
        desc = next(f for f in view['functions'] if f['name'] == row['symbol'])
        signature = row['linkSymbol'].split('_')[2][1:]
        assert [TYPES[k] for k in signature] == [desc['result'], *(p['type'] for p in desc['parameters'])]
    for old, new in [('iriifri','irirfri'), ('iriifri','iriiiri'), ('iriifri','ifiifri')]:
        broken = deepcopy(raw)
        first = broken['exports'][0]
        first['linkSymbol'] = first['linkSymbol'].replace(old, new)
        reason = 'invalid_range' if new[1] == 'f' else 'invalid_leaf'
        suite.replay(files, altered=broken, reason=reason)
    # A changed signed interval should identify the original axis.
    broken = deepcopy(raw)
    broken['exports'][0]['inputRanges'][3]['min'] = -1
    suite.replay(files, altered=broken, reason='invalid_range')


def linked(suite, target):
    # GIR1 has f64 and i64 operands. Stage both classes, then pass the
    # floating result and a sixth register argument into a second leaf.
    decl = """@spec {
    range0: 0 4611686018427387904 range1: -8 8 range2: -8 8
    range3: 0 4611686018427387904 range4: 0 4611686018427387904 range5: 0 16
    result: bxor(bxor(f64add(x0,x4),mul(sub(x1,x2),x5)),x3)
}
fn pair(x:f64,n:i64,y:i64,z:f64,a:f64,scale:i64)->i64 {
    return f64_bits(x+a) ^ ((n-y)*scale) ^ f64_bits(z);
}
@spec {range0:0 4611686018427387904 range1:0 4611686018427387904 result:f64mul(x0,x1)}
fn apply(x:f64,n:i64)->f64 {return x*f64_from_bits(n);}
"""
    records = """fn 0 i64
bb 0 1 1 i64
imm f64 2 4607182418800017408
imm i64 3 7
imm f64 4 4611686018427387904
imm i64 5 15
imm i64 6 4611686018427387904
call f64 7 apply 2 2 6
call i64 8 pair 6 2 3 1 7 4 5
ret i64 8
end
"""
    unit = suite.work/(target + '.gir')
    packed = unit.with_suffix('.gib')
    unit.write_bytes(f'gir1\nlink {len(records)}\n{records}{decl}'.encode('ascii'))
    suite.cmd([cc, 'ir-pack', unit, '-o', packed])
    builds = []
    for source in (unit, packed):
        exe = source.with_name(source.name + '.exe')
        suite.cmd([cc, 'dev', 'build', source, '--target', target, '-o', exe])
        builds.append(exe.read_bytes())
        if target == host:
            actual = invoke([exe, '4'], suite.work)
            assert int(actual.stdout) == 0x4008000000000000 ^ 45 ^ 0x4000000000000000
            assert invoke([exe, '9'], suite.work, 2).stderr.startswith(b'R008 ')
        suite.counts['linked'] += 1
    assert builds[0] == builds[1]
    wrong = records.replace('7 apply 2 2 6', '7 apply 2 6 2')
    unit.write_bytes(f'gir1\nlink {len(wrong)}\n{wrong}{decl}'.encode('ascii'))
    assert suite.cmd([cc, 'dev', 'check', unit, '--target', target, '--json'], 1)['code'] == 'S345'
    suite.counts['linkedRefused'] += 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gcc', action='store_true', help='exercise both ABIs using GCC and objcopy')
    parser.add_argument('--all-signatures', action='store_true', help='check every type assignment')
    args = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    with TemporaryDirectory() as folder:
        suite = Suite(Path(folder))
        cases = list(signatures(args.all_signatures))
        for target in TARGETS:
            demo(suite, target, args.gcc)
            linked(suite, target)
            for start in range(0, len(cases), 96):
                matrix(suite, target, cases[start:start+96], args.gcc)
        print(json.dumps(dict(passed=sum(suite.counts.values()), **suite.counts)))
