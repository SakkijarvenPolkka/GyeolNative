"""Exercise immutable value inference while retaining the separate dynamic-index guard."""
from pathlib import Path
import json, tempfile, subprocess as sp, itertools, sys, re
before,after=map(lambda p:Path(p).resolve(),sys.argv[1:])
fixtures=[
('unsigned', 'let p=x&255;', 'p', lambda x:x&255, True),
('smaller','let a=x&51;let p=a;','p',lambda x:x&51,True),
('high','let p=x>>>56;','p',lambda x:(x%2**64)>>56,True),
('arithmetic','let p=x>>56;','p',lambda x:x>>56,False),
('large_mask','let p=x&511;','p',lambda x:x&511,False),
('negative','let p=x&-1;','p',lambda x:x,False),
('changed','var p=x&255;p=x;','p',lambda x:x,False),
('shadow','if x>0 {let t=x&255;_ = t;}let p=x;','p',lambda x:x,False),
('zero','let p=x&0;','p',lambda x:0,True)]
values=[-(1<<63),-257,-1,0,1,77,254,255,256,257,511,(1<<63)-1]
def run(exe,*argv):
    p=sp.run([exe,*map(str,argv)],timeout=5,capture_output=True)
    return p.returncode,p.stdout,p.stderr
count=bad=0
with tempfile.TemporaryDirectory() as name:
    d=Path(name);src=d/'case.gy'
    for ident,head,expr,predict,safe in fixtures:
        src.write_text('fn place(b:[]mut u8,x:i64,j:i64,n:i64)->unit{'+head+
                       'for i in 0..n {b[j+i]='+expr+';}}\n'
                       'fn main(x:i64,j:i64,n:i64)->unit {let b=bytes(3);place(b,x,j,n);print(b[0]);print(b[1]);print(b[2]);}')
        images=[]
        for label,tool in [('old',before),('new',after)]:
            exe=d/label;images.append(exe)
            p=sp.run([tool,'build',src,'--force','-o',exe],capture_output=True)
            assert p.returncode==0,(ident,p.stdout,p.stderr)
            if label=='new':
                sp.run([tool,'build',src,'--target','windows-x64','--force','-o',d/'case.exe'],check=True,stdout=sp.DEVNULL)
                meta=json.loads(sp.check_output([tool,'inspect',src,'--json']))
                fn=next(v['machine'] for v in meta['functions'] if v['name']=='place')
                a,b=fn['body'].values()
                asm=sp.check_output(['objdump','-D','-b','binary','-m','i386:x86-64','-Mintel','--no-show-raw-insn','--start-address='+str(a),'--stop-address='+str(b),exe],text=True)
                branches=sum(bool(re.search(r'\bjbe\s',row)) for row in asm.splitlines())
                assert re.search(r'\bjb\s',asm),(ident,'missing index guard')
                assert (branches==0)==safe,(ident,branches,safe)
                print(ident,fn['ir']['scheduledLoops'],'scheduled, value guards',branches,flush=True)
        for x,(start,n) in itertools.product(values,[(-1,0),(-1,2),(0,3),(1,1),(1,3),(2,1),(3,1)]):
            a,b=[run(exe,x,start,n) for exe in images]
            assert a==b,(ident,x,start,n,a,b)
            valid=not n or (0<=start and start+n<=3 and 0<=predict(x)<=255)
            if valid:
                cells=[predict(x) if start<=k<start+n else 0 for k in range(3)]
                assert b[0]==0 and not b[2] and list(map(int,b[1].split()))==cells
            else:
                assert b[0]>0 and b'R007' in b[1]+b[2],b
                bad+=1
            count+=1
print('PASS',count,'calls,',bad,'identical diagnostics and statuses')
