"""Inspect the actual import directories of every standalone executable family."""
from pathlib import Path
from tempfile import TemporaryDirectory
from struct import unpack_from,pack_into
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import cc,root,invoke
sys.path.insert(0,str(root/'bootstrap'))
from portable import pair

def imports(raw):
    def read(fmt,pos):
        return unpack_from('<'+fmt,raw,pos)
    if raw[:4]==b'\x7fELF':
        assert raw[4:7]==b'\x02\x01\x01'
        start,=read('Q',32)
        width,count=read('HH',54)
        assert width==56 and count>0
        kinds=[read('I',start+width*i)[0] for i in range(count)]
        assert 1 in kinds and not {2,3}.intersection(kinds),'dynamic section or interpreter'
        return {}
    head,=read('I',60)
    assert raw[:2]==b'MZ' and raw[head:head+6]==b'PE\0\0d\x86'
    n,=read('H',head+6)
    size,=read('H',head+20)
    opt=head+24
    assert read('H',opt)==(523,) and size>=240 and read('I',opt+108)==(16,)
    sections=[read('III',opt+size+40*i+12) for i in range(n)]
    def offset(rva):
        matches=[at+rva-base for base,width,at in sections if base<=rva<base+width]
        assert len(matches)==1 and matches[0]<len(raw),rva
        return matches[0]
    def string(rva):
        begin=offset(rva)
        return raw[begin:raw.index(b'\0',begin)].decode('ascii')
    def directory(i):
        return read('II',opt+112+i*8)
    assert all(directory(i)==(0,0) for i in (11,13,14)),'bound, delay or managed imports'
    start,width=directory(1)
    assert width>=40 and width%20==0
    libraries={}
    for i in range(width//20):
        row=read('5I',offset(start+20*i))
        if i==width//20-1:
            assert not any(row)
            break
        names,_,_,name,iat=row
        dll=string(name).lower()
        assert dll not in libraries
        symbols=[]
        for j in range(len(raw)//8):
            entry,=read('Q',offset((names or iat)+8*j))
            if not entry: break
            assert entry<2**32,'ordinal import'
            symbol=string(entry+2)
            assert not symbol.startswith(('LoadLibrary','GetProcAddress','LdrLoadDll'))
            symbols.append(symbol)
        assert symbols
        libraries[dll]=symbols
    return libraries

def verify(raw,expected):
    found=imports(raw)
    assert set(found)==expected,(found.keys(),expected)
    return sorted(found)

def rejected(raw,expected):
    try: verify(raw,expected)
    except AssertionError: return
    raise AssertionError('accepted injected dependency')

images=pair()
with TemporaryDirectory(prefix='deps-',dir=root/'build') as folder:
    work=Path(folder)
    for name,path in [('program','examples/bmp.gy'),('gir','examples/ir-sum.gir')]:
        for target,ext in [('windows-x64','.exe'),('linux-x64','-linux-x64')]:
            out=work/(name+ext)
            invoke([cc,'build',root/path,'-o',out,'--target',target],work)
            images[out.name]=out.read_bytes()
deps={}
base={'kernel32.dll','shell32.dll'}
for name,raw in images.items():
    expected=set()
    if name.endswith('.exe'):
        expected=base.copy()
        if name=='gyeol-history.exe': expected.add('bcrypt.dll')
        if name=='program.exe': expected.add('ntdll.dll')
    deps[name]=verify(raw,expected)
pe=images['gyeol.exe']
assert b'KERNEL32.dll\0' in pe
rejected(pe.replace(b'KERNEL32.dll\0',b'msvcrt.dll\0\0\0'),base)
for kind in (2,3):
    elf=bytearray(images['gyeol-linux-x64'])
    pack_into('<I',elf,unpack_from('<Q',elf,32)[0],kind)
    rejected(elf,set())
print(json.dumps(dict(passed=len(images)+3,images=deps)))
