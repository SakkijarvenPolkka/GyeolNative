"""Constants and deterministic reader for the native x64 program templates.
The .gyt source contains shape records, shared byte ranges and individual opcodes.
A shape defines entry ABI, constant sections, trap positions and jump targets.
"""
from x64 import *
from hashlib import sha256
from pathlib import Path
from struct import pack,unpack_from
ROOT=Path(__file__).resolve().parents[1]
PLATFORM=ROOT/'platform'
SOURCE_MAX=1048576
MAX_IMAGE=4259840
INPUT=MAX_IMAGE+64
ARENA=INPUT+MAX_IMAGE
POOL=16384
ARRAY=8192
FRAME_WORDS=4480
RAW_END=4195328
MAX_BODY=65536
CORE_RVA=8388608
HEADER_END=1024
UNITS=(PLATFORM/'sources.txt').read_text('ascii').splitlines()
ABI=(PLATFORM/'abi.gy').read_bytes()
PROLOGUE=bytes.fromhex('535657415441554156554881ec200400004889cb4889d64c89c74d89cc')
EPILOGUE=bytes.fromhex('4881c4200400005d415e415d415c5f5e5bc3')
assert len(PROLOGUE)==29 and len(EPILOGUE)==18
HOST={1:'peek',
      2:'pattern',
      3:'get',
      4:'put',
      5:'pool_at',
      6:'pool_put',
      7:'open_image',
      8:'seal_arrays',
      9:'address',
      10:'packed_first',
      11:'packed_begin',
      12:'packed_end',
      13:'packed_seal',
      14:'select_fn',
      15:'pc',
      16:'emit',
      17:'fix',
      22:'object_at',
      23:'output_at',
      24:'write_word',
      25:'move_code'}
EXPORTS={0:'parse_program',18:'source_index',19:'local_offset',20:'diagnostic_location',21:'link_self'}
assert UNITS[0]=='platform/abi.gy' and len(UNITS)<=64
assert all(Path(n).suffix=='.gy' and '\\' not in n and ':' not in n and '..' not in n
           and not n.startswith('/') for n in UNITS)
def read_tables():
    header=[]
    blocks={}
    names=set()
    ops=bytearray(1122*32)
    expected=None
    for line in (PLATFORM/'targets.gyt').read_text('ascii').splitlines():
        if line.startswith('#') or not line: continue
        kind,*p=line.split()
        if kind=='sha256': expected,=p
        elif kind=='shape':
            n,*row=map(int,p)
            assert n==len(header) and len(row)==44
            header.append(row)
        elif kind=='block':
            i,size,base=map(int,p)
            assert i==len(blocks)-1 and 0<=size<=MAX_IMAGE and (base==-1 or 0<=base<i)
            block=bytearray(size) if base==-1 else blocks[base][:size].ljust(size,b'\0')
            blocks[i]=block
        elif kind in ('at','fill'):
            off=int(p[0])
            if kind=='fill':
                assert 0<int(p[1])<=len(block)
                raw=bytes([int(p[2],16)])*int(p[1])
            else: raw=bytes.fromhex(p[1])
            assert 0<=off<=len(block)-len(raw)
            block[off:off+len(raw)]=raw
        elif kind=='op':
            n=int(p[0]); op=bytes.fromhex(p[1])
            assert 0<=n<1122 and n not in names and 0<len(op)<=31
            names.add(n)
            ops[32*n]=len(op); ops[32*n+1:32*n+1+len(op)]=op
        else: raise ValueError('unknown directive '+kind)
    assert len(header)==298 and len(blocks)==299
    layout=bytearray(b''.join(pack('<44I',*row) for row in header))
    layout.extend(blocks[-1])
    for i,row in enumerate(header):
        assert row[0]==len(layout) and blocks[i].startswith(b'MZ')
        assert row[1]<=MAX_IMAGE and row[2]<=len(blocks[i])
        assert row[41]==(RAW_END if i>=240 else 0)
        layout.extend(blocks[i])
    assert sha256(layout+ops).hexdigest()==expected
    assert [header[250][n] for n in (2,26,29,42)]==[3552,2117,2389,10]
    return layout,ops

def embed(a):
    words=(PLATFORM/'words.txt').read_text('ascii').split()
    assert len(words)==35 and all(0<len(w)<16 for w in words)
    layout,ops=read_tables()
    a.blob('layout',layout)
    a.blob('grammar',b''.join(w.encode().ljust(16,b'\0') for w in words))
    a.blob('opcodes',ops)
    a.blob('packed-prologue',PROLOGUE)
    a.blob('packed-epilogue',EPILOGUE)
    a.blob('abi-source',ABI)
