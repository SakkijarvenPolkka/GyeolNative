"""Replay independent XMM ABI fixtures and reject malformed scalar v6 and v7 claims."""
from argparse import ArgumentParser
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from scalar_replay import container, document, encoded, row
from variants import cc, invoke, root, suffix
sys.path.insert(0, str(root / 'bootstrap'))
from scalar_proof import Refusal, encode, project


def identity(kind, count, *, name='pick', offset=64):
    """Generate low-lane transfers and return the last argument."""
    regs = (7, 6, 2, 1, 8, 9)
    prefix = bytearray()
    for i, reg in enumerate(regs[:count]):
        prefix.append(0x66)
        if kind == 'r' or reg >= 8:
            prefix.append((0x48 if kind == 'r' else 0x40) | (reg >> 3))
        prefix.extend([0x0f, 0x7e, 0xc0 + i*8 + (reg & 7)])
    last = regs[count-1]
    copy = bytes([0x48 if last < 8 else 0x4c, 0x89, 0xc0 + (last & 7)*8])
    restore = '660f6ec0c3' if kind == 'f' else '66480f6ec0c3'
    low = (1 << 32)-2*count if kind == 'f' else -(1 << 63)
    axes = [(low + 2*i, low + 2*i + 1) for i in range(count)]
    claim = row(name=name, axes=axes, result=f'x{count-1}', offset=offset, grid=None,
                terms=((-count,),), code=prefix.hex() + copy.hex() + restore)
    claim['linkSymbol'] = claim['linkSymbol'].replace('_s'+'i'*(count+1)+'_', '_s'+kind*(count+1)+'_')
    return claim


def run(work, verifier):
    totals = Counter()

    def replay(doc, reason=None, *, downgrade=False, version=6):
        raw = encoded(doc)
        (work/'proof.json').write_bytes(raw)
        args = [verifier, 'proof.json']
        if not reason or downgrade:
            obj = container(doc)
            companion = project(raw, obj)
            assert companion['version'] == version
            if downgrade:
                companion['version'] -= 1
            (work/'object.o').write_bytes(obj)
            (work/'manifest.json').write_bytes(encode(companion))
            args.extend(['--object', 'object.o', '--manifest', 'manifest.json'])
        status = 2 if downgrade else int(reason is not None)
        verdict = json.loads(invoke(args, work, status).stdout)
        assert verdict.get('reason') == reason and verdict['ok'] is (not reason), verdict
        if reason:
            totals['refused'] += 1
        else:
            assert verdict['objectCompared'] and verdict['manifestCompared']
            totals['checked'] += 1

    for kind in ('f', 'r'):
        for count in range(1, 7):
            replay(document(identity(kind, count)))
        direct = identity(kind, 2)
        # A version 5 claim first must not hide a later v6 identity.
        old = row(name='zero', axes=[(0, 0)], grid=None, result='f32add(x0,x0)',
                  terms=((-1,), (-1,), (-81,)))
        replay(document(old, identity(kind, 2, offset=80)))
        old['offset'] = direct['offset'] + (direct['proof']['bytes'] + 15) // 16 * 16
        replay(document(direct, old))
        replay(document(direct), 'unsupported_version', downgrade=True)

        # The expected operations are valid throughout. Test transmission
        # of the ABI itself without masking decoding errors by object checks.
        prefix = 4 if kind == 'f' else 5
        for position, flip in [(prefix-1, 8), (prefix-1, 1), (prefix-1, 64),
                               (2*prefix-1, 8), (-2, 1), (-2, 8), (-1, 1)]:
            bad = deepcopy(direct)
            code = bytearray.fromhex(bad['hex'])
            code[position] ^= flip
            bad['hex'] = code.hex()
            replay(document(bad), 'invalid_leaf')
        for letters, reason in [('izf', 'binding_mismatch'), ('iii', 'invalid_leaf'),
                                ('ifr', 'invalid_leaf' if kind=='f' else 'invalid_range'),
                                ('rrr' if kind=='f' else 'fff', 'invalid_leaf' if kind=='f' else 'invalid_range')]:
            bad = deepcopy(direct)
            bad['linkSymbol'] = bad['linkSymbol'].replace('_s'+kind*3+'_', '_s'+letters+'_')
            replay(document(bad), reason)
        wrong = deepcopy(direct)
        wrong['hex'] = wrong['hex'].replace('4889f0', '4889f8')
        replay(document(wrong), 'spec_mismatch')

    for key, value in [('min', -1), ('max', 1 << 32)]:
        bad = identity('f', 1)
        axis, = bad['inputRanges']
        axis[key] = value
        bad['spec']['cases'] = axis['max'] - axis['min'] + 1
        replay(document(bad), 'invalid_range')
        try:
            project(encoded(document(bad)), container(document(bad)))
        except Refusal as error:
            assert error.details['reason'] == 'invalid_range'
            totals['invalidEncoding'] += 1
        else:
            raise AssertionError('A binary32 encoding escaped the low word.')

    # A MOVD result would truncate high bits. Do not accept the untruncated
    # i64 as the output, even if RAX equals the supplied reference exactly.
    bad = identity('f', 1)
    bad['spec']['result'] = '4294967296'
    bad['hex'] = bad['hex'].replace('4889f8', '48b80000000001000000')
    bad['proof']['bytes'] = len(bad['hex']) // 2
    replay(document(bad), 'invalid_leaf')

    # A direct incoming word may only be returned through MOVD if its
    # type guarantees a zero high half. Recompute both binding words in
    # an independent fixture so the decoder alone must reject truncation.
    bad = row(axes=[(1 << 32, 1 << 32)], grid=None, code='4889f8660f6ec0c3')
    bad['linkSymbol'] = bad['linkSymbol'].replace('_sii_', '_sfi_')
    replay(document(bad), 'invalid_leaf')

    # The two integer inputs use RDI and RSI. XMM0 must land in RDX.
    mixed = row(name='mixed', axes=[(-1,0), (0,1), (-1,0)], grid=None, result='x1',
                terms=((-2,),), offset=80, code='660f7ec24889d0c3')
    mixed['linkSymbol'] = mixed['linkSymbol'].replace('_siiii_', '_siifi_')
    v6 = identity('f', 1)
    replay(document(v6, mixed), version=7)
    replay(document(v6, mixed), 'unsupported_version', downgrade=True, version=7)
    mixed['offset'] = 64
    replay(document(mixed, identity('f', 1, offset=80)), version=7)

    # The Python projector validates just the operator grammar. Correct
    # evaluation and final binding are checked separately during replay.
    for bits in (32, 64):
        for name in ('fma', 'sin', 'cos', 'exp', 'log'):
            valid = 3 if name == 'fma' else 1
            for n in (valid-1, valid, valid+1):
                term = f'f{bits}{name}(' + ','.join(['x0']*n) + ')'
                doc = document(row(result=f'f{bits}add(x0,{term})', axes=[(0, 0)], grid=None))
                try:
                    candidate = project(encoded(doc), container(doc))
                except Refusal as error:
                    assert n != valid and error.details['reason'] == 'invalid_formula', error
                else:
                    assert n == valid and candidate['version'] == 6
                totals['grammar'] += 1
    return dict(ok=True, passed=sum(totals.values()), **totals)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--checker', type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    with TemporaryDirectory() as temp:
        work = Path(temp)
        if args.checker:
            checker = args.checker.resolve(strict=True)
        else:
            checker = work/('verify' + suffix)
            invoke([cc, 'dev', 'build', root/'verify_scalar.gy', '-o', checker], work)
        print(json.dumps(run(work, checker)))
