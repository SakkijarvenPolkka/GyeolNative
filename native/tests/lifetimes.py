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
        invoke([cc,'build',path,'-o',out],w)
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
    # A caller cannot ask for a raw arena cursor or increment the epoch.
    for op in ('mark_tmp','free_tmp','rewind_temporaries','life_leave'):
        path.write_bytes(('fn main()='+op+'()').encode())
        p=invoke([cc,'check',path,'--json'],w,1)
        check(json.loads(p.stdout)['code']=='S306',p.stdout)
    old=b'old\nnew\n'
    test('fn main(){let a=read_line();let old=str_slice(a,0,codepoint_count(a));let b=read_line();write(old);write(b)}',old,old)
    # Refuse release if a surviving slot can retain any part of the row.
    held={'textLoops':0,'retainingLoops':1}
    for prep,store,read in [
        ('var x=""','x=r','x'),
        ('var x=""','x=str_slice(r,0,codepoint_count(r))','x'),
        ('var x=R("")','x=R(r)','x.s'),
        ('var x=R("")','x.s=r','x.s'),
        ('var x=Ok(1)','x=Err(r)','error_or(x,"bad")'),
        ('builder x','append(x,r)','finish(x)'),
        ('vec x:str','x+=r','x[0]'),
        ('vec x:Result','vec_push(x,Err(r))','error_or(x[0],"bad")'),
        ('map x:i64,str','x[0]=r','x[0]'),
        ('map x:str,R','map_put(x,"saved",R(r))','x["saved"].s'),
        ('var x=[R("");1]','x[0].s=r','x[0].s'),
        ('vec x:R;x+=R("")','x[0].s=r','x[0].s')]:
        program='struct R{s:str}\nfn main(){'+prep+';for i in 0..2{let r=read_line();if i==0{'+store+'}else{write('+read+');write(r)}}}'
        test(program,old,old,held)
    # The matcher tracks resolved effects, including a user function call.
    test('fn line()->str=read_line();fn main(){var sum=0;for i in 0..400000{let t=line();sum+=byte_len(t)}sum}',
         b'0123456789abcdef\n'*400000,b'6800000\n',{'textLoops':1})
    test('fn row()->str{while true{let line=read_line();if byte_len(line)>0{return line}break}""}fn main(){let a=row();let b=row();write(a);write(b)}',old,old)
    test('fn row()->str{while true{let line=read_line();if byte_len(line)>0{return line}break}""}fn main(){let a=row();let b=row();write(a);write(b)}',b'',b'')
    # The inner loop can keep a pointer for the rest of the outer iteration.
    test('fn main(){var n=0;for i in 0..200000{var a="";for j in 0..2{let s=read_line();if j==0{a=s}else{assert(a!=s)}}n+=byte_len(a)}n}',
         b'first payload abcde\nother payload abcde\n'*200000,b'4000000\n',{'textLoops':1,'retainingLoops':1})
    # When an inner assignment reaches outside both loops neither may rewind.
    test('fn main(){var x="";for i in 0..2{for j in 0..1{let r=read_line();if i==0{x=r}else{write(x);write(r)}}}}',
         old,old,{'textLoops':0,'retainingLoops':2})
    test('fn main(){var n=0;while true{let r=read_line();if byte_len(r)==0{break}n+=1;continue}n}',
         b'0123456789abcdef\n'*400000,b'400000\n',{'textLoops':1})
    test('fn main(){var n=0;for i in 0..20{let t=read_line();if t=="exit\\n"{break}if t=="skip\\n"{continue}n+=1}write(read_line());n}',
         b'keep\nskip\nexit\nlast\n',b'last\n1\n',{'textLoops':1})
    # Reuse the same address at two different UTF-8 byte offsets. Force both
    # the short cursor and the long checkpoint lookup to cross a rewind.
    pair=('결'*18+'abc결🌱\n'+'🌱'*18+'abc결🌱\n').encode()
    source='''fn main(){
        let persistent=read_line()
        var total=0
        while true {
            let t=read_line()
            if byte_len(t)==0 {break}
            assert(str_slice(t,18,23)=="abc결🌱")
            assert(str_slice(t,20,22)=="c결")
            assert(str_slice(persistent,18,23)=="abc결🌱")
            total+=byte_len(str_slice(t,18,23))
        }
        total
    }'''
    test(source,('결'*18+'abc결🌱\n').encode()+pair*100000,b'2000000\n',{'textLoops':1})
    # Copied keys must survive collisions, growth, NUL, empty input and
    # reused addresses. The map itself is outside the iteration.
    source='''fn main(){
        map freq:str
        for i in 0..100000 {let s=read_line();freq[s]+=1}
        print(map_len(freq))
        print(freq["key-0\\n"])
        print(freq["key-1999\\n"])
    }'''
    inp=b''.join(('key-%d\n'%i).encode() for i in range(2000))
    test(source,inp*50,b'2000\n50\n50\n',{'textLoops':1,'ownerLoops':0})
    # A loop with escaping text is bounded. Never silently reuse that memory.
    test('fn main(){var x="";for i in 0..400000{x=read_line()}write(x)}',
         b'0123456789abcdef\n'*400000,b'',held,'R014')
    check_stream=compile_one((root/'examples/stream.gy').read_text('utf8'),{'textLoops':1})
    test(check_stream,b'',b'0\n')
    test(check_stream,b'a\r\nlast',b'7\n')
    test(check_stream,b'\xe2\x82',b'',err='R013')
    test(check_stream,b'x'*1048576,b'1048576\n')
    test(check_stream,b'x'*1048576+b'\n',b'',err='R012')
print(json.dumps(dict(passed=count,host=host,manualRelease=False)))
