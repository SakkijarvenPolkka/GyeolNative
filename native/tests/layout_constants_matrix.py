"""Compare complete GNU as includes and assembled .quad data on Linux x64."""
from itertools import product
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
import ctypes as c
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from layout_constants import fixture, sources
from variants import cc, host, invoke, root


def matrix():
    # Each ordered width triple appears once with native padding and once
    # with a union reserving the first 32 bytes for its first two members.
    widths = dict(u8=c.c_uint8, u16=c.c_uint16, u32=c.c_uint32, i64=c.c_int64)
    code, expected = [], {}
    for n, types in enumerate(product(widths, repeat=3)):
        for gap in (False, True):
            name = ('V' if gap else 'N') + str(n)
            a, b, d = types
            hole = ' @offset(32)' if gap else ''
            code.append(f'struct {name} @layout {{b2:{a},_last:{b},b:{d}{hole}}}')
            fields = [('b2', widths[a]), ('_last', widths[b])]
            if gap:
                head = type('Head', (c.Structure,), dict(_fields_=fields))
                slot = type('Slot', (c.Union,), dict(_fields_=[('head', head), ('reserve', c.c_uint8*32)]))
                fields = [('slot', slot)]
            row = type(name, (c.Structure,), dict(_fields_=fields+[('b', widths[d])]))
            first = head if gap else row
            expected['GYEOL_SIZE_'+name] = c.sizeof(row)
            expected['GYEOL_ALIGN_'+name] = c.alignment(row)
            expected['GYEOL_OFFSET_'+name+'_B2'] = first.b2.offset
            expected['GYEOL_OFFSET_'+name+'__LAST'] = first._last.offset
            expected['GYEOL_OFFSET_'+name+'_B'] = row.b.offset
    return code, expected


def limits():
    # Names differ at the last legal byte. Two wide offsets have identical
    # low words. No storage is allocated for either of the sparse layouts.
    stem, member = 'R'+'_'*126, 'd'*127
    rows = [
        'struct Private {later:i64 @offset(16),earlier:bool}',
        'struct Owned {rows:vec[i64],labels:map[str,i64]}',
        f'struct {stem}a @layout {{{member}x:u8,{member}y:u32}}',
        f'struct {stem}b @layout {{only:i64}}',
        'struct Limit @layout {last:u8 @offset(9223372036854775806)}',
        'struct Far @layout {a:i64 @offset(2147483648),b:i64 @offset(6442450944),'
        'tail:i64 @offset(9223372036854775792)}',
    ]
    expected = {
        'GYEOL_SIZE_'+stem+'A': 8, 'GYEOL_ALIGN_'+stem+'A': 4,
        'GYEOL_OFFSET_'+stem+'A_'+member.upper()+'X': 0,
        'GYEOL_OFFSET_'+stem+'A_'+member.upper()+'Y': 4,
        'GYEOL_SIZE_'+stem+'B': 8, 'GYEOL_ALIGN_'+stem+'B': 8,
        'GYEOL_OFFSET_'+stem+'B_ONLY': 0,
        'GYEOL_SIZE_LIMIT': 2**63-1, 'GYEOL_ALIGN_LIMIT': 1,
        'GYEOL_OFFSET_LIMIT_LAST': 2**63-2,
        'GYEOL_SIZE_FAR': 2**63-8, 'GYEOL_ALIGN_FAR': 8,
        'GYEOL_OFFSET_FAR_A': 2**31, 'GYEOL_OFFSET_FAR_B': 3*2**31,
        'GYEOL_OFFSET_FAR_TAIL': 2**63-16,
    }
    return rows, expected


def verify_include(folder, writer, rows, expected, entry):
    folder.mkdir()
    keys = sorted(expected)
    text = ''.join(f'.equiv {key}, {expected[key]}\n' for key in keys).encode()
    source = folder/'source.gy'
    for target, order in [('linux-x64', rows), ('windows-x64', reversed(rows))]:
        source.write_bytes(('\n'.join(order)+'\n'+entry).encode())
        report = invoke([cc, 'inspect', source, '--json', '--target', target], folder).stdout
        name = target+'.inc'
        invoke([writer, '-o', name], folder, raw=report)
        actual = (folder/name).read_bytes()
        assert actual == text, (folder, target, len(actual), len(text))
    data = '.include "linux-x64.inc"\n.section .rodata\n'+''.join('.quad '+k+'\n' for k in keys)
    run(['as', '-o', 'data.o'], input=data.encode(), cwd=folder, check=True, timeout=20)
    run(['objcopy', '-O', 'binary', '--only-section=.rodata', 'data.o', 'data.bin'],
        cwd=folder, check=True, timeout=20)
    assert (folder/'data.bin').read_bytes() == b''.join(expected[k].to_bytes(8, 'little') for k in keys)
    return len(keys)


def reject_inconsistent(work, writer):
    report = invoke([cc, 'inspect', fixture, '--json'], work).stdout
    cases = [
        ('misaligned', lambda r: r['fields'][2].update(offsetBytes=5), b'misaligned'),
        ('overlap', lambda r: r['fields'][4].update(offsetBytes=15), b'overlap'),
        ('wrong-alignment', lambda r: r.update(alignmentBytes=4), b'invalid size or alignment'),
        ('excess-padding', lambda r: r.update(payloadBytes=32), b'invalid size or alignment'),
        ('bad-type', lambda r: r['fields'][1].update(type='bool'), b'storage type'),
        ('absent-type', lambda r: r['fields'][1].pop('type'), b'missing type'),
        ('absent-alignment', lambda r: r.pop('alignmentBytes'), b'missing alignmentBytes'),
        ('empty-row', lambda r: r.clear(), b'missing name'),
        ('duplicate-offset', lambda r: r['fields'][4].update(offsetBytes=8), b'overlap'),
        ('past-end', lambda r: r['fields'][4].update(type='i64', offsetBytes=23), b'outside layout'),
    ]
    for tag, change, error in cases:
        doc = json.loads(report)
        packet = next(r for r in doc['structs'] if r['name'] == 'Packet')
        doc['structs'].reverse()  # a valid external layout now precedes the broken one
        change(packet)
        name = tag+'.inc'
        p = run([writer, '-o', name], input=json.dumps(doc).encode(), capture_output=True,
                cwd=work, timeout=20)
        assert p.returncode == 1 and error in p.stderr and not p.stdout, (tag, p)
        assert not (work/name).exists(), tag
    return len(cases)


if __name__ == '__main__':
    if not __debug__ or host != 'linux-x64':
        raise SystemExit('enable assertions on Linux x64 with GNU as and objcopy')
    with TemporaryDirectory(dir=root/'build', prefix='layout-matrix-') as temp:
        work = Path(temp)
        writer = work/'writer'
        invoke([cc, 'build-many', '-o', writer, *sources], work)
        natural = verify_include(work/'matrix', writer, *matrix(), 'fn main()->unit{}')
        wide = verify_include(work/'limits', writer, *limits(),
                              '@spec {range0:0 1 result:add(x0,1)} fn inc(x:i64)->i64{return x+1;}')
        rejected = reject_inconsistent(work, writer)
        print(json.dumps(dict(passed=natural+wide+rejected, assembledConstants=natural+wide,
                              rejectedReports=rejected, inspectTargets=2)))
