"""Constants and deterministic reader for the native x64 program templates.
The .gyt source contains shape records and shared ranges of runtime bytes.
A shape defines entry ABI, constant sections, trap positions and jump targets.
"""
from x64 import *
from arena import layout,EXTRA_FIRST,EXTRA_WORDS,BASE_END
from hashlib import sha256
from re import fullmatch
from pathlib import Path
from struct import pack,unpack_from
ROOT=Path(__file__).resolve().parents[1]
PLATFORM=ROOT/'platform'
SOURCE_MAX=1048576  # runtime text, separate from compiler input
SOURCE_CAP=4194304
# Each image shape has two rows, normal and timed. The immutable shared
# range for pre-packed images immediately follows the entire directory.
LEGACY_ROWS=298
LAYOUT_ROWS=LEGACY_ROWS+2*2
ROW_BYTES=44*4
KEYWORDS=144
MEM,_=layout((ROOT/'src/arena.gy').read_text('ascii'))
EXTRA_CELLS=EXTRA_WORDS
PAGE_SHIFT=15
PAGE_WORDS=1<<PAGE_SHIFT
PAGE_COUNT=EXTRA_CELLS//PAGE_WORDS
MAX_IMAGE=4259840
INPUT=MAX_IMAGE+64
ARENA=INPUT+MAX_IMAGE
PAGE_TABLE=ARENA+BASE_END*8+32768
RAW_END=4195328
# Aligned prologue + epilogue cannot occupy less than 64 bytes. Reserve
# scratch per possible range, never a fixed .pdata table in every image.
PACKED_RANGES=(RAW_END-1024)//64
UNWIND_BUFFER=PAGE_TABLE+PAGE_COUNT*8
CONTEXT_BYTES=UNWIND_BUFFER+PACKED_RANGES*8
assert SOURCE_CAP+1<=MAX_IMAGE
assert PAGE_TABLE<=ARENA+EXTRA_FIRST*8 and CONTEXT_BYTES<26*1024*1024
assert PAGE_COUNT*PAGE_WORDS==EXTRA_CELLS
POOL=16384
ARRAY=8192
FRAME_WORDS=4480
MAX_BODY=65536
CORE_RVA=8388608
HEADER_END=1024
UNITS=(PLATFORM/'sources.txt').read_text('ascii').splitlines()
INPUTS=(PLATFORM/'inputs.txt').read_text('ascii').splitlines()
assert 1<=len(UNITS)<=MEM.N_UNITS and len(UNITS)==len(set(UNITS)) and len(INPUTS)==MEM.N_HOST_UNITS and all('/' in p and '..' not in p for p in INPUTS)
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
EXPORTS={0:'parse_program',18:'source_index',19:'local_offset',20:'diagnostic_location',21:'link_self',28:'describe'}
assert UNITS[0]=='platform/abi.gy' and len(UNITS)>=2
assert all(fullmatch(r'src/[A-Za-z0-9_-]+\.gy',n) and len(n)<=4095 for n in UNITS[1:])
def read_tables():
    header=[]
    blocks={}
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
        else: raise ValueError('unknown directive '+kind)
    assert len(header)==LEGACY_ROWS and len(blocks)==LEGACY_ROWS+1
    layout=bytearray(b''.join(pack('<44I',*row) for row in header))
    layout.extend(blocks[-1])
    for i,row in enumerate(header):
        assert row[0]==len(layout) and blocks[i].startswith(b'MZ')
        assert row[1]<=MAX_IMAGE and row[2]<=len(blocks[i])
        assert row[41]==(RAW_END if i>=240 else 0)
        layout.extend(blocks[i])
    assert sha256(layout).hexdigest()==expected
    assert [header[250][n] for n in (2,26,29,42)]==[3552,2117,2389,10]
    return layout

def embed(a):
    words=(PLATFORM/'words.txt').read_text('ascii').split()
    assert len(words)==KEYWORDS and all(0<len(w)<32 for w in words)
    layout=read_tables()
    from extended import extend_layout
    a.blob('layout',extend_layout(layout))
    a.blob('grammar',b''.join(w.encode().ljust(32,b'\0') for w in words))
    a.blob('packed-prologue',PROLOGUE)
    a.blob('packed-epilogue',EPILOGUE)
    a.blob('abi-source',ABI)
