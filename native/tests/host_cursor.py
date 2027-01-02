"""Check the native image cursor against unbounded arithmetic and a sparse test host."""
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from front64_lanes import DRIVER, declaration, run
from variants import root, cc, invoke, suffix

HI = (1 << 63) - 1
LO = -(1 << 63)
WORD = 0xD7A41F8C
IMAGE = HI

# Reuse the existing cell protocol. The fake device records reads, writes,
# callbacks and the failure latch independently of the cursor calculations.
DEVICE = """
fn put(idx:i64,v:i64)->i64 {
    if idx==C_H_OUT && get(-1)!=0 {return -1;}
    print(2);print(idx);print(v);return v;
}
fn output_at(at:i64)->i64 { _=put(-2,at);return get(-3); }
fn write_word(at:i64,v:i64)->i64 { _=fix(at,v);return get(-4); }
fn emit(op:i64,v:i64)->i64 {return fix(op,v);}
fn x64_byte(v:i64)->i64 {return hs_b(v);}
fn main(op:i64,at:i64,value:i64,unused:i64)->unit {
    _=read_cell();_=read_cell();
    var result=0;
    if op==1 {result=hs_dword(at,value);}
    if op==2 {result=hs_byte(at,value);}
    if op==3 {result=hs_reserve(value);}
    if op==4 {result=hs_seek(at);}
    if op==5 {result=hs_b(value);}
    if op==6 {result=hs_i(value);}
    print(9);print(result);
}
"""


def harness():
    def source(k):
        return (root/'src'/(k+'.gy')).read_text(encoding='utf8')
    scan = source('host_scan')
    wanted = ('hs_fail', 'hs_limit', 'hs_slot', 'hs_write', 'hs_dword',
              'hs_octet', 'hs_byte', 'hs_seek', 'hs_reserve', 'hs_b', 'hs_i')
    body = '\n'.join([*(declaration(scan, n) for n in wanted),
                      *(declaration(DRIVER, n) for n in ('get', 'fix', 'read_cell')),
                      declaration(source('word_x64'), 'x64_le'), DEVICE])
    constants = {}
    for m in re.finditer(r'^const (\w+)\s*=\s*(\d+);', scan+'\n'+source('arena'), re.M):
        if re.search(r'\b'+m[1]+r'\b', body):
            constants[m[1]] = int(m[2])
    return ''.join(f'const {k}={v};\n' for k, v in constants.items())+body, constants


def exercise(exe, c):
    passed = 0

    def check(op, at, value, cap, *, origin=0, gir=0, mode=0, device=0, callback=False, fail=''):
        nonlocal passed
        current = 17 if op in (1, 2, 4) else at
        mem = {c['C_H_OUT']:current, c['C_H_ORIGIN']:origin, c['C_H_CAPACITY']:cap,
               c['C_GIR_BOUND']:gir, c['C_ARTIFACT_MODE']:mode, c['C_SYSTEM_TARGET']:device,
               c['C_H_IN']:23, c['C_CALLBACK']:int(callback),
               -1:int(fail=='cursor'), -3:-1 if fail=='read' else WORD, -4:-1 if fail=='write' else 0}
        writes = []
        actual = run(exe, op, at, value, memory=mem, fixes=writes)
        n = {3:value, 5:1, 6:4}.get(op, 0)
        # Arbitrary precision, independently of the order of the native checks.
        valid = (at >= 0 and n >= 0 and at+n+4 <= cap and origin >= 0
                 and origin+at+n+4 <= HI and fail!='cursor')
        advance = n if valid else 0
        address = origin+at
        read = valid and op in (2, 5) and 0 <= value <= 255 and not callback
        expected = []
        if callback:
            expected = [[c['K_APPEND_BYTE'], value >> (8*i) & 255] for i in range(n)]
        elif read and fail!='read':
            expected = [[address, (WORD & ~255) | value]]
        elif valid and op in (1, 6):
            expected = [[address, value]]
        success = valid and not fail and (op not in (2, 5) or 0 <= value <= 255)
        end = at if op==4 and success else current+advance
        result = (at if op in (3, 4) else 0) if success else -1
        observed = actual, writes, mem.get(-2), mem[c['C_H_OUT']], mem.get(c['C_H_BAD'], 0)
        wanted = result, expected, address if read else None, end, 0 if success else 24
        assert observed == wanted, (op, at, value, cap, origin, fail, observed, wanted)
        passed += 1

    # Patch and append for compiler, nested, device, GIR executable and file windows.
    for cap, args in ((c['H_LIMIT'], {}), (37, dict(origin=511)),
                      (IMAGE, dict(device=1)), (IMAGE, dict(gir=1, mode=3)),
                      (HI, dict(gir=1, mode=1)), (HI, dict(gir=1, mode=2))):
        for op, value, n in ((1, -1, 0), (2, 0, 0), (3, 7, 7), (4, 0, 0),
                             (5, 255, 1), (6, 0x81234567, 4)):
            for over in (0, 1):
                check(op, cap-4-n+over, value, cap, **args)
    for at in ((1 << 31)-1, 1 << 31, (1 << 31)+1, (1 << 32)-1, 1 << 32, (1 << 32)+1):
        check(1, at, WORD, IMAGE, device=1)
    nested = dict(origin=11)
    for at, value in ((-1, 0), (LO, 1), (0, -1), (0, LO), (0, HI), (0, 0), (HI, HI)):
        check(3, at, value, 19, **nested)
    for base in (-1, HI-9, HI-8, HI):
        check(5, 4, 63, 100, origin=base)
    for v in (-1, 256):
        check(2, 8, v, 16, **nested)
    for cause in ('cursor', 'read', 'write'):
        check(5, 2, 7, 16, fail=cause, **nested)
    check(6, 2, 0xFE012345, 16, callback=True, **nested)
    return passed


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('enable assertions')
    text, constants = harness()
    with TemporaryDirectory(prefix='host-cursor-', dir=root/'build') as folder:
        work = Path(folder)
        src, exe = work/'cursor.gy', work/('cursor'+suffix)
        src.write_text(text, encoding='utf8')
        invoke([cc, 'dev', 'build', src, '-o', exe], work)
        print(json.dumps(dict(passed=exercise(exe, constants))))
