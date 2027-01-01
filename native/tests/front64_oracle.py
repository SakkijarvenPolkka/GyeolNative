"""Exact integer reference for 64-bit metadata and signed wrapping program values.

These are mathematical vectors, not a compiler API. Sizes are bytes, spans are
half open. Input and result range errors never have a truncated numeric result.
"""
from itertools import product
from pathlib import Path
import argparse
import json
import struct

SIGN = 1 << 63
LO, HI = -SIGN, SIGN-1
UHI = (1 << 64)-1
BOUNDARIES = (1 << 31, 1 << 32)
LAYOUT = HI


def vicinity(*points):
    return sorted({p+d for p in points for d in (-1, 0, 1)})


def word(v):
    """Ordinary .gy/GIR1 arithmetic wraps. Offsets and counts must not."""
    return (v+SIGN) % (1 << 64)-SIGN


def representable(value, unsigned=False):
    return 0 <= value <= UHI if unsigned else LO <= value <= HI


def checked(op, a, b, unsigned=False):
    if not (representable(a, unsigned) and representable(b, unsigned)):
        raise ValueError('input range')
    if op == 'add':
        result = a+b
    elif op == 'sub':
        result = a-b
    elif op == 'mul':
        result = a*b
    else:
        raise ValueError('unknown operation')
    if not representable(result, unsigned):
        raise OverflowError('result range')
    return result


def extent(base, count, width, align, unsigned=False):
    """Align a nonnegative base, then reserve count full rows, including padding."""
    if base < 0 or count < 0 or width < 1 or align < 1 or align & (align-1):
        raise ValueError('geometry')
    if not all(representable(n, unsigned) for n in (base, count, width, align)):
        raise ValueError('input range')
    start = ((base+align-1)//align)*align
    end = start+count*width
    if not representable(end, unsigned):
        raise OverflowError('result range')
    return (start, end)


def access(size, offset, width):
    """All comparisons use mathematical integers, including offset+width."""
    return (0 <= size <= HI and 0 <= offset <= HI and 0 < width <= HI
            and offset+width <= size)


def relative32(site, length, target):
    """site is the start of the instruction. Inputs are nonnegative i64 offsets."""
    if min(site, target)<0 or length<1 or max(site, length, target)>HI:
        raise ValueError('input range')
    next_ip=checked('add',site,length)
    delta=checked('sub',target,next_ip)
    if not -(1<<31)<=delta<(1<<31):
        raise OverflowError('rel32 range')
    return dict(delta=delta, littleEndian=struct.pack('<i',delta).hex())


def layout(code, data, constants):
    """Already placed byte counts. Include any required padding in each extent."""
    if not all(0 <= n <= UHI for n in (code, data, constants)):
        return 'invalid-size'
    if code+data+constants > LAYOUT:
        return 'placement-limit'
    return 'fits'


def expected_spill(live_ends, start, end, limit):
    """An independent linear search is enough for this oracle. No packed key."""
    if min(start, end, limit) < 0 or end <= start or max(start, end, limit) > HI:
        raise ValueError('interval')
    expired = [(last, i) for i, last in enumerate(live_ends) if last <= start]
    slot = min(expired)[1] if expired else len(live_ends)
    if slot >= limit:
        return -1
    if slot == len(live_ends):
        live_ends.append(end)
    else:
        live_ends[slot] = end
    return slot


def outcome(f, *args):
    try:
        return dict(ok=True, value=f(*args))
    except (ValueError, OverflowError) as err:
        return dict(ok=False, error=str(err))


def vectors():
    for unsigned in (False, True):
        low, high = (0, UHI) if unsigned else (LO, HI)
        domain = 'u64' if unsigned else 'i64'
        values = vicinity(low, 0, *BOUNDARIES, SIGN, high)
        if not unsigned:
            values = sorted(set(values+vicinity(*(-x for x in BOUNDARIES))))
        for op, a, b in product(('add', 'sub', 'mul'), values, values):
            yield dict(domain=domain, op=op, args=[a,b], **outcome(checked,op,a,b,unsigned))
        for width in (1,3,8,16,4096):
            for n in vicinity(0,*BOUNDARIES,high//width,high):
                for base, alignment in ((0,1), (3,8), (high-7,8), (high,4096)):
                    args = base,n,width,alignment
                    yield dict(domain=domain, op='extent', args=args,
                               **outcome(extent,*args,unsigned))
    for size in (0, 7, 8, 16, *BOUNDARIES, HI):
        for width in (1,8):
            for off in vicinity(LO,0,size-width,*BOUNDARIES,HI):
                yield dict(domain='i64', op='access', args=[size,off,width], ok=access(size,off,width))
    for site,length in product((-1,0,4096,1<<32,HI-7,HI-4,HI,HI+1),(4,5,6,7)):
        targets=[site+length+d for d in vicinity(-(1<<31),0,(1<<31)-1)]
        for target in sorted(set(targets+[-1,0,1,HI,HI+1])):
            args=site,length,target
            yield dict(domain='rel32',op='relative',args=args,**outcome(relative32,*args))
    # Only size arithmetic, no large programs or allocations here.
    for code in vicinity(0,1<<22,1<<26,1<<30,1<<31,1<<32,LAYOUT):
        for tail in vicinity(0, LAYOUT-code, UHI):
            data = (tail//2) if tail >= 0 else tail
            args = code,data,tail-data
            yield dict(domain='placement', op='layout', args=args, verdict=layout(*args))


def self_check():
    if not __debug__:
        raise RuntimeError('enable Python assertions')
    for row in vectors():
        args, op = row['args'],row['op']
        top = UHI if row['domain']=='u64' else HI
        bottom = 0 if top == UHI else LO
        if op in ('add','sub','mul'):
            a,b = args
            valid = all(bottom <= v <= top for v in args)
            if op=='add':
                valid &= bottom-b <= a <= top-b
            elif op=='sub':
                valid &= bottom+b <= a <= top+b
            elif a and b:
                valid &= abs(a) <= (top if (a<0)==(b<0) else -bottom)//abs(b)
            assert row['ok']==valid, row
            if valid:
                value = row['value']
                if op=='add':
                    assert value-b==a
                elif op=='sub':
                    assert value+b==a
                elif b:
                    assert divmod(value, b)==(a,0)
                else:
                    assert value==0
        elif op=='extent':
            base, count, width, align = args
            start = base + (-base % align)
            valid = 0 <= start <= top and 0 <= count <= (top-start)//width
            assert row['ok']==valid, row
            if valid:
                assert row['value']==(start,start+count*width)
        elif op=='access':
            size,off,width = args
            assert row['ok']==(0 <= off <= size-width)
        elif op=='relative':
            site,length,target=args
            after=site+length
            valid=0<=site<=HI-length and 0<=target<=HI and target-(1<<31)<after<=target+(1<<31)
            assert row['ok']==valid,row
            if valid:
                value=row['value']
                raw=bytes.fromhex(value['littleEndian'])
                assert len(raw)==4 and int.from_bytes(raw,'little',signed=True)==value['delta']
                assert after+value['delta']==target,row
            elif min(site,target)>=0 and max(site,target)<=HI:
                assert row['error']==('result range' if after>HI else 'rel32 range'),row
        else:
            assert op=='layout'
            code,data,const = args
            if min(args)<0 or max(args)>UHI:
                verdict='invalid-size'
            else:
                verdict='fits' if data <= LAYOUT-code-const else 'placement-limit'
            assert row['verdict']==verdict
    assert word(HI+1)==LO and word(LO-1)==HI and word(UHI)==-1
    for x in (1<<22, 1<<26, 1<<30):
        assert layout(x,0,0)=='fits'
    assert layout((1<<30)+1,0,0)=='fits'
    assert layout(1<<30,1<<29,1<<29)=='fits'
    assert layout(1<<30,1<<29,(1<<29)+1)=='fits'
    assert layout(1<<31,1<<30,(1<<30)-1)=='fits'
    assert layout(1<<31,1<<30,1<<30)=='fits'
    assert layout(HI-4096,2048,2048)=='fits'
    assert layout(HI-4096,2048,2049)=='placement-limit'


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out',type=Path,required=True)
    path=parser.parse_args().out
    self_check()
    with path.open('x',encoding='ascii',newline='\n') as out:
        for row in vectors():
            out.write(json.dumps(row,separators=(',',':'))+'\n')
    print('Exact integer vectors checked and written to',path)
