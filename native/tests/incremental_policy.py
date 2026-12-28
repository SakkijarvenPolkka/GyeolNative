"""Check layout transitions and decision chains through ordinary and cached builds."""

import argparse
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from incremental_g03_audit import Audit, snapshot


def status(a):
    rows = (json.loads(line) for line in (a.work/'events.jsonl').read_text('utf8').splitlines())
    row, = [r for r in rows if r['index'] == a.count and r.get('cached')]
    return json.loads(row['stdout'])['incremental']


def transition(a, storage):
    # Both call graphs contain a leaf outside the changed component.
    # The record variant needs an extended activation. The compact
    # variant lacks independently propagated frame requirements.
    header = 'struct Cell { value:i64 }fn data(c:Cell)->i64{return c.value;}' if storage else ''
    extract = 'data(Cell(x))' if storage else 'x'
    for i, cyclic in enumerate([False, True, False, False]):
        rhs = 'right(n-1)+1' if cyclic else 'n'
        source = (header + 'fn left(n:i64)->i64{if n<1{return 0;}return ' + rhs + ';}'
                  'fn right(n:i64)->i64{return left(n);}'
                  'fn independent(n:i64)->i64{return n*7;}'
                  'fn main(x:i64)->i64{return right(x)+independent(x)+' + extract + ';}')
        label = ('extended' if storage else 'compact') + str(i)
        result = a.pair(label, source, 63, args=[7], mode='noop' if i==3 else 'refresh')
        stats = status(a)
        if i==0:
            prior = result
        if i in (1, 2):
            callers = {'main', 'left', 'right'}
            affected = callers if storage else callers | {'independent'}
            assert stats['invalidated'] == len(affected), (label, stats)
            assert stats['reusedBodies'] == 0, stats
        if i>=2:
            assert result == prior
        if i==3:
            assert stats['cache'] == 'hit'
    before = snapshot(a.cache)
    a.pair('bad member' if storage else 'bad symbol', source.replace('return n*7;', 'return absent;'), error='S303')
    assert snapshot(a.cache) == before


def physical(cache, image):
    raw = cache.read_bytes()
    head = struct.unpack_from('<26Q',raw)
    assert raw[:8] == b'GYEOLIC\0' and head[1] == len(raw) and head[4] == 2
    src = 208 + head[6] + head[8] + head[9] + head[10]*16
    base = src + head[11]
    at = base + head[14]*144
    end = base + head[15]
    assert raw[end:] == image
    groups = {}
    for i in range(head[14]):
        row = struct.unpack_from('<18Q',raw,base+i*144)
        at += row[9]*8
        top = at+row[13]*40
        assert top <= end
        records = list(struct.iter_unpack('<5q',raw[at:top]))
        for current, nxt in zip(records, records[1:]):
            # PLAN_BINARY sorts before PLAN_LOOP when their sites coincide.
            assert (current[0],current[3]<0) < (nxt[0],nxt[3]<0), (i, current, nxt)
        groups[i] = records
        at = top
    assert at == end
    return groups


def decisions(a):
    # Insert operations before a function so absolute token hashes move.
    # Its ordered local decisions and the physical image on restore must match.
    body = ''.join(f'x=x+{k};' for k in range(1, 48))
    total = sum(range(1,48))
    for i, shifts in enumerate((0,1,13,32,0)):
        before = 'y=y+1;'*shifts
        text = ('fn pad(n:i64)->i64{var y=n;'+before+'return y;}'
                'fn fold(n:i64)->i64{var x=n;'+body+'return x;}'
                'fn main(n:i64)->i64{return fold(n)+pad(n);}')
        image = a.pair(f'move sites {i}',text,2*17+total+shifts,args=[17],mode='refresh')
        plans = physical(a.cache,image)[2]
        assert len(plans)>1, plans
        if i==0:
            old = plans
            original = image
        else:
            assert plans == old
            assert status(a)['invalidated'] == 2, status(a)
    assert image == original


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit('Assertions required')
    audit = Audit(args.compiler.resolve(strict=True),args.out.resolve())
    for storage in (False,True):
        transition(audit,storage)
    decisions(audit)
    print(json.dumps(dict(passed=audit.count)))


if __name__ == '__main__':
    main()
