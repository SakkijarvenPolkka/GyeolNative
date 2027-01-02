"""Independent endian oracle for Result tags, full-word bounds and aliased views."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,struct,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import cc,host,invoke,root,suffix

if not __debug__: raise RuntimeError('endian checks require assertions')
formats={1:'B',2:'H',4:'I',8:'q'}
minimum=-(1<<63)
maximum=(1<<63)-1

def swap(value,width):
    # Repeated division also extracts low bytes of a negative Python integer.
    result=0
    for _ in range(width):
        value,digit=divmod(value,256)
        result=result*256+digit
    if result>maximum: result-=1<<64
    return result

def expected(view,offset,width,value):
    if width not in formats: return ['false']+['err width']*4
    rows=['true','ok '+str(swap(value,width))]
    # Python addition cannot overflow. Use struct directly for each byte order.
    if offset<0 or offset+width>len(view): return rows+['err bounds']*3
    changed=bytes([view[0]^255])+view[1:]
    for order,data in (('<',view),('>',view),('<',changed)):
        number,=struct.unpack_from(order+formats[width],data,offset)
        rows.append('ok '+str(number))
    return rows

def cases():
    # The same decimal payload can be either a valid i64 or an error string.
    yield 'tags',b'\xff'*8,0,8,-1
    yield 'tags',bytes.fromhex('8000000000000001'),0,8,128
    # Unsupported width takes priority even for an invalid offset. Narrowing
    # the offset or width to its low 32 bits would accept a different field.
    for width in (16,1-(1<<32),minimum+8,0,3,(1<<32)+1,(1<<62)+4):
        yield 'width',b'',0,width,minimum
        for offset in (-1,0,maximum):
            yield 'width',bytes(range(16)),offset,width,maximum
    for width in formats:
        for offset in (minimum,-(1<<32),1<<32,(1<<32)+1,maximum-width,maximum):
            yield 'offset',bytes(range(16)),offset,width,minimum
        for length in range(width+2):
            yield 'tail',bytes(range(length)),1,width,-2
        # Move the same field through every residue modulo 8. Change all
        # adjacent bytes while leaving the selected field untouched.
        field=bytes.fromhex('80ff000a0d0181fe')[:width]
        for offset in range(8):
            for guard in (b'\x00',b'\xff'):
                yield 'neighbors',guard*offset+field+guard*3,offset,width,0x991234
        # The parent and child start at offsets 1 and 2 in their own views.
        for position in (255,256,4095,4096,65535,65536):
            offset=position-3
            yield 'large',b'\xa5'*offset+field,offset,width,-1
    for bit in range(64):
        single=(1<<bit) if bit!=63 else minimum
        for value in (single,~single):
            yield 'bits',struct.pack('>q',value),0,8,value

def owners(group,view):
    # The child ends exactly at its parent's end, including when empty.
    yield group,b'\x81\x00\xff'+view+b'\x7e'
    if group in ('tags','tail'):
        # Keep eight more bytes available in the parent. Neither these
        # bytes nor the prefix can change the value or rescue a short read.
        for guard in (b'\x00',b'\xff'):
            yield 'outer',guard*3+view+guard*9

with TemporaryDirectory(prefix='endian-views-',dir=root/'build') as folder:
    work=Path(folder)
    units=[root/'tests/endian_views.gy',root/'stdlib/endian.gy']
    exe=work/('views'+suffix)
    invoke([cc,'dev','check-many',*units,'--json'],work)
    invoke([cc,'dev','build-many','-o',exe,*units],work)
    counts={}
    for group,view,offset,width,value in cases():
        args=list(map(str,(len(view),offset,width,value)))
        want=expected(view,offset,width,value)
        for label,owner in owners(group,view):
            out=invoke([exe,*args],work,raw=owner,timeout=10).stdout
            *rows,echo=out.split(b'\n',5)
            assert len(rows)==5 and echo==owner,(label,args,'unexpected owner or output')
            actual=[row.removesuffix(b'\r').decode('ascii') for row in rows]
            assert actual==want,(label,args,view[-12:].hex(),actual,want)
            counts[label]=counts.get(label,0)+1
    # Reject implicit integer/boolean conversions. Place the invalid call in
    # a second file after a multibyte comment to check file-local UTF-8 spans.
    bad=work/'invalid.gy'
    dest=work/('invalid'+suffix)
    errors=0
    for name,params,arg in [('valid_width','true',1),
                            ('byteswap','true,2',1),('byteswap','123,false',2),
                            ('read_unaligned','view,true,1,false',2),
                            ('read_unaligned','view,0,false,true',3),
                            ('read_unaligned','view,0,2,1',4)]:
        prefix=('// 바이트 검사\nimport endian;\nfn main()->unit {let view=bytes(8); '
                'let r=endian.'+name+'(')
        raw=(prefix+params+');}\n').encode()
        bad.write_bytes(raw)
        parts=params.split(',')
        start=len(prefix.encode())+sum(len(s)+1 for s in parts[:arg-1])
        span=dict(start=start,end=start+len(parts[arg-1]))
        types=('bool','i64') if arg==4 else ('i64','bool')
        for command in (['check-many',units[1],bad,'--json'],
                        ['build-many','--jobs','2','-o',dest,units[1],bad]):
            error=json.loads(invoke([cc,'dev',*command],work,1).stdout)
            assert error['code']=='S305' and not dest.exists(),error
            assert error['fileIndex']==2 and error['span']==span,error
            assert error['symbol']==name and error['argIndex']==arg,error
            assert (error['expected'],error['actual'])==types,error
            errors+=1
    print(json.dumps(dict(host=host,passed=sum(counts.values())+errors,cases=counts,
                          rejectedCalls=errors)))
