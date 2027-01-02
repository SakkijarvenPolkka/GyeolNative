"""Pass the BMP ZIP as the only argument. Requires Python 3.10+ on x86-64."""
from pathlib import Path
from hashlib import sha256
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from struct import pack
import json, subprocess, sys
assert __debug__
source=Path(sys.argv[1]).resolve()
def sha(data):return sha256(data).hexdigest()
def bmp(w,h,bits):
    step=bits//8
    row=step*w
    stride=(row+3)//4*4
    length=stride*abs(h)
    offset=67
    tail=b'\x00\xffEXTRA\x00'
    size=offset+length+len(tail)
    header=pack('<2sIHHI',b'BM',size,0,0,offset)+pack('<IiiHHIIiiII',40,w,h,1,bits,0,length,2835,2835,0,0)
    header+=bytes(range(offset-len(header)))
    rows=[];refs=[]
    for y in range(17):
        colors=bytearray()
        gray=bytearray()
        for x in range(w):
            b,g,r=[(x*m+y*(m+1)+y*x+11)%256 for m in (37,57,109)]
            extra=bytes([(x^y)&255]) if step==4 else b''
            colors.extend(bytes([b,g,r])+extra)
            v=(b*29+g*150+r*77+128)//256
            gray.extend(bytes([v,v,v])+extra)
        pad=bytes(range(240,240+stride-row))
        rows.append(bytes(colors)+pad)
        refs.append(bytes(gray)+pad)
    for table in (rows,refs):
        yield header+b''.join(table[j%len(table)] for j in range(abs(h)))+tail
def run(one,two,error=None):
    p=subprocess.run([exe,one,two],cwd=d,input=b'',capture_output=True,timeout=45)
    if error:
        assert p.returncode==2 and p.stderr.splitlines()==[error] and not p.stdout,(p.returncode,p.stderr,p.stdout)
        return True
    assert p.returncode==0 and not p.stderr,(p.returncode,p.stderr,p.stdout)
    return p.stdout.strip()
result={'archive':sha(source.read_bytes()),'images':[]}
with TemporaryDirectory() as folder:
    d=Path(folder)
    with ZipFile(source) as z:
        assert not z.testzip()
        files={Path(n).name:z.read(n) for n in z.namelist()}
        assert len(files)==len(z.namelist())
        assert {line.split('  ',1)[1]:line.split('  ',1)[0] for line in files['SHA256SUMS'].decode().splitlines()}=={n:sha(b) for n,b in files.items() if n!='SHA256SUMS'}
        name='bmp.exe' if sys.platform=='win32' else 'bmp-linux-x64'
        exe=d/name
        exe.write_bytes(files[name])
        exe.chmod(0o755)
        result['executable']=sha(files[name])
    src=d/'in.bmp'
    dest=d/'out.bmp'
    for w,h,b in [(3840,2160,32),(3839,-2160,24),(1,1,24),(7,-3,32)]:
        raw,ref=bmp(w,h,b)
        src.write_bytes(raw)
        assert run(src.name,dest.name)==str(len(raw)).encode()
        assert sha(src.read_bytes())==sha(raw) and dest.read_bytes()==ref
        assert run(src.name,dest.name,b'destination exists') and dest.read_bytes()==ref
        assert run(src.name,src.name,b'destination exists') and src.read_bytes()==raw
        dest.unlink()
        result['images'].append(dict(width=w,height=h,bits=b,pixels=w*abs(h),size=len(raw),input=sha(raw),output=sha(ref)))
        del raw,ref
    for bad in (b'',b'BM',b'BM'+bytes(100),b'\xff\0BM'):
        src.write_bytes(bad)
        assert run(src.name,dest.name,b'invalid or unsupported BMP')
        assert not dest.exists()
result['invalid']=4
print(json.dumps(result))
