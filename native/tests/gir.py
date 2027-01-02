"""Exercise the public GIR1 contract with independent value and rejection oracles."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,os,random,struct,subprocess,sys

root=Path(__file__).resolve().parents[1]
win=sys.platform=='win32'
cc=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else root/'build'/('gyeol.exe' if win else 'gyeol-linux-x64')
env={'PATH':''}
if win: env.update({k:os.environ[k] for k in ('SystemRoot','windir')})
passed=0
executions=0
seen=set()
def check(ok,problem):
    global passed
    if not ok: raise AssertionError(problem)
    passed+=1
def run(*cmd,code=0):
    p=subprocess.run(cmd,cwd=w,env=env,input=b'',capture_output=True,timeout=15)
    if p.returncode!=code or (code!=2 and p.stderr):
        raise AssertionError((cmd,p.returncode,p.stdout[:512],p.stderr[:512],src.read_bytes()[:800]))
    return p
def invoke(*args):
    return json.loads(run(cc,*args).stdout)
def unit(n,body):
    args=''.join(' %d i64'%i for i in range(1,n+1))
    return f'gir1\nfn 0 i64\nbb 0 {n}{args}\n{body.strip()}\nend\n'
def compile_ir(text,roundtrip=False,stats=False):
    global serial,exe
    serial+=1
    seen.update(line.split()[0] for line in text.splitlines() if line.strip())
    src.write_bytes(text.encode())
    exe=w/f'p{serial}.exe'
    invoke('dev','build',src,'-o',exe)
    if roundtrip:
        bits=w/f'p{serial}.gib'
        inv=w/f'p{serial}.gir'
        invoke('ir-pack',src,'-o',bits)
        invoke('ir-dump',bits,'-o',inv)
        check(inv.read_bytes()==src.read_bytes(),(text,inv.read_bytes()))
        check(bits.read_bytes()[:4]==b'GIB1' and bits.stat().st_size%8==4,bits)
        check(invoke('inspect',bits,'--symbols')==invoke('inspect',src,'--symbols'),bits)
        for target,magic in [('linux-x64',b'\x7fELF'),('windows-x64',b'MZ')]:
            data=[]
            for item in (src,bits):
                out=w/(target+str(serial)+item.suffix+('.exe' if target=='windows-x64' else '.bin'))
                invoke('dev','build',item,'-o',out,*(() if (target=='windows-x64')==win else ('--target',target)))
                data.append(out.read_bytes())
            check(data[0].startswith(magic) and data[0]==data[1],(target,text))
            if (target=='windows-x64')==win: check(data[0]==exe.read_bytes(),target)
    if stats: return invoke('inspect',src,'--symbols')['ir']
def result(expected,*args):
    global executions
    p=run(exe,*map(str,args))
    check(p.stdout.strip()==str(expected).encode(),(args,expected,p.stdout,src.read_bytes()[:700]))
    executions+=1
def trap(prefix,*args):
    global executions
    p=run(exe,*map(str,args),code=2)
    check(p.stderr.startswith(prefix.encode()+b' '),(prefix,p.stderr))
    executions+=1
def reject(text,code,span=None):
    raw=text.encode() if isinstance(text,str) else text
    src.write_bytes(raw)
    p=run(cc,'dev','check',src,'--json',code=1)
    error=json.loads(p.stdout)
    check(not error['ok'] and error['code']==code,(code,error,raw[:240]))
    if span is not None: check(error.get('origin')==span,error)
    for action in ('ir-pack','build'):
        bad=w/('refused.exe' if action=='build' else 'refused.gib')
        run(cc,*(['dev'] if action=='build' else []),action,src,'-o',bad,code=1)
        check(not bad.exists(),(action,raw[:100]))
MIN=-(1<<63)
MAX=(1<<63)-1
MASK=(1<<64)-1
def signed(x): return ((x-MIN)&MASK)+MIN
def quotient(x,y): return signed(abs(x)//abs(y)*(-1 if (x<0)!=(y<0) else 1))
def remainder(x,y): return signed(x-quotient(x,y)*y)
def bits(x): return struct.unpack('<q',struct.pack('<d',x))[0]
def invariants(n):
    # The original intervals do not overlap beyond the adjacent add.
    rows=['imm i64 3 0','imm i64 4 1','jmp 1 2 1 3',
          'loop 1 3 2 5 i64 6 i64','br i64 5 2 0 3 1 6','bb 2 0']
    total=6
    for k in range(1,n+1):
        i=total+1
        rows += [f'imm i64 {i} {k}', f'add i64 {i+1} 2 {i}', f'add i64 {i+2} {total} {i+1}']
        total=i+2
    rows += [f'sub i64 {total+1} 5 4', f'jmp 1 2 {total+1} {total}',
             f'bb 3 1 {total+2} i64', f'ret i64 {total+2}']
    return unit(2,'\n'.join(rows))

def large_allocations(pe):
    # Inspect unwind entries, not opcode patterns in arbitrary section data.
    def read(at,fmt):
        return struct.unpack_from('<'+fmt,pe,at)
    head,=read(60,'I')
    offset=head+24+read(head+20,'H')[0]
    sections=[read(offset+40*i+12,'III') for i in range(read(head+6,'H')[0])]
    def rva(addr):
        pos,=[start+addr-base for base,n,start in sections if base<=addr<base+n]
        return pos
    table,width=read(head+24+112+8*3,'II')
    assert width%12==0 and width>0
    for pos in range(rva(table),rva(table)+width,12):
        at=rva(read(pos+8,'I')[0])
        version,prolog,count,_=read(at,'BBBB')
        if count>=3 and pe[at+5]==0x11:
            assert version==1 and pe[at+4]==prolog
            yield read(at+6,'I')[0]

def pressure(n):
    a=['add i64 %d 1 1'%i for i in range(2,2+n)]
    j=2
    for i in range(3,2+n):
        a.append('add i64 %d %d %d'%(i+n-1,j,i))
        j=i+n-1
    return unit(1,'\n'.join(a+['ret i64 %d'%j]))
with TemporaryDirectory(dir=root/'build',prefix='gir-') as tmp:
    w=Path(tmp)
    src=w/'source.gir'
    serial=0
    total=(root/'examples/ir-sum.gir').read_bytes().decode()
    info=compile_ir(total,True,True)
    check(info['loopDepth']==1 and info['blocks']==4 and info['values']==9,info)
    for n in (-1,0,1,2,33,1000000): result(n*(n-1)//2 if n>0 else 0,n)
    mem=(root/'examples/ir-memory.gir').read_bytes().decode()
    compile_ir(mem,True)
    for offset in (0,1,8): result(42,offset,298)
    for offset in (MIN,-1,9,16,MAX): trap('R007 1007:12:24',offset,11)
    compile_ir(unit(3,'''at 5 1 6
alloc ptr 4 1
to_u8 i64 5 2
st u8 4 3 5
ld u8 6 4 3
to_i64 u8 7 6
ret i64 7'''),True)
    for length,value,offset in [(1,-2,0),(32,456,31),(33,511,21)]:
        result(value&255,length,value,offset)
    trap('R007 1005:1:6',-1,1,0)
    trap('R014 1005:1:6',MAX,1,0)
    trap('R007 999:3:1',0,1,0)
    compile_ir(unit(2,'''alloc ptr 3 1
ld i64 4 3 2
ret i64 4'''))
    result(0,8,0)
    result(0,99999,111)
    for size,off in [(7,0),(8,1),(4,-1)]: trap('R007 999:2:1',size,off)
    compile_ir(unit(2,'''imm i64 3 8
alloc ptr 4 3
to_f64 i64 5 1
st f64 4 2 5
ld f64 6 4 2
sqrt f64 7 6
to_i64 f64 8 7
ret i64 8'''),True)
    for a,b in [(81,9),(2,1),(-1,0)]: result(b,a,0)
    compile_ir(unit(1,'''imm i64 2 8
alloc ptr 3 2
imm i64 4 0
st i64 3 4 1
call i64 5 1 2 3 4
ret i64 5
end
fn 1 i64
bb 1 2 6 ptr 7 i64
ld i64 8 6 7
ret i64 8'''),True)
    result(109,109)
    info=compile_ir(unit(1,'''to_f64 i64 2 1
call f64 3 1 1 2
add f64 4 2 3
to_i64 f64 5 4
ret i64 5
end
fn 1 f64
bb 1 1 6 f64
mul f64 7 6 6
ret f64 7'''),True,True)
    check(info['calls']==1 and info['spills']>=1,info)
    for x in (0,11,-5,10001): result(x+x*x,x)
    info=compile_ir(pressure(22),False,True)
    check(info['spills']>=15,info)
    for x in (-330,0,13,MAX): result(signed(44*x),x)
    ops={'add':lambda a,b:a+b,'sub':lambda a,b:a-b,'mul':lambda a,b:a*b,
         'div':quotient,'rem':remainder,'and':lambda a,b:a&b,'or':lambda a,b:a|b,
         'xor':lambda a,b:a^b,'sar':lambda a,b:a>>(b&63),'shr':lambda a,b:(a&MASK)>>(b&63),
         'shl':lambda a,b:a<<(b&63),'rol':lambda a,b:(a<<(b&63))|((a&MASK)>>(-b&63)),
         'ror':lambda a,b:((a&MASK)>>(b&63))|(a<<(-b&63)),
         'lt':lambda a,b:a<b,'le':lambda a,b:a<=b,'eq':lambda a,b:a==b,
         'ne':lambda a,b:a!=b,'ge':lambda a,b:a>=b,'gt':lambda a,b:a>b}
    rng=random.Random(1717)
    for name,ref in ops.items():
        compile_ir(unit(2,f'{name} i64 3 1 2\nret i64 3'))
        for a,b in [(MIN,-1),(MAX,1),(0,64),(-55,65),(-7,-7),(0,0),(3,MIN),
                    (rng.randint(MIN,MAX),rng.randint(MIN,MAX))]:
            if not b and name in ('div','rem'):
                trap('R001 999:1:1',a,b)
            else: result(signed(ref(a,b)),a,b)
    for name,ref in [('neg',lambda a:-a),('not',lambda a:~a)]:
        compile_ir(unit(1,f'{name} i64 2 1\nret i64 2'))
        for a in (MIN,MAX,-1,0,17): result(signed(ref(a)),a)
    for op in ('add','sub','mul','div','lt','le','eq','ne','ge','gt'):
        cvt='bits f64 6 5\nret i64 6' if op in ('add','sub','mul','div') else 'ret i64 5'
        compile_ir(unit(2,f'frombits i64 3 1\nfrombits i64 4 2\n{op} f64 5 3 4\n{cvt}'))
        for a,b in [(4.5,2.0),(-1.5,3.25),(-0.0,-2.5)]+([] if 'bits' in cvt else [(float('nan'),2.0),(1.0,1.0)]):
            if 'bits' in cvt: expected=bits((a/b) if op=='div' else ops[op](a,b))
            else: expected=int(ops[op](a,b))
            result(expected,bits(a),bits(b))
    compile_ir(unit(1,'frombits i64 2 1\nto_i64 f64 3 2\nret i64 3'))
    for x,y in [(float('nan'),0),(float('inf'),MAX),(float('-inf'),MIN),(3.98,3),(-3.75,-3)]:
        result(y,bits(x))
    for op,ref in [('div',quotient),('rem',remainder)]:
        for d in [1,-1,2,-2,7,10,97,-101,65536,65537,MAX,MIN,rng.randint(3,MAX)]:
            info=compile_ir(unit(1,f'imm i64 2 {d}\n{op} i64 3 1 2\nret i64 3'),stats=True)
            check(info['reducedDivisions']==1,(d,info))
            for a in (MIN,MIN+1,-161,0,1234,MAX,rng.randint(MIN,MAX)):
                result(ref(a,d),a)
            if d in (10,65536,97):
                direct=exe.read_bytes()
                # An immediate divisor must not be materialized and then
                # discarded on the way to the shared division selector.
                check(b'\x41\xba'+struct.pack('<I',d) not in direct,('unused MOV r10d',op,d))
                info=compile_ir(unit(1,f'imm i64 2 {d-1}\nimm i64 3 1\nadd i64 4 2 3\n{op} i64 5 1 4\nret i64 5'),stats=True)
                check(info['reducedDivisions']==1 and info['constants']==3,info)
                check(direct==exe.read_bytes(),('constant expression changed emitted bytes',op,d))
                result(ref(-75533,d),-75533)
    for size in (24,122,123,173):
        info=compile_ir(invariants(size),size==123,True)
        check(info['hoisted']==0 and info['spills']==0,info)
        for steps,x in [(0,117),(1,0),(4,-63),(9,149)]:
            result(steps*(size*x+size*(size+1)//2),steps,x)
    # Exchange two loop arguments on the back edge. Sequential assignment is wrong.
    info=compile_ir(unit(3,'''imm i64 4 1
jmp 1 3 1 2 3
loop 1 2 3 5 i64 6 i64 7 i64
sub i64 8 5 4
br i64 5 1 3 8 7 6 2 1 6
bb 2 1 9 i64
ret i64 9'''),True,True)
    for n in (0,1,2,13,142): result(12 if n%2==0 else 34,n,12,34)
    # Hoist a non-trapping operation, keep its value live across the latch.
    info=compile_ir(unit(2,'''imm i64 3 0
imm i64 4 1
jmp 1 2 1 3
loop 1 3 2 5 i64 6 i64
br i64 5 2 0 3 1 6
bb 2 0
mul i64 7 2 2
add i64 8 6 7
sub i64 9 5 4
jmp 1 2 9 8
bb 3 1 10 i64
ret i64 10'''),True,True)
    check(info['hoisted']==1,info)
    for n in (0,1,122334): result(n*81,n,-9)
    info=compile_ir(unit(2,'''imm i64 3 0
imm i64 4 1
jmp 1 2 1 3
loop 1 5 2 5 i64 6 i64
br i64 5 2 0 5 1 6
bb 2 0
jmp 3 2 2 6
loop 3 4 2 7 i64 8 i64
add i64 9 8 4
sub i64 10 7 4
br i64 7 3 2 10 9 4 1 8
bb 4 1 11 i64
sub i64 12 5 4
jmp 1 2 12 11
bb 5 1 13 i64
ret i64 13'''),True,True)
    check(info['loopDepth']==2,info)
    for a,b in [(0,11),(10,0),(4,3),(106,55)]: result(a*b,a,b)
    for bad in (b'GIB1',b'GIB1\x24',b'GIB1'+struct.pack('<q',127),b'gir1\nfn ? i64\n',
                unit(0,'imm i64 1 9223372036854775808\nret i64 1'),
                unit(0,'imm i64 1 -9223372036854775809\nret i64 1')):
        reject(bad,'S343')
    for source,start,end in [(1,9999999,10000000),(65536,1<<32,(1<<32)+7),(MAX-1000,MAX-10,MAX)]:
        prefix=f'at {source} {start} {end}\n'
        compile_ir(unit(2,prefix+'div i64 3 1 2\nret i64 3'),True)
        result(42,84,2)
        trap(f'R001 {1000+source}:{start}:{end}',7,0)
        reject(unit(1,prefix+'ret f64 1'),'S345',dict(file=source,start=start,end=end))
    reject(unit(1,f'at {MAX-999} 1 2\nret i64 1'),'S342')
    reject(unit(1,f'at 1 0 {MAX+1}\nret i64 1'),'S343')
    reject(unit(1,'at 0 2 12\nret i64 1'),'S342')
    reject(unit(1,'at 19 20 12\nret i64 1'),'S342')
    reject(unit(1,'ret i64 2'),'S344')
    reject(unit(1,'neg i64 1 1\nret i64 1'),'S344')
    reject(unit(1,'br i64 1 1 0 2 0\nbb 1 0\nimm i64 2 7\njmp 2 0\nbb 2 0\nret i64 2'),'S344')
    reject(unit(1,'at 19 2 12\nret f64 1'),'S345',dict(file=19,start=2,end=12))
    reject(unit(1,'jmp 1 1 1\nbb 1 1 2 u8\nret i64 1'),'S345')
    reject(unit(1,'imm u8 2 256\nret i64 1'),'S345')
    reject(unit(1,'jmp 0 0'),'S346')
    reject(unit(1,'jmp 1 0\nbb 1 0\njmp 1 0'),'S346')
    reject(unit(1,'ret i64 1\nbb 1 0\nret i64 1'),'S346')
    reject(unit(1,'imm ptr 2 1\nret i64 1'),'S347')
    reject(unit(1,'ld i64 2 1 1\nret i64 2'),'S347')
    reject(unit(1,'imm i64 2 7\nalloc ptr 3 2\nimm i64 4 0\nld i64 5 3 4\nret i64 5'),'S347')
    reject(unit(1,'alloc ptr 2 1\nst ptr 2 1 2\nret i64 1'),'S347')
    # Calls guard the physical stack, including both direct and mutual
    # recursion. Handle metadata must remain independent of the guard.
    compile_ir(unit(1,'at 2 3 12\ncall i64 2 0 1 1\nret i64 2'),True)
    trap('R004 1002:3:12',1)
    recursive=unit(1,'''imm i64 2 8
alloc ptr 3 2
imm i64 4 0
st i64 3 4 1
call i64 5 1 2 1 3
free ptr 3
ret i64 5
end
fn 1 i64
bb 1 2 6 i64 7 ptr
imm i64 8 0
gt i64 9 6 8
br i64 9 2 0 3 0
bb 2 0
imm i64 10 1
sub i64 11 6 10
at 4 7 12
call i64 12 1 2 11 7
add i64 13 12 6
ret i64 13
bb 3 0
ld i64 14 7 8
ret i64 14''')
    compile_ir(recursive,True)
    for n in (0,1,500,4096):
        result(n+n*(n+1)//2,n)
    trap('R004 1004:7:12',200000)
    # Cross the inline block, value, frame, instruction and edge tables.
    # Even disjoint functions whose IDs differ by 64 cannot share values.
    def chain(n):
        rows=['gir1']
        for i in range(n):
            v=2*i+1
            rows.extend([f'fn {i} i64',f'bb {i} 1 {v} i64'])
            if i+1<n:
                rows.extend([f'call i64 {v+1} {i+1} 1 {v}',f'ret i64 {v+1}'])
            else: rows.append(f'ret i64 {v}')
            rows.append('end')
        return '\n'.join(rows)+'\n'
    for n in (512,513,2305):
        compile_ir(chain(n),True)
        result(42,42)
    reject(chain(65).replace('ret i64 129\n','ret i64 1\n'),'S344')
    reject(chain(512)+'fn 512 i64\nbb 512 0\nret i64 1\nend\n','S344')
    # One function with more than 8192 source locations. A single hot
    # value remains live, avoiding any dependency on spill pressure.
    rows=[f'at 5 {i} {i+1}\nadd i64 {i} {i-1} 1' for i in range(2,9002)]
    compile_ir(unit(1,'\n'.join(rows+['ret i64 9001'])),True)
    result(9001*3,3)
    rows[-1]='at 5 9001 9002\nadd i64 9001 9002 1'
    reject(unit(1,'\n'.join(rows+['ret i64 9001'])),'S344',dict(file=5,start=9001,end=9002))
    # Cross an old mask boundary with a diamond and a loop. A value
    # defined on just one arm does not dominate the join block.
    padding=''.join(f'jmp {b} 0\nbb {b} 0\n' for b in range(1,65))
    diamond=unit(1,padding+'''br i64 1 65 0 66 0
bb 65 0
imm i64 2 7
jmp 67 1 2
bb 66 0
jmp 67 1 1
bb 67 1 3 i64
ret i64 3''')
    compile_ir(diamond,True)
    result(7,1)
    result(0,0)
    reject(diamond.replace('ret i64 3','ret i64 2'),'S344')
    loop=unit(1,padding+'''imm i64 2 0
imm i64 3 1
jmp 65 1 2
loop 65 67 1 4 i64
lt i64 5 4 1
br i64 5 66 0 67 0
bb 66 0
add i64 6 4 3
jmp 65 1 6
bb 67 0
ret i64 4''')
    compile_ir(loop,True)
    result(1234,1234)
    reject(loop.replace('jmp 65 1 6','jmp 64 0'),'S346')
    reject(loop.replace('jmp 65 1 2','jmp 66 0'),'S346')
    # A call captures all arguments before any destination is assigned.
    # Reverse them, rotate once on a block edge, then use a noncommutative
    # fold to catch a lost value, register cycle or wrong stack slot.
    for n in (4,5,12,129,1025):
        first=list(range(n+2,2*n+2))
        second=list(range(2*n+2,3*n+2))
        actual=' '.join(map(str,range(n,0,-1)))
        shape=lambda ids:' '.join(str(j)+' i64' for j in ids)
        order=' '.join(map(str,first[1:]+first[:1]))
        rows=[f'call i64 {n+1} 1 {n} {actual}',f'ret i64 {n+1}','end','fn 1 i64',
              f'bb 1 {n} '+shape(first),f'jmp 2 {n} {order}',f'bb 2 {n} '+shape(second)]
        value=second[0]
        for j,k in enumerate(second[1:]):
            result_id=second[-1]+2*j+2
            rows.extend([f'add i64 {result_id-1} {value} {value}',f'sub i64 {result_id} {result_id-1} {k}'])
            value=result_id
        rows.append(f'ret i64 {value}')
        text=unit(n,'\n'.join(rows))
        compile_ir(text,True)
        values=[(j*73)%97-25 for j in range(n)]
        terms=values[::-1]
        terms=terms[1:]+terms[:1]
        expected=terms[0]
        for v in terms[1:]: expected=signed(2*expected-v)
        result(expected,*values)
        if n==5:
            reject(text.replace('5 5 4 3 2 1','4 5 4 3 2'),'S345')
            reject(text.replace('5 5 4 3 2 1','5 5 4 3 2 99'),'S344')
    for n in (132,512,2049):
        info=compile_ir(pressure(n),True,True)
        check(info['spills']>=n-11,info)
        for x in (-7,0,MAX): result(signed(2*n*x),x)
    # More than 65535 spill words require the unscaled Windows encoding.
    n=65600
    compile_ir(pressure(n))
    result(2*n*42,42)
    pe=exe
    if not win:
        import resource
        def small_stack():
            resource.setrlimit(resource.RLIMIT_STACK,(512<<10,512<<10))
        failed=subprocess.run([exe,'42'],cwd=w,env=env,capture_output=True,timeout=15,preexec_fn=small_stack)
        check(failed.returncode==2 and not failed.stdout and failed.stderr.startswith(b'R004 '),failed)
        pe=w/'large-frame.exe'
        invoke('dev','build',src,'-o',pe,'--target','windows-x64')
    sizes=list(large_allocations(pe.read_bytes()))
    check(len(sizes)==1 and (n-11)*8<=sizes[0]<=(n+16)*8 and sizes[0]%8==0,sizes)
    reject(unit(1,'jmp 1 2147483647 1'),'S343')
    regions=(root/'examples/ir-regions.gir').read_bytes().decode()
    info=compile_ir(regions,True,True)
    for reps,size in [(0,32),(2,41943040),(8193,4096),(123,1)]:
        result(sum(i&255 for i in range(reps)),reps,size)
    trap('R007 1001:17:25',1,0)
    trap('R007 1001:10:16',1,-1)
    for stale in ['free ptr 2','ld u8 6 2 3','st u8 2 3 4']:
        source=unit(1,f'''alloc ptr 2 1
imm i64 3 0
imm u8 4 21
free ptr 2
alloc ptr 5 1
at 31 10 12
{stale}
ret i64 1''')
        compile_ir(source)
        trap('R007 1031:10:12',4096)
    # The call makes a second alias. Returning that alias cannot revalidate it.
    compile_ir(unit(1,'''alloc ptr 2 1
call ptr 3 1 1 2
at 2 33 44
free ptr 3
ret i64 1
end
fn 1 ptr
bb 1 1 4 ptr
free ptr 4
ret ptr 4'''),True)
    trap('R007 1002:33:44',1024)
    compile_ir(unit(1,'''to_f64 i64 2 1
imm i64 3 0
alloc ptr 4 3
free ptr 4
to_i64 f64 5 2
ret i64 5'''))
    result(-998,-998)
    compile_ir(regions.replace('free ptr 9\n',''))
    for n in (2047,2048,4096,4097,8193):
        result(sum(i&255 for i in range(n)),n,1)
    # A live handle read after several page allocations still designates
    # the original mapping. A released alias stays stale across reuse.
    old=unit(1,'''imm i64 2 1
imm i64 3 0
imm u8 4 42
alloc ptr 5 2
st u8 5 3 4
call i64 6 1 2 1 2
ld u8 7 5 3
free ptr 5
to_i64 u8 8 7
ret i64 8''')
    def more_pages(offset):
        # Number the helper's blocks and values independently.
        return 'fn 1 i64\n'+f'bb 1 2 {offset+1} i64 {offset+2} i64\n'+f'''imm i64 {offset+3} 0
jmp 2 1 {offset+3}
loop 2 4 1 {offset+4} i64
lt i64 {offset+5} {offset+4} {offset+1}
br i64 {offset+5} 3 0 4 0
bb 3 0
alloc ptr {offset+6} {offset+2}
add i64 {offset+7} {offset+4} {offset+2}
jmp 2 1 {offset+7}
bb 4 0
ret i64 {offset+4}
end
'''
    compile_ir(old+more_pages(8),True)
    result(42,6144)
    old=old.replace('ld u8 7 5 3','free ptr 5\nalloc ptr 7 2\nat 31 10 12\nld u8 8 5 3').replace('to_i64 u8 8 7','to_i64 u8 9 8').replace('ret i64 8','ret i64 9')
    compile_ir(old+more_pages(9))
    trap('R007 1031:10:12',6144)
    reject(unit(1,'free ptr 1\nret i64 1'),'S347')
    reject(unit(1,'imm i64 2 -1\nalloc ptr 3 2\nret i64 1'),'S347')
    compile_ir(unit(1,'imm i64 2 4294967299\nalloc ptr 3 2\nimm i64 4 4294967298\nimm u8 5 42\nst u8 3 4 5\nld u8 6 3 4\nfree ptr 3\nto_i64 u8 7 6\nret i64 7'),True)
    if not win: result(42,0)
    # Numeric and binary readers must agree on checked conversions.
    for op in ('check_u8','to_u8'):
        compile_ir(unit(1,f'at 1 18 22\n{op} i64 2 1\nto_i64 u8 3 2\nret i64 3'),True)
        for x in (MIN,-1,0,1,255,256,300,MAX):
            if op=='check_u8' and not 0<=x<=255:trap('R007 1001:18:22',x)
            else:result(x&255,x)
    reject(unit(1,'check_u8 f64 2 1\nret i64 1'),'S345')
    reject(unit(1,'check_u8 i64 2 1\nret i64 2'),'S345')
    # The checked operand does not depend on the loop index. Its trap
    # must not move to the preheader, even if the value is unused.
    compile_ir(unit(2,'''imm i64 3 0
imm i64 4 1
jmp 1 1 1
loop 1 3 1 5 i64
br i64 5 2 0 3 0
bb 2 0
at 1 5 6
check_u8 i64 6 2
sub i64 7 5 4
jmp 1 1 7
bb 3 0
ret i64 3'''),True)
    result(0,0,-1)
    result(0,10,255)
    trap('R007 1001:5:6',1,256)
    # Known 42 leaf, with no stack frame, no external assembler and no data BSS.
    leaf=unit(0,'imm i64 1 42\nret i64 1')
    compile_ir(leaf,True)
    result(42)
    leaf_pe=(w/('windows-x64'+str(serial)+'.gir.exe')).read_bytes()
    leaf_elf=(w/('linux-x64'+str(serial)+'.gir.bin')).read_bytes()
    check(len(leaf_pe)<=4096 and len(leaf_elf)<=1024,(len(leaf_pe),len(leaf_elf)))
    for image in [leaf_pe,leaf_elf]:
        check(b'\xb8\x2a\0\0\0\xe9\0\0\0\0\xc3' in image,image[-45:])
        check(b'\x48\x81\xec\x20\x04\0\0' not in image,'legacy fixed frame')
    check(b'msvcrt' not in leaf_pe.lower() and b'VirtualAlloc' not in leaf_pe, 'unused import')
    check(struct.unpack_from('<I',leaf_pe,164)[0]==0,'PE bss')
    check(struct.unpack_from('<H',leaf_elf,56)[0]==2,'ELF header')
    check(struct.unpack_from('<II',leaf_elf,64)==(1,5),'RX')
    check(struct.unpack_from('<QQ',leaf_elf,96)==(len(leaf_elf),len(leaf_elf)),'ELF bss')
    check(struct.unpack_from('<II',leaf_elf,120)==(0x6474e551,6),'stack')
    compile_ir(total)
    timed=w/'timed.exe'
    invoke('dev','build',src,'-o',timed,'--timed')
    value,ticks,freq=map(int,run(timed,'1000000').stdout.split())
    check(value==499999500000 and ticks>0 and freq>0,(value,ticks,freq))
    if win: check(run(cc,'dev','run',src,'100').stdout.strip()==b'4950','local run')
    for bad in [(),('1','2'),('+',),('123x',),('9223372036854775808',),('-9223372036854775809',)]:
        trap('R002',*bad)
    expected=set('free check_u8 imm rol ror add sub mul div rem and or xor not shl sar shr eq ne lt le gt ge to_f64 to_i64 to_u8 bits frombits alloc ld st call jmp br ret neg sqrt'.split())
    check(expected<=seen,sorted(expected-seen))
print(json.dumps(dict(passed=passed,executions=executions,programs=serial,ops=len(expected))))
