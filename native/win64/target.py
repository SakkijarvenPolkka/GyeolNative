"""Constants and deterministic reader for the native x64 program templates.
The .gyt source contains shape records, shared byte ranges and individual opcodes.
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
    assert len(header)==LEGACY_ROWS and len(blocks)==LEGACY_ROWS+1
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

def kernel_ops(ops):
    # IDs after 1121 are an extension of the immutable template table.
    # No compiler operation copies arbitrary source bytes into executable code.
    def add(raw):
        assert 1<=len(raw)<=31
        ops.extend(bytes([len(raw)])+raw+bytes(31-len(raw)))
    addresses=[b'\x41',b'\x4a',b'\x50',b'\x59']  # xmm0..3, rcx/rdx/r8/r9 + disp8
    for i,m in enumerate(addresses):
        add(b'\xf3'+(b'\x41' if i>=2 else b'')+b'\x0f\x6f'+m+b'\x08')
    for i,m in enumerate(addresses):
        for lane in range(8):
            add(b'\x66'+(b'\x41' if i>=2 else b'')+b'\x0f\xc4'+m+bytes([8+lane*8,lane]))
    for lane in range(8):
        add(bytes.fromhex('660fc5c8')+bytes([lane])+bytes.fromhex('49894b')+bytes([8+lane*8]))
    for raw in ('f3410f7f4308','c3','89df','31c0','29f7','0f43c7','89f8','89f0',
                '01f0','29f0','0fafc6','21f0','09f0','31f0'):
        add(bytes.fromhex(raw))
    # Gyeol now encodes the SIMD register pairs without 360 prebuilt rows.
    assert len(ops)==MEM.K_OP_OUT_ARG*32
    # Extra user argument words are copied to the outgoing home area,
    # then read at incoming RSP + 7 pushes + 1056 bytes + return address.
    assert len(PROLOGUE)==29 and PROLOGUE[10:17]==bytes.fromhex('4881ec20040000')
    for slot in range(4):
        add(bytes.fromhex('48894424')+bytes([slot*8]))
    for slot in range(4):
        add(bytes.fromhex('488b8424')+pack('<I',1120+slot*8))
    assert len(ops)==MEM.K_OP_FIELD*32
    # Project one word from a statically checked record. The first
    # qword is the private length and never a user-supplied offset.
    for slot in range(16):
        delta=(slot+1)*8
        add(bytes.fromhex('488b40')+bytes([delta]) if delta<128 else bytes.fromhex('488b80')+pack('<I',delta))
    # Select a safe payload or the eager fallback in R10.
    for op in (0x44,0x45):
        add(bytes.fromhex('4883780800488b4010490f')+bytes([op,0xc2]))
    assert len(ops)==MEM.K_OP_COUNT*32

def embed(a):
    words=(PLATFORM/'words.txt').read_text('ascii').split()
    assert len(words)==KEYWORDS and all(0<len(w)<32 for w in words)
    layout,ops=read_tables()
    kernel_ops(ops)
    from extended import extend_layout
    a.blob('layout',extend_layout(layout))
    a.blob('grammar',b''.join(w.encode().ljust(32,b'\0') for w in words))
    a.blob('opcodes',ops)
    a.blob('packed-prologue',PROLOGUE)
    a.blob('packed-epilogue',EPILOGUE)
    a.blob('abi-source',ABI)
