"""Counterexamples to unsafe release. Tests assume no manual allocator access."""
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import run
import sys,json,os
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,win,suffix,invoke,host
count=0
def check(ok,why):
    global count
    assert ok,why
    count+=1
env=dict(PATH='')
if win: env.update({k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ})
with TemporaryDirectory(dir=root/'build',prefix='lifetime-') as folder:
    w=Path(folder); path=w/'scope.gy'
    def compile_one(src,stats=None):
        path.write_bytes(src.encode())
        out=w/(str(count)+suffix)
        invoke([cc,'dev','build',path,'-o',out],w)
        graph=json.loads(invoke([cc,'inspect',path,'--symbols'],w).stdout)
        report=graph['functions'][0]['machine']['lifetimes']
        check(all(report[k]>=0 for k in ['textLoops','retainingLoops','ownerLoops']),graph)
        if stats is not None:
            for k,v in stats.items(): check(report[k]==v,(src,report))
        return out
    def test(src,raw,out,stats=None,err=None):
        exe=compile_one(src,stats) if isinstance(src,str) else src
        p=run([exe],input=raw,capture_output=True,timeout=30,cwd=w,env=env)
        check(p.returncode==(2 if err else 0),(src,p.returncode,p.stderr))
        check(p.stderr.startswith(err.encode()+b' ') if err else not p.stderr,(src,p.stderr))
        check(p.stdout.replace(b'\r\n',b'\n')==out,(src,p.stdout[:180],out[:180]))
    # The cache rewind service occupies the same ABI slot with or without
    # collection operations. Check the real writable reservation, not just
    # output file size or a process working-set sample.
    def work_bytes(data,osname):
        import struct
        if osname=='linux-x64':
            slots=[struct.unpack_from('<IIQQQQQQ',data,64+i*56) for i in range(5)]
            work,=[row for row in slots if row[:2]==(1,6)]
            assert work[5]==0 and work[3]%4096==0
            return work[6]
        pe=int.from_bytes(data[60:64],'little')
        start=pe+24+int.from_bytes(data[pe+20:pe+22],'little')
        count=int.from_bytes(data[pe+6:pe+8],'little')
        pos,=[i for i in range(start,start+40*count,40) if data[i:i+8]==b'.gwork\0\0']
        size,addr,raw=struct.unpack_from('<III',data,pos+8)
        assert raw==0 and addr%4096==0
        # The immutable suffix follows writable storage in virtual memory.
        pos+=40
        assert data[pos:pos+8].rstrip(b'\0')==b'.gconst'
        extent,base=struct.unpack_from('<II',data,pos+8)
        assert addr+size==base and extent>0
        assert struct.unpack_from('<I',data,pos+36)[0]==0x40000040
        assert base+extent==int.from_bytes(data[pe+80:pe+84],'little')
        return size
    # Dynamic blocks are mapped on demand. Enabling collections or
    # byte views must not reserve a second fixed arena in the image.
    for local,term,expected in [
        ('','0',15),
        ('vec x:i64;vec_push(x,i);','x[0]',25),
        ('map x:str,i64;x[t]=i;','x[t]',25),
        ('let x=bytes(1);x[0]=i;','x[0]',25)]:
        src=('fn main()->i64{var sum=0;for i in 0..5{let t=str_concat("결",int_text(i));'
             +local+'let part=str_slice(t,0,1);sum=sum+byte_len(part)+'+term+';}return sum;}')
        path.write_bytes(src.encode())
        for system in ('windows-x64','linux-x64'):
            for timed in (False,True):
                out=w/('reservation'+str(count)+('.exe' if system=='windows-x64' else '.elf'))
                invoke([cc,'dev','build',path,'-o',out]+(['--timed'] if timed else [])+['--target',system],w)
                reserved=work_bytes(out.read_bytes(),system)
                check(0<reserved<40<<20,(system,timed,local,reserved))
                if system==host:
                    result=invoke([out],w).stdout.splitlines()
                    check(len(result)==1+int(timed) and int(result[0])==expected,result)
    # A caller cannot ask for a raw arena cursor or increment the epoch.
    for op in ('mark_tmp','free_tmp','rewind_temporaries','life_leave'):
        path.write_bytes(('fn main()->i64{return '+op+'();}').encode())
        p=invoke([cc,'dev','check',path,'--json'],w,1)
        check(json.loads(p.stdout)['code']=='S306',p.stdout)
    old=b'old\nnew\n'
    test('fn main()->unit{let a=read_line();let old=str_slice(a,0,codepoint_count(a));let b=read_line();write(old);write(b);}',old,old)
    # Refuse release if a surviving slot can retain any part of the row.
    held={'textLoops':0,'retainingLoops':1}
    for prep,store,read in [
        ('var x=""','x=r','x'),
        ('var x=""','x=str_slice(r,0,codepoint_count(r))','x'),
        ('var x=R("")','x=R(r)','x.s'),
        ('var x=R("")','x.s=r','x.s'),
        ('var x=Ok(1)','x=Err(r)','error_or(x,"bad")'),
        ('builder x','append(x,r)','finish(x)'),
        ('vec x:str','vec_push(x,r)','x[0]'),
        ('vec x:Result','vec_push(x,Err(r))','error_or(x[0],"bad")'),
        ('map x:i64,str','x[0]=r','x[0]'),
        ('map x:str,R','x["saved"]=R(r)','x["saved"].s'),
        ('var x=[R("");1]','x[0].s=r','x[0].s'),
        ('vec x:R;vec_push(x,R(""))','x[0].s=r','x[0].s')]:
        program='struct R{s:str}\nfn main()->unit{'+prep+';for i in 0..2{let r=read_line();if i==0{'+store+';}else{write('+read+');write(r);}}}'
        test(program,old,old,held)
    # Numeric record arrays in an outer scope do not retain a row. The
    # UTF-8 payload is small, but 5*23+8 bytes per row exhausts a 32 MiB arena.
    numeric='''struct Stats{turns:i64,bytes:i64}
fn main()->unit{
    var st:[Stats;4]=[Stats(0,0);4];
    var n=0;
    while true {
        let row=read_line();
        if byte_len(row)==0 { break; }
        let idx=n%4;
        st[idx].turns=st[idx].turns+1;
        st[idx].bytes=st[idx].bytes+byte_len(row);
        n=n+1;
    }
    for i in 0..4 {print(st[i].turns);print(st[i].bytes);}
}'''
    test(numeric,b'0123456789012345678901\n'*300000,b'75000\n1725000\n'*4,
         {'textLoops':1,'retainingLoops':0,'ownerLoops':0})
    # A sibling field can still retain a row when the counter is numeric.
    saved='''struct Saved{turns:i64,row:str}
fn main()->unit{
    var st=[Saved(0,"");4];
    for i in 0..4 {let r=read_line();st[i].turns=st[i].turns+1;st[i].row=r;}
    for j in 0..4 {write(st[j].row);}
}'''
    rows=b'zero\nunit\npair\nlast\n'
    test(saved,rows,rows,held)
    # The matcher tracks resolved effects, including a user function call.
    test('fn line()->str { return read_line(); }fn main()->i64{var sum=0;for i in 0..400000{let t=line();sum=sum+byte_len(t);}return sum;}',
         b'0123456789abcdef\n'*400000,b'6800000\n',{'textLoops':1})
    test('fn row()->str{while true{let line=read_line();if byte_len(line)>0{return line;}break;}return "";}fn main()->unit{let a=row();let b=row();write(a);write(b);}',old,old)
    test('fn row()->str{while true{let line=read_line();if byte_len(line)>0{return line;}break;}return "";}fn main()->unit{let a=row();let b=row();write(a);write(b);}',b'',b'')
    # The inner loop can keep a pointer for the rest of the outer iteration.
    test('fn main()->i64{var n=0;for i in 0..200000{var a="";for j in 0..2{let s=read_line();if j==0{a=s;}else{assert(a!=s);}}n=n+byte_len(a);}return n;}',
         b'first payload abcde\nother payload abcde\n'*200000,b'4000000\n',{'textLoops':1,'retainingLoops':1})
    # When an inner assignment reaches outside both loops neither may rewind.
    test('fn main()->unit{var x="";for i in 0..2{for j in 0..1{let r=read_line();if i==0{x=r;}else{write(x);write(r);}}}}',
         old,old,{'textLoops':0,'retainingLoops':2})
    test('fn main()->i64{var n=0;while true{let r=read_line();if byte_len(r)==0{break;}n=n+1;continue;}return n;}',
         b'0123456789abcdef\n'*400000,b'400000\n',{'textLoops':1})
    test('fn main()->i64{var n=0;for i in 0..20{let t=read_line();if t=="exit\\n"{break;}if t=="skip\\n"{continue;}n=n+1;}write(read_line());return n;}',
         b'keep\nskip\nexit\nlast\n',b'last\n1\n',{'textLoops':1})
    # Reuse the same address at two different UTF-8 byte offsets. Force both
    # the short cursor and the long checkpoint lookup to cross a rewind.
    pair=('결'*18+'abc결🌱\n'+'🌱'*18+'abc결🌱\n').encode()
    source='''fn main()->i64{
        let persistent=read_line();
        var total=0;
        while true {
            let t=read_line();
            if byte_len(t)==0 {break;}
            assert(str_slice(t,18,23)=="abc결🌱");
            assert(str_slice(t,20,22)=="c결");
            assert(str_slice(persistent,18,23)=="abc결🌱");
            total=total+byte_len(str_slice(t,18,23));
        }
        return total;
    }'''
    test(source,('결'*18+'abc결🌱\n').encode()+pair*100000,b'2000000\n',{'textLoops':1})
    # Copied keys must survive collisions, growth, NUL, empty input and
    # reused addresses. The map itself is outside the iteration.
    source='''fn main()->unit{
        map freq:str,i64;
        for i in 0..100000 {let s=read_line();freq[s]=map_get_or(freq,s,0)+1;}
        print(map_len(freq));
        print(freq["key-0\\n"]);
        print(freq["key-1999\\n"]);
    }'''
    inp=b''.join(('key-%d\n'%i).encode() for i in range(2000))
    test(source,inp*50,b'2000\n50\n50\n',{'textLoops':1,'ownerLoops':0})
    # The old all-or-nothing policy retained 40,000,000 bytes to keep one
    # header. Pin actual escaping iterations, including continue and break.
    header=b'header-'+b'X'*92+b'\n'
    middle=b'middle-'+b'Y'*92+b'\n'
    tail=b'ending-'+b'Z'*92+b'\n'
    stream=header+middle*399998+tail
    test('''fn main()->i64{
        var title="";
        var n=0;
        while true {
            let r=read_line();
            if byte_len(r)==0 {break;}
            if n==0 {title=r;}
            n=n+1;
        }
        write(title);
        return n;
    }''',stream,header+b'400000\n',held)
    test('''fn main()->unit{
        vec kept:str;
        for i in 0..400000 {
            let r=read_line();
            if i==0 {vec_push(kept,r);continue;}
            if i==200000 {vec_push(kept,r);}
            if i==399999 {vec_push(kept,r);break;}
        }
        write(kept[0]);write(kept[1]);write(kept[2]);
    }''',stream,header+middle+tail,held)
    test('''fn main()->unit{
        var first="";
        for i in 0..400 {
            for j in 0..1000 {
                let r=read_line();
                if i==0 && j==0 {first=r;continue;}
                assert(byte_len(str_slice(r,0,3))==3);
            }
        }
        write(first);
    }''',stream,header,{'textLoops':0,'retainingLoops':2})
    test('''fn main()->unit{
        var first="";
        for i in 0..400000 {
            vec scratch:i64;
            let r=read_line();
            vec_push(scratch,i);
            if i==0 {first=r;}
        }
        write(first);
    }''',stream,header,{'textLoops':0,'retainingLoops':1,'ownerLoops':1})
    # Retained records cross the old 32 MiB boundary without overwriting a live value.
    test('fn main()->unit{var x="";for i in 0..400000{x=read_line();}write(x);}',
         b'0123456789abcdef\n'*400000,b'0123456789abcdef\n',held)
    check_stream=compile_one((root/'examples/stream.gy').read_text('utf8'),{'textLoops':1})
    test(check_stream,b'',b'0\n')
    test(check_stream,b'a\r\nlast',b'7\n')
    test(check_stream,b'\xe2\x82',b'',err='R013')
    test(check_stream,b'x'*1048576,b'1048576\n')
    test(check_stream,b'x'*1048576+b'\n',b'1048577\n')
print(json.dumps(dict(passed=count,host=host,manualRelease=False)))
