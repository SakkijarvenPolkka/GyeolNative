"""Cross-host and native x64 smoke suite. No downloads or test framework."""
from hashlib import sha256
import json,platform,subprocess,sys,struct,re
from pathlib import Path
from tempfile import TemporaryDirectory
root=Path(__file__).resolve().parents[1]
build=root/'build'
win=sys.platform=='win32'
compiler=build/('gyeol.exe' if win else 'gyeol-linux-x64')
previous=len(sys.argv)==3 and sys.argv[1]=='--previous'
stable=len(sys.argv)==3 and sys.argv[1]=='--stable'
if previous or stable: compiler=Path(sys.argv[2]).resolve()
else: assert len(sys.argv)==1
assert platform.machine().lower() in ('amd64','x86_64')
assert win or sys.platform=='linux'
TARGET='windows-x64' if win else 'linux-x64'
def digest(path): return sha256(path.read_bytes()).hexdigest()
def check_elf(path,program=True):
    b=path.read_bytes()
    assert b[:7]==b'\x7fELF\x02\x01\x01'
    u=lambda at:struct.unpack_from('<H',b,at)[0]
    assert u(16)==3 and u(18)==62 and u(54)==56 and u(56)==(5 if program else 6)
    ph=[struct.unpack_from('<IIQQQQQQ',b,64+i*56) for i in range(u(56))]
    flags=([4,5,4,6] if previous or stable else [4,5,6,4]) if program else [4,5,4,5,6]
    assert [r[:2] for r in ph]==[(1,x) for x in flags]+[(0x6474e551,6)]
    end=0
    for _,flags,off,rva,_,filesz,memsz,align in ph[:-1]:
        assert rva>=end and rva%align==off%align and off+filesz<=len(b)
        assert filesz<=memsz and flags&3!=3
        end=rva+memsz
    assert struct.unpack_from('<Q',b,24)[0]==4096
    if program:
        first,argc,text,unit,timed=struct.unpack_from('<5I',b,512)
        assert first%32==0 and argc<=4 and max(text,unit,timed)<=1
        assert b[32768+first:32768+first+9]==bytes.fromhex('535657415441554156')
        if previous or stable:
            assert ph[2][5]==24576 and ph[3][5]==0
        else:
            # Zero-fill workspace precedes the read-only literal suffix.
            work,literals=ph[2:4]
            assert work[5]==0 and work[6]>0 and work[2]==literals[2]
            assert literals[5]==literals[6]>=4096 and literals[5]%4096==0
            assert literals[2]+literals[5]==len(b)
def check_pe(path):
    b=path.read_bytes()
    assert b[:2]==b'MZ' and b[128:134]==b'PE\0\0d\x86' and b[152:154]==b'\x0b\x02'
    for i in range(struct.unpack_from('<H',b,134)[0]):
        flags=struct.unpack_from('<I',b,392+40*i+36)[0]
        assert flags&0xa0000000!=0xa0000000
tests=0
def run(path,*args,raw=b'',code=0):
    global tests
    p=subprocess.run([path,*map(str,args)],cwd=work,input=raw,capture_output=True,timeout=30)
    assert p.returncode==code,(Path(path).name,args,p.returncode,p.stdout[:200],p.stderr[:200])
    tests+=1
    return p
def cc(*args,code=0):
    p=run(compiler,*args,code=code)
    assert not p.stderr,p.stderr[:200]
    item=json.loads(p.stdout)
    assert item['ok']==(code==0),item
    return item
cases={
  "ledger": [
    [
      "text",
      "decimal",
      "lines",
      "ledger"
    ],
    [],
    "10\n-3\r\n\n+5\n",
    "records=3\r\nsum=12\r\n"
  ],
  "total": [
    [
      "text",
      "decimal",
      "lines",
      "ledger"
    ],
    [],
    "10\n-3\r\n\n+5\n",
    "12\r\n"
  ],
  "jsoninfo": [
    [
      "text",
      "decimal",
      "json"
    ],
    [],
    "{\"결\":[true,3.14],\"test\":null}",
    "{\"ok\":true,\"kind\":\"object\",\"size\":2}\r\n"
  ],
  "select": [
    [
      "text",
      "lines"
    ],
    [
      "결"
    ],
    "결 ABC\nnone\n🌱결\n",
    "결 ABC\r\n🌱결\r\n"
  ],
  "expressions": [
    [
      "text",
      "decimal",
      "expression",
      "lines"
    ],
    [],
    "2+3*(9-4)\n7/0\r\n\n-8/3",
    "17\r\n2:2 zero divisor\r\n-2\r\n"
  ],
  "words": [
    [],
    [],
    "A  B\t결🌱\r\nD",
    "4\r\n"
  ],
  "linebytes": [
    [
      "lines"
    ],
    [],
    "A\nB\r\n결🌱\n",
    "9\r\n"
  ],
  "format": [
    [],
    [
      17
    ],
    "",
    "🌱 +17\r\n"
  ],
  "digitcount": [
    [],
    [
      1234567
    ],
    "",
    "7\r\n"
  ]
}
cases['sum']=[[],['100'],'','5050\r\n']
with TemporaryDirectory(dir=build,prefix='targets-') as folder:
    work=Path(folder)
    check_elf(build/'gyeol-linux-x64',False)
    print('Host',TARGET,'compiler',digest(compiler),flush=True)
    assert run(compiler,'--version').stdout.strip()==(b'0.2.0-preview.14' if previous else b'0.2.0-preview.15' if stable else b'0.2.0-preview.28-dev')
    assert cc('explain','S305')['code']=='S305'
    assert cc('unknown',code=1)['code']=='S500'
    hashes={}
    for name,(libs,args,source,want) in cases.items():
        print('Example',name,flush=True)
        units=[root/'examples'/(name+'.gy')]+[root/'stdlib'/(n+'.gy') for n in libs]
        if previous or stable:
            units=[root/'tests'/'preview15-json.gy' if u.name=='json.gy' else u for u in units]
        cc('check-many' if libs else 'check',*units)
        for timed in (False,True):
            for system in ['linux-x64','windows-x64']:
                extra=['--timed'] if timed else []
                dest=work/(name+('-time' if timed else '')+('.elf' if system=='linux-x64' else '.exe'))
                cmd=['build-many',*extra,'-o',dest,*units] if libs else ['build',units[0],'-o',dest,*extra]
                cc(*cmd,'--target',system)
                (check_elf if system=='linux-x64' else check_pe)(dest)
                hashes[dest.name]=digest(dest)
                if TARGET==system:
                    p=run(dest,*args,raw=source.encode())
                    assert not p.stderr,p.stderr[:150]
                    data=p.stdout.replace(b'\r\n',b'\n')
                    lines=want.replace('\r\n','\n').encode()
                    if timed:
                        assert data.startswith(lines) and re.fullmatch(rb'\d+ [1-9]\d*\n',data[len(lines):]),(name,data)
                    else: assert data==lines,(name,data,lines)
                    if name=='expressions' and not (timed or previous or stable):
                        # Coalescing a compound assignment must keep the rhs array
                        # read and signed division semantics on both host ABIs.
                        rows=[(i,i%31-17,1+i%33) for i in range(10000)]
                        inputs=''.join(f'{v}*({k})-(-8/{d})\n' for v,k,d in rows)
                        expected=[str(v*k+8//d).encode() for v,k,d in rows]
                        results=run(dest,raw=inputs.encode())
                        assert not results.stderr and results.stdout.splitlines()==expected
    def source(name,body):
        p=work/(name+'.gy'); p.write_bytes(body.encode() if isinstance(body,str) else body); return p
    def local(name,body):
        src=source(name,body)
        out=work/(name+'.exe'); cc('build',src,'-o',out)
        assert cc('build',src,'-o',out,code=1)['code']=='S503'
        return out
    legacy=json.loads((root/'tests'/'preview14-hashes.json').read_bytes())
    reference=json.loads((root/'tests'/'target-hashes.json').read_bytes())
    prior=json.loads((root/'tests'/'preview15-hashes.json').read_bytes())
    assert legacy.keys()==prior.keys()==reference.keys() and len(legacy)==40
    assert {n for n in prior if legacy[n]!=prior[n]}=={
        stem+flag+ext for stem in ('ledger','total','select','expressions','linebytes')
        for flag in ('','-time') for ext in ('.elf','.exe')}
    if stable: reference=prior
    if previous: reference=legacy
    assert hashes==reference,[(k,v,reference.get(k)) for k,v in hashes.items() if reference.get(k)!=v]
    print('Cross-host parity: all',len(hashes),'images match the reference bytes',flush=True)
    if stable:
        print(json.dumps(dict(previous='f420e85',host=TARGET,passed=tests,programs=len(hashes))))
        sys.exit(0)
    if previous:
        # Older lookup preferred whichever equally close declaration was last.
        choices=[]
        for first,second in [('red','ref'),('ref','red')]:
            code='fn main()->i64{let %s:i64=42;let %s:i64=7;return ree;}'%(first,second)
            error=cc('check',source('ambiguous',code),'--json',code=1)
            assert error['code']=='S303' and error['suggestions']==[second],error
            choices.append(error['suggestions'])
        print(json.dumps(dict(previous='24849fc',host=TARGET,passed=tests,programs=len(hashes),choices=choices)))
        sys.exit(0)
    print('Contract tests',flush=True)
    wrong=source('wrong','fn main()->i64 {\n    return "str";\n}')
    wrong1=cc('check',wrong,code=1)
    assert dict(ok=False,code='S305',offset=28,line=2,column=12,expected='i64',actual='str').items()<=wrong1.items()
    before=source('a','fn h()->i64{return 1;}')
    after=source('b',b'\xef\xbb\xbf'+wrong.read_bytes())
    wrong2=cc('check-many',before,after,code=1)
    assert dict(ok=False,code='S305',fileIndex=2,offset=31,line=2,column=12,expected='i64',actual='str').items()<=wrong2.items()
    broken=source('bad',b'\xa0')
    assert cc('check',broken,code=1)['code']=='S105'
    bounds=local('bounds','fn main(i:i64)->i64 {let xs:[i64;2]=[3,5]; return xs[i];}')
    for i,want in [(0,3),(1,5)]:
        assert int(run(bounds,i).stdout)==want
    for i in (-1,2,2**63-1,-2**63): assert run(bounds,i,code=2).stderr.startswith(b'R007 ')
    for arg in ('+',str(2**63),str(-2**63-1),'foo','--1'):
        assert run(bounds,arg,code=2).stderr.startswith(b'R003')
    assert run(bounds,code=2).stderr.startswith(b'R002')
    rec=local('recursive','fn f(n:i64)->i64{if n==0{return 1;} return n*f(n-1);} fn main(n:i64)->i64{return f(n);}')
    assert int(run(rec,10).stdout)==3628800
    assert run(rec,1000000,code=2).stderr.startswith(b'R004')
    text=local('unicode',r'fn main()->unit{let s:str=stdin_text(); print(byte_len(s));print(codepoint_count(s));print(s==stdin_text());}')
    for raw,want in [(b'',[0,0]),('결'.encode(),[3,1]),('결'.encode(),[9,3]),(b'Q\0Z',[3,3]),(b'a'*1048576,[1048576]*2)]:
        assert run(text,raw=raw).stdout.splitlines()==[str(v).encode() for v in want]+[b'true']
    for raw in [b'\xc0\x80',b'\xed\xa0\x80',b'\xf4\x90\x80\x80',b'\x80',b'\xe1\x80']:
        assert run(text,raw=raw,code=2).stderr.startswith(b'R013')
    assert run(text,raw=b'a'*1048577).stdout.splitlines()==[b'1048577',b'1048577',b'true']
    print(json.dumps(dict(host=TARGET,passed=tests,programs=len(hashes),hashes=hashes),sort_keys=True))
