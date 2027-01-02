"""Check scalar scratch frames against machine contracts, objects and callers."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import re
from struct import pack, unpack_from
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scalar_stack_adapter import native_calls
from spec_auto import Suite, TARGETS
from variants import cc, host, invoke


def bits(kind, value):
    if kind == 'i64':
        return value
    return int.from_bytes(pack('<f' if kind == 'f32' else '<d', value), 'little', signed=kind == 'f64')


def generate(n, kind, depth=8):
    # Build a balanced, noncommutative tree to keep both sibling results
    # and their input registers live. Derive the caller's answer separately
    # with exact integers. All intermediate products fit the f32 mantissa.
    def tree(level, i):
        if level:
            left, x, a = tree(level-1, 2*i)
            right, y, b = tree(level-1, 2*i+1)
            return f'({left}-{right})', f'{op}sub({x},{y})', a-b
        axis = i % n
        scale = i+2
        word = bits(kind, scale)
        literal = str(scale) if not op else f'{kind}_from_bits({word})'
        return f'(a{axis}*{literal})', f'{op}mul(x{axis},{word})', values[axis]*scale

    op = '' if kind == 'i64' else kind
    name = f'deep_{kind}_{n}'
    values = [i+1 for i in range(n)]
    expr, claim, answer = tree(depth, 0)
    params = ','.join(f'a{i}:{kind}' for i in range(n))
    args = ','.join(str(v) if not op else f'{kind}_from_bits({bits(kind,v)})' for v in values)
    bounds = ' '.join(f'range{i}:{bits(kind,v) if op else v-1} {bits(kind,v)}'
                      for i, v in enumerate(values))
    source = (f'@spec {{{bounds} proof:auto result:{claim}}}\n'
              f'fn {name}({params})->{kind} {{return {expr};}}\n')
    call = f'{name}({args})'
    if op:
        call = f'{kind}_bits({call})'
    c_args = ','.join(map(str, values))
    return source, f'print({call});\n', bits(kind, answer), f'if ({name}({c_args}) != {answer}) return 1;\n'


def contracts(suite, target, source, proof):
    stack, size = proof['stackBytes'], proof['bytes']

    def constrained(limit, spills):
        annotation = (f'@machine_contract {{target:x86_64 max_bytes:{size} max_stack:{limit} '
                      f'allow_spill:{str(spills).lower()}}}\n')
        return source.replace('fn deep_', annotation+'fn deep_', 1)

    exact = suite.compile(constrained(stack, True), target, ('check', 'proof', 'object', 'build'))
    row, = json.loads(exact['proof'].read_bytes())['exports']
    assert row['proof']['stackBytes'] == stack and row['proof']['spills'] > 0
    failure = suite.compile(constrained(stack-1, True), target, reason='max_stack')['failure']
    assert (failure['actual'], failure['limit']) == (stack, stack-1), failure
    unit = suite.work/'strict.gy'
    unit.write_text(constrained(stack, False), encoding='ascii')
    out = suite.work/'absent'
    for mode in ('check', 'proof', 'object', 'build'):
        opts = ['--json'] if mode == 'check' else ['-o', out]
        issue = suite.cmd([cc, 'dev', mode, unit, *opts, '--target', target], 1)
        assert not out.exists() and issue['code'] == 'S325', issue
        pressure = issue['registerPressure']
        assert pressure['requiredAtSite'] > pressure['available']
        suite.counts['refused'] += 1


def altered_code(suite, files, doc, changes=()):
    # A matching proof/object mutation forces replay to examine the
    # instructions themselves before it can accept the recorded frame.
    row = doc['exports'][0]
    raw = files['object'].read_bytes()
    code = bytes.fromhex(row['hex'])
    stack = row['proof']['stackBytes']
    first = re.search(rb'[\x48\x4c]\x89[\x84\x8c\x94\x9c\xa4\xac\xb4\xbc]\x24\0{4}', code)
    assert first
    disp = first.start()+4
    for index, change in changes + (
            (first.start()+1, b'\x8b'),               # read before write
            (disp, pack('<I', 1)),                    # misaligned spill
            (disp, pack('<I', stack)),                # return address
            (disp, pack('<I', stack+8)),              # caller storage
            (len(code)-5, pack('<I', stack+8))):      # incorrect release
        mutated = code[:index]+change+code[index+len(change):]
        bad = deepcopy(doc)
        bad['exports'][0]['hex'] = mutated.hex()
        pos = row['offset']
        obj = suite.work/'modified.o'
        obj.write_bytes(raw[:pos]+mutated+raw[pos+len(code):])
        suite.replay(dict(files, object=obj), altered=bad, reason='invalid_leaf')
    for key in ('stackBytes', 'spills'):
        for remove in (False, True):
            bad = deepcopy(doc)
            proof = bad['exports'][0]['proof']
            if remove:
                del proof[key]
            else:
                proof[key] += 1
            suite.replay(files, altered=bad, reason='invalid_leaf')


def compare_coff(suite, proof, obj, reject=False):
    # Large machine-byte hex strings can exceed the default read quota.
    # Bound this invocation by the two files we actually generated.
    limit = max(proof.stat().st_size, obj.stat().st_size)
    report = suite.cmd([suite.checker, proof.name, '--object', obj.name,
                        '--max-bytes', str(limit)], int(reject))
    if reject:
        assert report['reason'] == 'object_mismatch', report
        suite.counts['replayRefused'] += 1
    else:
        assert report['objectCompared'] and report['exports'][0]['cases'] == 6
        suite.counts['replayed'] += 1


def check_coff(suite, files, rows):
    data = files['object'].read_bytes()
    def word(offset):
        return unpack_from('<I', data, offset)[0]

    text, xdata, pdata = word(40), word(80), word(120)
    bodies = [r for r in rows if r['proof']['stackBytes']]
    assert word(116) == 12*(len(bodies)+len(rows))
    # RUNTIME_FUNCTION records are sorted by section-relative start.
    # Stackless leaves have no body record. All adapters have one.
    fields = []
    for i, row in enumerate(bodies+rows):
        record = pdata+i*12
        first, last, unwind = unpack_from('<III', data, record)
        if i >= len(bodies):
            assert (first+text, last-first) == (row['entryOffset'], row['adapterBytes'])
            continue
        # UNWIND_INFO has a one-byte prologue length. Long sequences of
        # non-mutating probes precede the RUNTIME_FUNCTION coverage.
        allocation = b'\x48\x81\xec'+pack('<I', row['proof']['stackBytes'])
        sub = bytes.fromhex(row['hex']).index(allocation)
        assert first+text == row['offset']+(sub if sub+len(allocation) > 255 else 0)
        assert last+text == row['offset']+row['proof']['bytes']
        info = xdata+unwind
        version, prologue, count, frame, offset, op = data[info:info+6]
        assert version == 1 and frame == 0 and offset == prologue
        if op & 15 == 2:
            assert count == 1
            allocated = 8*((op >> 4)+1)
        elif op == 1:
            assert count == 2
            allocated = 8*unpack_from('<H', data, info+6)[0]
        else:
            assert op == 17 and count == 3 and data[info+10:info+12] == b'\0\0'
            allocated = word(info+6)
        assert allocated == row['proof']['stackBytes']
        assert text+first+prologue == row['offset']+sub+len(allocation)
        fields.extend((record, record+4, record+8, info+1, info+5))
        if op == 17:
            fields.extend((info+9, info+10))
    # Change only table bytes, leaving every arithmetic leaf untouched.
    obj = suite.work/'modified.obj'
    for p in dict.fromkeys(fields[:7]+fields[-7:]):
        modified = bytearray(data)
        modified[p] ^= 1
        obj.write_bytes(modified)
        compare_coff(suite, files['proof'], obj, reject=True)


def page_crossing(suite, target, gcc):
    # Every value feeds two chains in opposite order. Their sum is
    # twice the final term. Keep the specification independent of the
    # generated tree and require multiple guard page probes.
    page = 4096
    n = 3*(page//8)
    bindings = ''.join(f'let v{i}=x*{i+2}+y;\n' for i in range(n))
    forward = '+'.join(f'v{i}' for i in range(n))
    backward = '-'.join(f'v{i}' for i in reversed(range(n)))
    spec = (f'@spec {{range0:-1 1 range1:0 1 proof:exhaustive '
            f'result:mul(2,add(mul(x0,{n+1}),x1))}}\n')
    source = (spec+'fn large(x:i64,y:i64)->i64 {\n'+bindings+
              f'let a={forward};\nlet b={backward};\nreturn a+b;}}\n'
              'fn main(x:i64,y:i64)->i64 {return large(x,y);}')
    files = suite.compile(source, target, ('proof', 'object', 'header', 'build'))
    doc = json.loads(files['proof'].read_bytes())
    row, = doc['exports']
    stack = row['proof']['stackBytes']
    code = bytes.fromhex(row['hex'])
    assert stack >= 2*page and stack <= row['proof']['spills']*8
    probes = b''.join(b'\xf6\x84\x24'+pack('<i', -d)+b'\0'
                      for d in range(page, stack+1, page))
    assert code.startswith(probes+b'\x48\x81\xec'+pack('<I', stack))
    assert code in files['build'].read_bytes()
    suite.replay(files)
    suite.counts['pageProbes'] += stack//page
    # Duplicate a page or probe a partial page. The prologue span and
    # declared frame stay unchanged in both proof and object.
    altered_code(suite, files, doc,
                 ((len(probes)-5, pack('<i', -page)), (3, pack('<i', 1-page))))
    if target == 'windows-x64':
        check_coff(suite, files, [row])
    cases = [(x, y, 2*(x*(n+1)+y)) for x in (-1, 0, 1) for y in (0, 1)]
    if target == host:
        for x, y, expected in cases:
            output = invoke([files['build'], str(x), str(y)], suite.work).stdout
            assert int(output) == expected
            suite.counts['executed'] += 1
    if gcc:
        checks = ''.join(f'if (large({x},{y}) != {expected}) return 1;\n' for x, y, expected in cases)
        native_calls(suite, target, files, '#include "exports.h"\nint main(void) {\n'+checks+'return 0;}\n')


def long_prologues(suite, gcc):
    # Generate the same opposing dependency chains with two finite loops.
    # Common subexpressions keep the first chain's terms live until their
    # reverse uses, without requiring a source file full of local bindings.
    for n in (17000, 66000):
        # Budget 32 expansion steps per term in the two loops.
        work = (32*n+65535)//65536
        source = (f'@spec {{range0:-1 1 range1:0 1 work:{work} proof:exhaustive '
                  f'result:mul(2,add(mul(x0,{n+1}),x1))}}\n'
                  'fn large(x:i64,y:i64)->i64 {\n'
                  f'var a=0; var b=x*{n+1}+y;\n'
                  f'for i in 0..{n} {{a=a+(x*(i+2)+y);}}\n'
                  f'for i in 0..{n-1} {{b=b-(x*({n}-i)+y);}}\n'
                  'return a+b;}\nfn main()->i64{return large(1,1);}')
        modes = ('proof', 'object', 'header') if gcc else ('proof', 'object')
        files = suite.compile(source, 'windows-x64', modes)
        doc = json.loads(files['proof'].read_bytes())
        row, = doc['exports']
        stack = row['proof']['stackBytes']
        assert stack//4096*8+7 > 255 and (stack//8 > 65535) == (n == 66000)
        compare_coff(suite, files['proof'], files['object'])
        check_coff(suite, files, [row])
        suite.counts['longPrologues'] += 1
        if gcc:
            c = ('#include "exports.h"\nint main(void) {\n'
                 f'if (large(1,1) != {2*(n+2)} || large(-1,0) != {-2*(n+1)}) return 1;\n'
                 'return 0;}\n')
            native_calls(suite, 'windows-x64', files, c)


def exercise(suite, gcc):
    # Cross the GP and XMM register boundaries separately and include a
    # stackless leaf between bodies that require their own unwind records.
    samples = [generate(6, 'i64'), generate(3, 'i64', 1), generate(11, 'i64'),
               generate(9, 'f64'), generate(11, 'f32'), generate(6, 'f64')]
    decls, calls, answers, checks = zip(*samples)
    source = ''.join(decls)+'fn main()->unit {\n'+''.join(calls)+'}\n'
    c = '#include "exports.h"\nint main(void) {\n'+''.join(checks)+'return 0;}\n'
    for target in TARGETS:
        files = suite.compile(source, target)
        doc = json.loads(files['proof'].read_bytes())
        rows = doc['exports']
        assert len(rows) == len(samples)
        suite.replay(files)
        exe = files['build'].read_bytes()
        for i, row in enumerate(rows):
            proof = row['proof']
            assert proof['heapAllocations'] == proof['calls'] == 0
            depth = proof['stackBytes']
            assert depth % 8 == 0 and depth <= proof['spills']*8
            assert (depth > 0) == (proof['spills'] > 0) == (i != 1)
            assert bytes.fromhex(row['hex']) in exe
            suite.counts['leafCompared'] += 1
        if target == host:
            actual = invoke([files['build']], suite.work).stdout.splitlines()
            assert tuple(map(int, actual)) == answers
            suite.counts['executed'] += len(samples)
        if gcc:
            native_calls(suite, target, files, c)
        if target == 'windows-x64':
            check_coff(suite, files, rows)
        altered_code(suite, files, doc)
        standalone = decls[0]+'fn main()->unit {'+calls[0]+'}\n'
        contracts(suite, target, standalone, rows[0]['proof'])
        page_crossing(suite, target, gcc)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--gcc', action='store_true', help='exercise both C ABIs on x86-64 Linux')
    parser.add_argument('--stress', action='store_true', help='also check long COFF prologues and unscaled frames')
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        suite = Suite(Path(temp))
        exercise(suite, args.gcc)
        if args.stress:
            long_prologues(suite, args.gcc)
        print(json.dumps(dict(host=host, passed=sum(suite.counts.values()), **suite.counts)))
