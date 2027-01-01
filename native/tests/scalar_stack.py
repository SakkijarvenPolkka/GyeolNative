"""Signature-sized scalar arithmetic, machine input slots and ABI interop."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
import random
import re
import struct
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scalar_mixed import matrix
from spec_auto import Suite, TARGETS, LOW, HIGH
from variants import host, invoke, root


def generated(arity, method, wrong=False):
    last = arity - 1
    ranges = [(f'range{i}:{i} {i}') for i in range(arity)]
    args = [str(i) for i in range(arity)]
    params = ','.join(f'a{i}:i64' for i in range(arity))
    if method == 'auto':
        ranges[last] = f'range{last}:{LOW} {HIGH}'
        value, result = f'a{last} ^ a1', f'bxor(x1,x{last})'
        expected = last ^ 1
    else:
        ranges[last] = f'range{last}:0 {last}'
        value, result = f'a{last} + a1', f'add(x1,x{last})'
        expected = last + 1
    # Declaration order does not determine the index of a range.
    random.Random(arity).shuffle(ranges)
    source = ('@spec {' + ' '.join(ranges) + f' proof:{method} result:{result}}}\n'
              f'fn wide({params})->i64 {{return {value}{" + 1" if wrong else ""};}}\n')
    main = 'fn main()->i64 {return wide(' + ','.join(args) + ');}\n'
    return source, main, expected


def slots(suite, files):
    raw = json.loads(files['proof'].read_bytes())
    row, = raw['exports']
    code = bytes.fromhex(row['hex'])
    reads = list(re.finditer(rb'[\x44\x48\x4c]?\x8b[\x84\x8c\x94\x9c\xa4\xac\xb4\xbc]\x24(.{4})', code, re.S))
    assert {int.from_bytes(item[1], 'little') for item in reads} == {8, 16}
    def reject(changed):
        bad = deepcopy(raw)
        bad['exports'][0]['hex'] = changed.hex()
        # Keep proof and object in agreement, so the independent decoder
        # itself must catch each change.
        offset = row['offset']
        data = files['object'].read_bytes()
        other = suite.work/'modified.o'
        other.write_bytes(data[:offset] + changed + data[offset+len(changed):])
        suite.replay(dict(files, object=other), altered=bad, reason='invalid_leaf')
    for read in reads:
        off = read.start(1)
        for disp in (0, 1, 7, 24, -8, 0x7ffffff8):
            reject(code[:off] + struct.pack('<i', disp) + code[off+4:])
        # Change MOV to a store, or change the base from RSP.
        for i, b in ((off-3, 0x89), (off-1, 0x25)):
            reject(code[:i] + bytes([b]) + code[i+1:])
        if code[read.start()] in (0x48, 0x4c):
            reject(code[:off] + struct.pack('<i', 16) + code[off+4:])
    # The saved floating operand bank is immutable and typed.
    assert code.startswith(bytes.fromhex('440f28c0'))
    reject(code[:3] + bytes([0xc1]) + code[4:])
    bad = deepcopy(raw)
    bad['exports'][0]['spec']['result'] = row['spec']['result'].replace('x14', 'x16')
    suite.replay(files, altered=bad, reason='invalid_formula')


def exercise(suite, gcc):
    demo = (root / 'examples/scalar_stack.gy').read_text('ascii')
    rng = random.Random(1729)
    signatures = ['i'*8, 'i'*16, 'r'+'fr'*5, 'f'+'i'*7+'fr'*6, 'i'+'fr'*6+'i'*8]
    signatures += [result + ''.join(rng.choices('ifr', k=n))
                   for n in (7, 8, 9, 13, 14, 15, 17, 23, 31, 37) for result in 'ifr']
    for target in TARGETS:
        matrix(suite, target, signatures, gcc)
        files = suite.compile(demo, target)
        suite.replay(files, manifest=True, version=8)
        slots(suite, files)
        if target == host:
            assert int(invoke([files['build']], suite.work).stdout) == (0x3f800000 ^ 13)
            suite.counts['executed'] += 1
    for n, method in ((7,'exhaustive'), (17,'poly'), (63,'exhaustive'),
                      (64,'poly'), (65,'auto'), (129,'exhaustive'), (257,'auto')):
        source, main, answer = generated(n, method)
        bare = suite.compile(source, 'bare-x64', ('proof',))
        ref, = json.loads(bare['proof'].read_bytes())['exports']
        assert len(ref['inputRanges']) == n
        for target in TARGETS:
            files = suite.compile(source + main, target)
            suite.replay(files, manifest=True, version=8)
            row, = json.loads(files['proof'].read_bytes())['exports']
            assert row['hex'] == ref['hex'] and len(row['inputRanges']) == n
            assert row['arithmetic'] == {'poly':'polynomial', 'auto':'bitvector',
                                        'exhaustive':'exhaustive'}[method]
            if target == host:
                assert int(invoke([files['build']], suite.work).stdout) == answer
                suite.counts['executed'] += 1
            if method == 'poly':
                assert row['spec']['grid'] == [1]*(n-1) + [2]
            if method == 'exhaustive':
                wrong = generated(n, method, True)[0]
                failure = suite.compile(wrong + main, target, reason='spec_mismatch')['failure']
                assert failure['inputs'] == list(range(n-1)) + [0]
                assert failure['actual'] == failure['expected'] + 1
        # A sparse machine contract validates a different positional layout
        # from an all-input arithmetic claim and must not supply a proof.
        sparse = (f'@machine_contract {{target:x86_64 range{n-1}:0 1000 max_bytes:128}}\n'
                  + source.split('\n', 1)[1])
        files = suite.compile(sparse, host, ('proof', 'header'))
        row, = json.loads(files['proof'].read_bytes())['exports']
        assert row['arithmetic'] == 'unverified' and 'spec' not in row
        assert [r['argument'] for r in row['inputRanges']] == [n-1]


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--gcc', action='store_true')
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        suite = Suite(Path(temp))
        exercise(suite, args.gcc)
        print(json.dumps(dict(host=host, passed=sum(suite.counts.values()), **suite.counts)))
