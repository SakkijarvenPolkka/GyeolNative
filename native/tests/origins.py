"""Original UTF-8 byte spans on compile-time errors and runtime traps."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,os,sys,subprocess
root=Path(__file__).resolve().parents[1]
win=sys.platform=='win32'
cc=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else root/'build'/('gyeol.exe' if win else 'gyeol-linux-x64')
env={'PATH':''}
if win: env.update({k:os.environ[k] for k in ('SystemRoot','windir')})
passed=0
def check(ok,value):
    global passed
    if not ok: raise AssertionError(value)
    passed+=1
def run(*cmd,code=0,raw=b''):
    p=subprocess.run(cmd,cwd=w,env=env,input=raw,capture_output=True,timeout=60)
    check(p.returncode==code and (code==2 or not p.stderr),(cmd,p.returncode,p.stdout,p.stderr))
    return p
def mapped(body,needle,file,src,focus,sep=b'\n'):
    a=body.index(needle);b=a+len(needle);s=src.index(focus);e=s+len(focus)
    return sep.join([b'//%gy1 1',b'//%% %d %d %d %d %d'%(a,b,file,s,e),body]),dict(file=file,start=s,end=e)
def location(row):
    return ('%d:%d:%d'%(row['file']+1000,row['start'],row['end'])).encode()
with TemporaryDirectory(dir=root/'build',prefix='origins-') as tmp:
    w=Path(tmp);p=w/'unit.gy'
    src='첫줄 🌱\n할당 결과 = 자료[잘못된 위치]\n저장(다음줄)'.encode()
    for bom,sep in [(b'',b'\n'),(b'\xef\xbb\xbf',b'\r\n')]:
        body=b'fn main()->i64 { let n:i64 = true; return n; }'
        code,loc=mapped(body,b'true',7,src,'결과'.encode(),sep)
        p.write_bytes(bom+code)
        obj=json.loads(run(cc,'dev','check',p,'--json',code=1).stdout)
        check(obj['code']=='S305' and obj.get('origin')==loc,obj)
        check(obj['offset']==p.read_bytes().index(b'true'),obj)
    p.write_bytes(mapped(b'fn f()->i64 { return false; }',b'false',12,src,'자료'.encode())[0])
    m=w/'main.gy'
    m.write_bytes(b'fn main()->i64 { return f(); }')
    obj=json.loads(run(cc,'dev','check-many',m,p,code=1).stdout)
    check(obj['fileIndex']==2 and obj.get('origin',{}).get('file')==12,obj)
    for name,body,needle,focus,raw in [
        ('R007',b'fn main()->i64{var a=[1,2];return a[3];}',b'[3]','자료[잘못된 위치]',b''),
        ('R013',b'fn main()->unit{let row=read_line();write(row);}',b'read_line()', '다음줄', b'a'*1048567+b'\xf0\x80'),
        ('R001',b'fn main(n:i64)->i64{return 10/n;}',b'/', '저장',b'')]:
        f=focus.encode()
        code,loc=mapped(body,needle,24,src,f)
        p.write_bytes(code)
        exe=w/(name+('.exe' if win else ''))
        run(cc,'dev','build',p,'-o',exe)
        err=run(exe,*(['0'] if name=='R001' else []),code=2,raw=raw).stderr
        check(err.startswith(name.encode()+b' '+location(loc)+b' '),(err,loc))
        check(src[loc['start']:loc['end']]==f,loc)
        run(cc,'dev','build',p,'-o',w/(name+('.elf' if win else '.exe')),'--target','linux-x64' if win else 'windows-x64')
    # The original file need not fit in the translated module. Both endpoints,
    # the file ID and all diagnostics must survive without decimal packing.
    top=(1<<63)-1
    def at(body,word,source,start,end):
        begin=body.index(word)
        return f'//%gy1 1\n//% {begin} {begin+len(word)} {source} {start} {end}\n'.encode()+body
    for i,(source,start,end) in enumerate([(1,9999999,10000000),(65536,1<<32,(1<<32)+1),
                                           (top-1000,top-19,top)]):
        span=dict(file=source,start=start,end=end)
        p.write_bytes(at(b'fn main()->i64 { return false; }',b'false',source,start,end))
        obj=json.loads(run(cc,'dev','check',p,'--json',code=1).stdout)
        check(obj['code']=='S305' and obj.get('origin')==span,obj)
        for trap,body,word in [
            ('R001',b'fn main(x:i64)->i64{return 10/x;}',b'/'),
            ('R007',b'fn main(x:i64)->i64{var v=[1,2];return v[x-1];}',b'[x-1]'),
            ('R019',b'fn main(x:i64)->i64{let b=read_bytes("absent.file");return array_len(b);}',b'read_bytes')]:
            p.write_bytes(at(body,word,source,start,end))
            dest=w/(f'wide-{i}-{trap}'+('.exe' if win else ''))
            run(cc,'dev','build',p,'-o',dest)
            error=run(dest,'0',code=2).stderr
            check(error.startswith(trap.encode()+b' '+location(span)+b' '),error)
    for a,b,source,start,end in [(0,top,1,0,1),(0,2,top-999,0,1),
                                (0,2,1,0,top+1),(0,2,1,top,top),(0,2,1,0,10**120)]:
        p.write_bytes(f'//%gy1 1\n//% {a} {b} {source} {start} {end}\nfn main()=1'.encode())
        dest=w/'bad-span.exe'
        error=json.loads(run(cc,'dev','build',p,'-o',dest,code=1).stdout)
        check(error['code']=='S342' and not dest.exists(),error)
    for bad in (b'//%gy1 0\n',b'//%gy1 1\n//% 0 999 1 0 1\n',b'//%gy1 1\n//% 0 5 0 1 2\n',
        b'//%gy1 2\n//% 0 7 1 0 2\n//% 6 9 1 2 3\n',b'//%gy2 1\n',b'//%gy1 1\n//% 1 2 2 1 0\n'):
        p.write_bytes(bad+b'fn main()->i64 { return 1; }')
        dest=w/'invalid.exe'
        error=json.loads(run(cc,'dev','build',p,'-o',dest,code=1).stdout)
        check(error['code']=='S342' and not dest.exists(),error)
    p.write_bytes(b'//%gy1 1\n//% 3 4 3 8 9\n//'+ '결'.encode()+b'\nfn main()->i64 { return 0; }')
    check(json.loads(run(cc,'dev','check',p,code=1).stdout)['code']=='S342','split character')
print(json.dumps(dict(passed=passed,run=['S305','R007','R013','R001'],offsets='UTF-8')))
