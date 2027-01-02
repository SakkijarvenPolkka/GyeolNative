"""Check typed SSE leaves, argument guards, object binding and C calling conventions."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from spec_auto import Suite, TARGETS
from variants import cc, host, invoke, root

DEMO = (root/'examples/scalar_direct.gy').read_text('ascii')
LOW = -(1 << 63)
NEG_ZERO = 1 << 31
DOMAINS = {'f32': '0 4294967295', 'f64': f'{LOW} {-LOW-1}'}


def subtraction(ty, count):
    names = 'abcdef'[:count]
    expression = 'x0'
    for i in range(1, count):
        expression = f'{ty}sub({expression},x{i})'
    fields = ' '.join(f'range{i}:{DOMAINS[ty]}' for i in range(count))
    params = ','.join(f'{name}:{ty}' for name in names)
    return (f'@spec {{{fields} result:{expression}}}\n'
            f'fn sub{ty}_{count}({params})->{ty} {{return {"-".join(names)};}}\n')


def program():
    unit = DEMO.split('fn main')[0]
    unit += ''.join(subtraction(ty, n) for ty in DOMAINS for n in range(1, 7))
    # A cast can have high bits in the internal word, never in the public f32.
    return unit + """
@spec {range0:0 4294967295 result:x0}
fn narrow(a:f32)->f32{return f32_from_bits(f32_bits(a) | (-4294967296));}
@spec {range0:-9223372036854775808 -9223372036854775808 result:x0}
fn signD(x:f64)->f64{return x;}
@spec {range0:2147483648 2147483648 result:x0}
fn signF(x:f32)->f32{return x;}
fn main(a:i64,b:i64)->i64 {
    let y=subf64_6(13.0,1.0,2.0,3.0,4.0,5.0);
    let z=subf32_6(to_f32(27),to_f32(1),to_f32(2),to_f32(3),to_f32(4),to_f32(5));
    print(f64_bits(signD(f64_from_bits(a))));
    print(f32_bits(signF(f32_from_bits(b))));
    print(f32_bits(narrow(f32_from_bits(-1))));
    return trunc_i64(y)+trunc_i64(to_f64(z));
}
"""


def native_calls(suite, files, target):
    # Optional Linux x86-64 cross-check. Repackage the exact COFF .text
    # without changing its bytes and call its entries using Microsoft's ABI.
    work = suite.work
    (work/'exports.h').write_bytes(files['header'].read_bytes())
    (work/'call.c').write_text("""
#include "exports.h"
int main(void) {
    if (subf64_6(13.,1.,2.,3.,4.,5.) != -2.) return 1;
    if (subf32_6(27.,1.,2.,3.,4.,5.) != 12.) return 2;
    if (scale64(2.,3.,4.) != 10. || center32(21.,1.,5.) != 4.) return 3;
    if (gyeol_valid_signD(0.0) || !gyeol_valid_signD(-0.0)) return 4;
    if (gyeol_valid_signF(0.0f) || !gyeol_valid_signF(-0.0f)) return 5;
    if (_mm_cvtsi128_si32(_mm_castps_si128(_mm_set_ss(signF(-0.0f)))) != INT32_MIN) return 6;
    if (_mm_cvtsi128_si64(_mm_castpd_si128(_mm_set_sd(signD(-0.0)))) != INT64_MIN) return 7;
    return 0;
}
""", encoding='ascii')
    obj = files['object']
    extra = []
    if target == 'windows-x64':
        subprocess.run(['objcopy', '-O', 'elf64-x86-64', '-j', '.text', obj, 'coff.o'],
                       cwd=work, check=True)
        obj = work/'coff.o'
        extra = ['-mabi=ms', '-D_WIN64', '-Wl,-z,noexecstack']
    for debug in ([], ['-DGYEOL_DEBUG']):
        subprocess.run(['gcc', '-O2', '-Wall', '-Wextra', '-Werror', *extra, *debug,
                        'call.c', obj, '-o', 'caller'], cwd=work, check=True)
        invoke([work/'caller'], work)
        suite.counts['nativeCalls'] += 1


def check(suite, target, gcc):
    files = suite.compile(DEMO, target, ('build',))
    if target == host:
        assert int(invoke([files['build']], suite.work).stdout) == 11
    files = suite.compile(program(), target)
    suite.replay(files, manifest=True, version=6)
    doc = json.loads(files['proof'].read_bytes())
    raw = files['object'].read_bytes()
    rows = {row['symbol']: row for row in doc['exports']}
    for ty, letter in [('f32', 'f'), ('f64', 'r')]:
        for n in range(1, 7):
            row = rows[f'sub{ty}_{n}']
            marker = 's' if target == 'linux-x64' else 'w'
            assert row['linkSymbol'].startswith('gyeol_v1_' + marker + (n+1)*letter + '_')
            leaf = bytes.fromhex(row['hex'])
            assert leaf == raw[row['offset']:row['offset']+len(leaf)]
            assert row['proof']['simdInstructions'] == n + 1 + 4*(n-1)
            assert leaf.endswith(bytes.fromhex('660f6ec0c3' if ty == 'f32' else '66480f6ec0c3'))
            if target == 'windows-x64':
                entry = row['entryOffset'] + 18
                for i in range(4, n):
                    prefix = 0xf3 if ty == 'f32' else 0xf2
                    move = bytes([prefix,15,16,132+8*i,36,96+8*i,0,0,0])
                    assert raw[entry:entry+9] == move
                    entry += 9
                assert raw[entry] == 0xe8
            suite.counts['directLeaves'] += 1
        # Demand every boundary transfer, including high XMM registers.
        for offset in (0, -3):
            broken = deepcopy(doc)
            bad = next(r for r in broken['exports'] if r['symbol'] == row['symbol'])
            code = bytearray(leaf)
            code[offset] ^= 1
            bad['hex'] = code.hex()
            path = suite.work/'damaged.json'
            path.write_text(json.dumps(broken), encoding='ascii')
            assert suite.cmd([suite.checker,path.name],1)['reason'] == 'invalid_leaf'
            suite.counts['replayRefused'] += 1
    if target == host:
        exe = files['build']
        actual = invoke([exe,str(LOW),str(NEG_ZERO)], suite.work).stdout
        assert list(map(int,actual.split())) == [LOW, NEG_ZERO, 4294967295, 10]
        for a, b in [(0, NEG_ZERO), (LOW, 0)]:
            assert invoke([exe,str(a),str(b)], suite.work, 2).stderr.startswith(b'R008 ')
        suite.counts['executed'] += 4
    if gcc:
        native_calls(suite, files, target)


def reject(suite):
    unit = suite.work/'wrong.gy'
    single = subtraction('f32', 1)
    for bad, reason in [
        (single.replace('0 4294967295','-1 0'), 'S353'),
        (single.replace('4294967295','4294967296'), 'S353'),
        (single.replace('a:f32','a:f64'), 'S305'),
        (single.replace('return a;', 'return f32_bits(a);'), 'S305'),
    ]:
        unit.write_text(bad, encoding='ascii')
        error = suite.cmd([cc, 'dev', 'check', '--export', unit, '--json'], 1)
        assert error['code'] == reason, error
        suite.counts['refused'] += 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gcc', action='store_true', help='exercise Linux GCC and objcopy for both x86-64 ABIs')
    args = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    with TemporaryDirectory() as folder:
        suite = Suite(Path(folder))
        for target in TARGETS:
            check(suite, target, args.gcc)
        reject(suite)
        print(json.dumps(dict(passed=sum(suite.counts.values()), **suite.counts)))
