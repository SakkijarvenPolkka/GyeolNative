"""A/B/C the native compiler on signed bounds, aliases and machine kernels."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys, json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root, profiles, variants, host, suffix, invoke, inspect_loop, dev_success
count=0
ops=bytes.fromhex('660fd9c1660fd9c2')
modes=['kernel u16x8{return sub_sat(sub_sat(a,b),c);}',
       'asm u16x8 {psubusw xmm0,xmm1; psubusw xmm0,xmm2; ret;}',
       'machine x86_64 {66 0F D9 C1 66 0F D9 C2 C3}']
a=[-1,0,1,65538,65535,9223372036854775807,-9223372036854775808,9081]
b=[1,0,-4,1,3,5,1,0]
c=[0,1,0,0,1,2,0,1]
def signed(n): return (n+2**63)%2**64-2**63
def pack(v):
    return [signed(sum((v[i+j]&65535)<<(16*j) for j in range(4))) for i in (0,4)]
def expected(n,packed=False):
    x=a
    if n>0: x=[max(0,(v&65535)-n*((d&65535)+(s&65535))) for v,d,s in zip(a,b,c)]
    return (pack(x)+pack(a) if packed else x+a)
def source(mode=0,packed=False,body=None,extra='',kernel=None):
    length=2 if packed else 8
    ty='[i64;%d]'%length
    val=pack if packed else list
    if body is None: body='for k in 0..n { x=f(x,y,z); }'
    return f"""fn f(a:{ty},b:{ty},c:{ty})->{ty}{{ {kernel or modes[mode]} }}
fn main(n:i64)->unit{{
 var x:{ty}={val(a)};
 let y:{ty}={val(b)};
 let z:{ty}={val(c)};
 let old:{ty}=x;
 {extra}
 {body}
 for j in 0..{length} {{print(x[j]);}}
 for copy_index in 0..{length} {{print(old[copy_index]);}}
}}"""
def build(text,tag,system=None):
    global count
    src=work/'in.gy'; src.write_bytes(text.encode())
    out=work/(str(count)+suffix)
    args=[tools[tag],'dev','build',src,'-o',out]
    if system: args+=['--target',system]
    assert json.loads(invoke(args,work).stdout)==dev_success()
    count+=1
    return out
def result(out,n):
    global count
    actual=list(map(int,invoke([out,str(n)],work).stdout.split()))
    count+=1
    return actual
def compare(text,sizes,want=None):
    files=[build(text,t) for t in profiles]
    for n in sizes:
        readings=[result(f,n) for f in files]
        assert readings[0]==readings[1]==readings[2],(n,readings,text)
        if want: assert readings[0]==want(n),(n,readings[0],want(n),text)
    return files
with TemporaryDirectory(prefix='xmm-',dir=root/'build') as tmp:
    work=Path(tmp)
    tools=variants(work)
    report={}
    for packed in (True,False):
        text=source(packed=packed)
        files=compare(text,[-1,0,1,2,4001],lambda n:expected(n,packed))
        remote='linux-x64' if host=='windows-x64' else 'windows-x64'
        for system,apps in [(host,files),(remote,[build(text,t,remote) for t in profiles])]:
            stats={key:inspect_loop(path,ops) for key,path in zip(profiles,apps)}
            report[system+('-2' if packed else '-8')]=stats
            assert [s['calls'] for s in stats.values()]==[1,0,0],stats
            assert [s['mainOps'] for s in stats.values()]==[0,1,1],stats
            assert stats['resident']['loopHex'].startswith(ops.hex())
            assert stats['resident']['loopBytes']<=24<stats['inline']['loopBytes']
            assert all(s['leafBytes']==9 for s in stats.values())
    for form in (1,2):
        out=build(source(form),'resident')
        assert result(out,9)==expected(9)
        assert inspect_loop(out,ops)['loopBytes']<=24
    for step in ('i=1+i;', 'i=i+1;'):
        out=build(source(body='var i:i64=0; while i<n {x=f(x,y,z);'+step+'} assert(i==max(0,n));'),'resident')
        for n in (-3,0,10): assert result(out,n)==expected(n)
    # Limit is spilled. Zero-trip and signed-overflow limits are explicit.
    out=build(source(extra='let d:i64=n;let e:i64=d;let g:i64=e;',
                     body='for i in n..9223372036854775807 {x=f(x,y,z);}'),'resident')
    for n in (0,1,8): assert result(out,2**63-1-n)==expected(n)
    for body in ['for i in 0..n {x=f(x,x,z);}', 'for i in 0..n {x=f(y,x,z);}',
                 'for i in 0..n {x=f(x,y,z); if i==2 {break;} }',
                 'for i in 0..n {x=f(x,f(y,z,x),z);}',
                 'for i in 0..n {x=f(x,y,z); x=array_replace(x,0,i);}',
                 'for i in 0..n {x=f(x,y,z); print(x[3]);}']:
        compare(source(body=body),[4])
    # Writes to another argument register forbid keeping that argument live.
    compare(source(kernel='asm u16x8 {paddw xmm1,xmm2;psubusw xmm0,xmm1;ret;}'),[4])
    compare(source(kernel='kernel u16x8 {return add_sat(sub_sat(a,b),sub_sat(a,c));}'),[4])
    compare(source(body='var i:i64=0;while i<n {x=f(x,y,z); i=i+2;}'),[5])
    # A guarded frame may call the workspace service on entry. Exercise
    # each wrapper with both lane layouts and an independent value oracle.
    for form in range(len(modes)):
        for packed in (False,True):
            text=source(form,packed,extra='let marker:i64=recursive(512);')+(
                'fn recursive(t:i64)->i64 {if t==0{return 0;}return recursive(t-1);}')
            compare(text,[0,1,5],lambda n:expected(n,packed))
    # No partially written result or duplicated side effects on argument traps.
    code=source(body='x=f(side(x,1),side(y,2),side(z,3));')+"""
fn side(t:[i64;8],i:i64)->[i64;8]{print(i);assert(i!=2);return t;}"""
    for tag in profiles:
        out=build(code,tag)
        r=invoke([out,'1'],work,code=2)
        assert r.stdout.split()==[b'1',b'2'] and r.stderr.startswith(b'R008 '),(r.stdout,r.stderr)
        count+=1
    print(json.dumps(dict(passed=count,host=host,profiles=profiles,code=report)))
