"""OS-level x64 program tests. Every file is in a throwaway directory."""
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import run
import sys,json
root=Path(__file__).resolve().parents[1]
win=sys.platform=='win32'
cc=root/'build'/('gyeol.exe' if win else 'gyeol-linux-x64')
total=0
def invoke(exe,*args,data=b'',code=0,error=None,stderr=b''):
    global total
    p=run([exe,*args],cwd=work,input=data,capture_output=True,timeout=30)
    assert p.returncode==code,(Path(exe).name,args[:4],p.returncode,p.stdout[:180],p.stderr[:180])
    if error: assert p.stderr.startswith(error.encode()+b' '),(p.stderr,error)
    else: assert p.stderr.replace(b'\r\n',b'\n')==stderr,p.stderr
    total+=1
    return p.stdout.replace(b'\r\n',b'\n')
def build(src,timed=False,err=None):
    if isinstance(src,str):
        text=src; src=work/'input.gy'; src.write_bytes(text.encode())
    out=work/(str(total)+'.exe')
    p=invoke(cc,'dev','build',src,'-o',out,*(['--timed'] if timed else []),code=1 if err else 0)
    if err: assert json.loads(p)['code']==err and not out.exists(),p
    else: assert json.loads(p)['ok']
    return out
with TemporaryDirectory(prefix='services-',dir=root/'build') as tmp:
    work=Path(tmp)
    def demo(name): return root/'examples'/(name+'.gy')
    exitcode=build("""fn stop(n:i64)->unit{
        if n==0 { exit(0); }
        eprint(-9223372036854775808);eprint(n==1);eprint("error 🌱");exit(n);
    }
    fn main(n:i64)->unit{print("out");stop(n);}""")
    for code in (0,1,2,42,127,128,255):
        expected=f'-9223372036854775808\n{str(code==1).lower()}\nerror 🌱\n'.encode() if code else b''
        assert invoke(exitcode,str(code),code=code,stderr=expected)==b'out\n'
    invalid=build('fn main(n:i64)->unit {exit(n);}')
    for code in (-2**63,-1,256,2**63-1):
        assert not invoke(invalid,str(code),code=2,error='R026')
    assert invoke(build('fn exit(x:i64)->i64 { return x+1; } fn eprint(x:i64)->i64 { return x+2; } fn main()->i64 { return exit(eprint(39)); }'))==b'42\n'
    assert not invoke(build('fn main()->unit{eprint(false);}'),stderr=b'false\n')
    timed_err=build('fn main()->unit{eprint("once");}',True)
    assert int(invoke(timed_err,stderr=b'once\n').split()[-1])>0
    build('fn main()->unit{exit(0);}',True,'S326')
    for bad,err in [('exit(true);','S305'),('exit("0");','S305'),('exit();','S307'),('eprint(1,2);','S307'),
                    ('exit(2);print(1);','S310'),('let x=exit(0);','S317'),('let x=eprint(true);','S317')]:
        build('fn main()->unit{'+bad+'}',err=err)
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
        # A normal process failure is distinct from a failure to launch.
        # Forward the complete language status range, including 1 and 255.
        status=work/'status.gy'
        status.write_bytes(b'fn main(n:i64)->unit{eprint(n);exit(n);}')
        for code in (0,1,2,42,128,255):
            assert not invoke(cc,'dev','run',status,str(code),code=code,stderr=f'{code}\n'.encode())
        status.write_bytes(b'fn main(s:str)->unit{eprint(s);exit(73);}')
        assert not invoke(cc,'dev','run-text',status,'error',code=73,stderr=b'error\n')
        # Every invocation has a start record, then its completion record.
        # Compare the whole sequence to catch dropped or reordered tests.
        for codes in ((0,0),(255,0,1,2,42,127,128,0)):
            paths=[]
            expected=[]
            for index,code in enumerate(codes,1):
                path=work/f'case{index}.gy'
                path.write_bytes(f'fn main()->unit{{exit({code});}}'.encode())
                paths.append(path)
                expected.extend([dict(test=index),dict(test=index,exit=code)])
            failed=sum(code!=0 for code in codes)
            expected.append(dict(ok=failed==0,total=len(codes),failed=failed))
            batch=invoke(cc,'dev','test',*paths,code=int(failed!=0))
            reports=[json.loads(row) for row in batch.splitlines()]
            assert reports==expected,reports
        assert invoke(cc,'dev','run-text',demo('arguments'),*args)==want
        assert invoke(cc,'dev','run-text',demo('matches'),'결결결','결결')==b'2\n'
    else: invoke(argv,b'\x80',code=2,error='R009')
    for index in ('-1','1','9223372036854775807'):
        p=build('fn main()->unit{print(arg_text('+index+'));}')
        invoke(p,'x',code=2,error='R020')
    stream=build(demo('stream'))
    for data in [b'',b'abc',b'\n\n',b'x'*4095+'🌱'.encode()+b'\n',b'y'*1048576,b'abc\r\n'*220000]:
        assert int(invoke(stream,data=data))==len(data)
    for data in (b'\x80',b'a'*1048567+b'\xf0\x80'):
        invoke(stream,data=data,code=2,error='R013')
    for n in [4095,4096,1048567,1048568,1048569,1048577,2097136]:
        payload=b'z'*n+b'\n'+b'a'*(n-1)+'🌱'.encode()+b'\nnext'
        assert int(invoke(stream,data=payload))==len(payload)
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
    assert not invoke(files,first,second,code=2,stderr=b'destination exists\n')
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
    assert int(invoke(files,first,'out'))==1048577
    assert (work/'out').read_bytes()==original.read_bytes()
    # More bytes than the scratch record. Current-directory components
    # need no lookup. Validation still covers the entire path.
    via_stdin=build('fn main()->unit{let path=stdin_text();print(byte_len(read_file(path)));}')
    prefix=b'./'*524289
    assert int(invoke(via_stdin,data=prefix+first.encode()))==1048577
    invoke(via_stdin,data=prefix+b'../file',code=2,error='R018')
    # Single immutable records and bulk input may exceed the old arena.
    # Exercise both indexed directions, a repeated stdin snapshot and
    # the EOF probe after a complete final line.
    many=build("""fn main()->i64 {
        let s=stdin_text();let n=codepoint_count(s);
        assert(str_slice(s,n-1,n)=="🌱");
        assert(byte_len(str_slice(s,0,n-1))==n-1);
        assert(str_slice(s,0,1)=="q");
        assert(s==stdin_text());
        return byte_len(s);
    }""")
    raw=b'q'*((33<<20)+7)+'🌱'.encode()
    assert int(invoke(many,data=raw))==len(raw)
    assert int(invoke(stream,data=raw+b'\nend'))==len(raw)+4
    original.write_bytes(raw)
    assert int(invoke(files,first,'bigcopy'))==len(raw)
    assert (work/'bigcopy').read_bytes()==raw
    del raw
    if not win:
        # A representable record which cannot be mapped reports allocation
        # failure. The first unrepresentable size fails before any payload I/O.
        import resource
        def limited():
            resource.setrlimit(resource.RLIMIT_AS,(96<<20,96<<20))
        for size,err in [(33<<20,b'R014 '),((1<<32)-1,b'R014 '),(1<<32,b'R012 ')]:
            with original.open('wb') as fh: fh.truncate(size)
            p=run([files,first,'no-copy'],cwd=work,input=b'',capture_output=True,timeout=10,preexec_fn=limited)
            assert p.returncode==2 and p.stderr.startswith(err) and not (work/'no-copy').exists(),(size,p.stderr)
            total+=1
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
