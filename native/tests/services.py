"""OS-level x64 program tests. Every file is in a throwaway directory."""
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import run
import sys,json
root=Path(__file__).resolve().parents[1]
win=sys.platform=='win32'
cc=root/'build'/('gyeol.exe' if win else 'gyeol-linux-x64')
total=0
def invoke(exe,*args,data=b'',code=0,error=None):
    global total
    p=run([exe,*args],cwd=work,input=data,capture_output=True,timeout=30)
    assert p.returncode==code,(Path(exe).name,args[:4],p.returncode,p.stdout[:180],p.stderr[:180])
    if error: assert p.stderr.startswith(error.encode()+b' '),(p.stderr,error)
    else: assert not p.stderr,p.stderr
    total+=1
    return p.stdout.replace(b'\r\n',b'\n')
def build(src,timed=False,err=None):
    if isinstance(src,str):
        text=src; src=work/'input.gy'; src.write_bytes(text.encode())
    out=work/(str(total)+'.exe')
    p=invoke(cc,'build',src,'-o',out,*(['--timed'] if timed else []),code=1 if err else 0)
    if err: assert json.loads(p)['code']==err and not out.exists(),p
    else: assert json.loads(p)['ok']
    return out
with TemporaryDirectory(prefix='services-',dir=root/'build') as tmp:
    work=Path(tmp)
    def demo(name): return root/'examples'/(name+'.gy')
    matches=build(demo('matches'))
    assert invoke(matches,'결결결','결결')==b'2\n'
    assert invoke(matches,'a🌱a🌱a','a🌱a')==b'2\n'
    assert invoke(matches,'abc','')==b'0\n'
    invoke(matches,'x',code=2,error='R002')
    invoke(matches,'x','y','z',code=2,error='R002')
    argv=build(demo('arguments'))
    args=['a b','히🌱','',r'quote"end','\\',r'c:\one two'+'\\','a']+['x']*57
    want=''.join(f'{len(s.encode())} {s}\n' for s in args).encode()
    assert invoke(argv,*args)==want
    assert invoke(argv)==b''
    invoke(argv,*args,'z',code=2,error='R002')
    if win:
        assert invoke(cc,'run-text',demo('arguments'),*args)==want
        assert invoke(cc,'run-text',demo('matches'),'결결결','결결')==b'2\n'
    else: invoke(argv,b'\x80',code=2,error='R009')
    for index in ('-1','1','9223372036854775807'):
        p=build('fn main()->unit{print(arg_text('+index+'));}')
        invoke(p,'x',code=2,error='R020')
    stream=build(demo('stream'))
    for data in [b'',b'abc',b'\n\n',b'x'*4095+'🌱'.encode()+b'\n',b'y'*1048576,b'abc\r\n'*220000]:
        assert int(invoke(stream,data=data))==len(data)
    for data,code in [(b'\x80','R013'),(b'a'*1048577,'R012')]:
        invoke(stream,data=data,code=2,error=code)
    build(demo('stream'),True,'S326')
    build(demo('files'),True,'S326')
    mix=build('fn main()->unit{print(read_line());print(stdin_text());}')
    invoke(mix,data=b'a\n',code=2,error='R021')
    mix2=build('fn main()->unit{print(stdin_text());print(read_line());}')
    invoke(mix2,data=b'a\n',code=2,error='R021')
    files=build(demo('files'))
    first='소스 🌱.txt'
    original=work/first
    second='new.txt'
    copy=work/second
    raw='가\x00A🌱\n'.encode()
    original.write_bytes(raw)
    assert int(invoke(files,first,second))==len(raw)
    assert copy.read_bytes()==original.read_bytes()==raw
    original.write_bytes(b'other')
    assert invoke(files,first,second)==b'destination exists\n'
    assert copy.read_bytes()==raw
    for name in ('','../new.txt','\\new.txt','C:new.txt','nul','NUL.txt','bad ','a/../b','a//b'):
        invoke(files,name,'out',code=2,error='R018')
    (work/'.src').mkdir()
    (work/'.src'/'.text').write_bytes(raw)
    assert int(invoke(files,'./.src/.text','.src/copy'))==len(raw)
    assert (work/'.src'/'copy').read_bytes()==raw
    invoke(files,'missing/file','out',code=2,error='R019')
    invoke(files,'missing','other',code=2,error='R019')
    original.write_bytes(b'\xff')
    invoke(files,first,'out',code=2,error='R013')
    original.write_bytes(b'x'*1048577)
    invoke(files,first,'out',code=2,error='R012')
    assert not (work/'out').exists()
    more=build('fn main(a:str,b:str,c:str,d:str)->unit{print(a);print(b);print(c);print(d);}')
    assert invoke(more,'A','','결','D')=='A\n\n결\nD\n'.encode()
    timed=build(demo('matches'),True)
    lines=invoke(timed,'xxxxx','xx').splitlines()
    assert lines[0]==b'4' and len(lines[1].split())==2 and int(lines[1].split()[1])>0
    flags=invoke(build(demo('cpu'))).splitlines()
    assert flags[0]==b'true' and len(flags)==3 and all(v in (b'true',b'false') for v in flags)
    if not win:
        visible=Path('/proc/cpuinfo').read_text().split('flags',1)[1].splitlines()[0].split()
        assert (flags[1]==b'true')==('sse4_1' in visible)
        assert (flags[2]==b'true')==('avx2' in visible)
    numeric=build('fn main(a:i64,b:i64,c:i64,d:i64)->i64{assert(has_sse2());return a+b-c+d;}')
    assert int(invoke(numeric,'-1','20','3','26'))==42
    invoke(numeric,'1','+2','3','4',code=2,error='R003')
    build('fn main(a:str,b:i64)->i64{return b;}',err='S308')
    print(json.dumps(dict(passed=total,cpu=dict(zip(['sse2','sse41','avx2'],[s==b'true' for s in flags])),
             variableArgs=64,streamBytes=1100000)))
