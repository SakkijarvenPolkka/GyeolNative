"""Independent test oracle. Standard library only. No Git import or Node launched."""
from pathlib import Path
from hashlib import sha256
from io import BytesIO
from tempfile import TemporaryDirectory
from subprocess import run,PIPE
from concurrent.futures import ThreadPoolExecutor
import os,struct,json,sys
ROOT=Path(__file__).resolve().parents[1]
BUILD=ROOT/'build'
EXE=(BUILD/(sys.argv[1] if len(sys.argv)>1 else 'gyeol-history.exe')).resolve()
assert EXE.parent==BUILD and EXE.name.startswith('gyeol-history')
sysroot=os.environ['SystemRoot']
ENV={'SystemRoot':sysroot,'windir':sysroot,'PATH':str(Path(sysroot)/'System32')}
count=0
def call(*args,code=0,cwd=None):
    global count
    result=run([EXE,*args],cwd=cwd or base,env=ENV,stdout=PIPE,stderr=PIPE,timeout=30)
    want=2 if isinstance(code,str) else code
    assert result.returncode==want,(args,hex(result.returncode),result.stdout[:300],result.stderr[:300])
    if isinstance(code,str): assert result.stderr.startswith(code.encode()),(code,args,result.stderr[:100])
    else: assert not result.stderr,(args,result.stderr[:100])
    count+=1
    return result.stdout
def check_stream(src,rows):
    def line(): return src.readline().decode('utf8').removesuffix('\n')
    def block():
        h=line()
        assert h.startswith('data ')
        size=int(h[5:]); block=src.read(size)
        assert len(block)==size and src.read(1)==b'\n'
        return block
    for n,(msg,files) in enumerate(rows,1):
        assert line()=='commit refs/heads/gyeol-history'
        assert line()=='mark :'+str(n)
        person=line()
        assert person.startswith('committer Gyeol Local <gyeol@localhost.invalid> ') and person.endswith(' +0000')
        assert int(person.split()[-2])>0
        assert block().decode('utf8')==msg
        if n>1: assert line()=='from :'+str(n-1)
        assert line()=='deleteall'
        for name,raw in files.items():
            assert line()=='M 100644 inline '+name
            assert block()==raw
        assert line()==''
    assert line()=='done' and src.read()==b''
def validate_records(root,rows):
    last=bytes(32)
    for n,(msg,files) in enumerate(rows,1):
        record=(root/'.gyeol-history'/('%08d.gyr'%n)).read_bytes()
        magic,num,count,payload,stamp,parent,size=struct.unpack_from('<8sQQQQ32sQ',record)
        assert magic==b'GYREV013' and num==n and count==len(files)
        assert parent==last and payload==len(record)-32 and stamp>0
        assert record[80:80+size]==msg.encode()
        last=sha256(record[:-32]).digest()
        assert last==record[-32:]
        for i,(name,raw) in enumerate(files.items()):
            length,off,slot=struct.unpack_from('<QQ512s',record,1152+i*528)
            assert slot.split(b'\0')[0].decode()==name and record[off:off+length]==raw
def commit(msg,files,reuse=False):
    args=[] if reuse else list(files)
    out=call('commit',msg,*args)
    rows.append((msg,dict(files)))
    assert ('committed r%d files=%d'%(len(rows),len(files))).encode() in out
with TemporaryDirectory(dir=BUILD,prefix='history-qa-') as tmp:
    base=Path(tmp)
    assert call('--version').strip()==b'0.2.0-preview.13'
    assert b'fast-import' in call('--help')
    call('status',code='H013'); call('init'); call('init',code='H004')
    call('commit','untracked',code='H008'); call('status',code='H008')
    call('verify'); call('restore','1','x','y',code='H009')
    assert call('export')==b'done\n'
    (base/'src').mkdir(); (base/'자료').mkdir()
    rows=[]
    files={'src/one.gy':b'1\n2\n3\n','자료/결.gy':'결🌱\r\n'.encode(),'data.bin':bytes(range(256))*37,'empty':b''}
    for name,data in files.items(): (base/name).write_bytes(data)
    for name in ['','..','../x','C:/x','win.ini:stream','.git/config','.gyeol-history/format','a//x','/x',
                 'AUX','prn','con','COM1.txt','lPt9','nul.txt','com²','x.','x./y','a b','a|b','a*','a\\..\\b']:
        call('commit','bad',name,code='H002')
    call('commit','duplicate','src/one.gy','SRC\\One.gy',code='H007')
    call('commit','bad\nmsg','empty',code='H005')
    call('commit','A'*1024,'empty',code='H006')
    call('commit','large','x'*512,code='H006')
    call('commit','missing','missing.gy',code='H003')
    call('commit','too many',*(['empty']*257),code='H006')
    commit('초기 버전 %s',files)
    assert call('status').strip()==b'clean'
    assert call('diff').strip()==b'clean'
    for n,raw in files.items(): assert call('show','1',n)==raw
    for num in ['-1','0','2','999999999999','x','1a','']: call('show',num,'empty',code='H009')
    call('show','1','absent',code='H009')
    call('commit','same',code='H014')
    files['src/one.gy']=b'1\n2\nXYZ\n'
    (base/'src/one.gy').write_bytes(files['src/one.gy'])
    assert b'byte=4 old=6 new=8' in call('diff')
    commit('changed',files,True)
    (base/'empty').unlink()
    assert b'! empty' in call('status')
    call('commit','missing',code='H003')
    del files['empty']; files['new.txt']=b'new'
    (base/'new.txt').write_bytes(b'new')
    diff=call('diff',*files)
    assert b'D empty' in diff and b'A new.txt' in diff
    commit('remove and add',files)
    assert b'r3 files=4 remove and add' in call('log')
    assert b'verified 3' in call('verify')
    call('restore','1','data.bin','restored.bin')
    assert (base/'restored.bin').read_bytes()==files['data.bin']
    call('restore','1','src/one.gy','src/one.gy',code='H004')
    assert (base/'src/one.gy').read_bytes()==files['src/one.gy']
    call('restore','1','empty','../outside',code='H002')
    call('restore','1','empty','복원.gy')
    assert (base/'복원.gy').read_bytes()==b''
    validate_records(base,rows)
    check_stream(BytesIO(call('export')),rows)
    path=base/'.gyeol-history'/'00000002.gyr'
    raw=path.read_bytes()
    for bad in [raw[:33],raw[:-1],raw[:-1]+bytes([raw[-1]^255])]:
        path.write_bytes(bad); call('verify',code='H005')
    # Structural errors must still be caught when input carries a valid checksum.
    for offset,patch in [(8,bytes(8)),(16,struct.pack('<Q',257)),(40,b'0'*32),(72,bytes([255])*8),
                         (1152+8,bytes(8)),(1152+16,b'../x\0'),(1152+16,b'A'*512),(1152+16,b'foo\\bar\0')]:
        changed=bytearray(raw[:-32]); changed[offset:offset+len(patch)]=patch
        path.write_bytes(changed+sha256(changed).digest())
        call('verify',code='H002' if offset==1152+16 else 'H005')
    path.unlink(); call('verify',code='H016'); path.write_bytes(raw)
    call('verify')
    # A valid large payload retains its last byte and a single extra byte fails.
    size=16*1024*1024
    (base/'big').write_bytes(b'A'*(size-1)+b'B')
    call('commit','max','big'); assert call('show','4','big')==b'A'*(size-1)+b'B'
    with (base/'big').open('ab') as f: f.write(b'X')
    call('commit','over',code='H006'); call('verify')
    fresh=base/'concurrent'; fresh.mkdir(); call('init',cwd=fresh)
    (fresh/'source.gy').write_bytes(b'test')
    with ThreadPoolExecutor(2) as pool:
        def race(i):
            return run([EXE,'commit',str(i),'source.gy'],cwd=fresh,env=ENV,stdout=PIPE,stderr=PIPE,timeout=15)
        tries=list(pool.map(race,[1,2]))
    assert sorted(p.returncode for p in tries)==[0,2]
    assert b'verified 1' in call('verify',cwd=fresh)
print(json.dumps({'historyChecks':count+2,'chain':3,'concurrentWriters':2,'maxBytes':size,'fastImportRoundTrip':True}))
