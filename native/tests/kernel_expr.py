"""Exercise the graph, register allocation and independently executed code."""
from pathlib import Path
from tempfile import TemporaryDirectory
from random import Random
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,suffix,invoke,dev_success
from exports import changed_contract, validate_elf

serial=0
checks=0
def check(ok,why):
    global checks
    if not ok: raise AssertionError(why)
    checks+=1

def compile_one(src,verb='proof',error='',reason=''):
    global serial
    serial+=1
    path=work/'candidate.gy'
    path.write_bytes(src.encode())
    out=work/(str(serial)+(suffix if verb=='build' else '.out'))
    msg=json.loads(invoke([cc,'dev',verb,path,'-o',out],work,int(bool(error))).stdout)
    if error:
        check(not out.exists() and msg.get('code')==error,(verb,error,msg,src[:320]))
        if reason: check(msg['contractFailure']['reason']==reason,msg)
        return msg
    check(msg==dev_success() and out.is_file(),msg)
    if verb=='proof': return json.loads(out.read_bytes())
    if verb=='build': return out
    return out.read_bytes()

source=(root/'examples/premultiply_rgba8.gy').read_text('ascii')
leaf=(root/'examples/premul_expr.gy').read_text('ascii')

def map_source(body,color='',alpha='',name='example',budget=1024):
    spec=f'@spec {{ layout: rgba8 rgb: {color} alpha: {alpha} }}\n' if color else ''
    return spec+f"""@machine_contract {{ target:x86_64 max_bytes:{budget} max_branches:8 }}
fn {name}(samples:*mut u8,size:usize)->i32 {{
    kernel u8x4 {{
        let p:u16x4 = widen(samples);
        {body}
    }}
}}
"""

def expressions():
    item=compile_one(leaf)['exports'][0]
    p=item['proof']
    check((p['bytes'],p['instructions'])==(27,7),item)
    factored=leaf[:leaf.index('        return')]+"""        let shared:u16x8 = add_wrap(mul_lo(rgba,scale),bias);
        return shr_words(add_wrap(shared,shr_words(shared,8)),8);
    }
}
"""
    for s in [factored,factored.replace(':u16x8',''),factored.replace('shared','temp_xyz'),
              factored.replace('let shared','let unused = add_sat(rgba,scale); let shared'),
              leaf.replace('mul_lo(rgba,scale)','mul_lo(scale,rgba)',1)]:
        r=compile_one(s)['exports'][0]
        check(r['proof']['bytes']==27 and r['proof']['instructions']==7,r)
        check(r['hex']==item['hex'],r)
    compile_one(factored.replace('shared:u16x8','bias:u16x8'),error='S302')
    compile_one(factored.replace('mul_lo(rgba','mul_lo(shared'),error='S303')
    compile_one(factored.replace('shared:u16x8','shared:u16x4'),error='S320')
    compile_one(factored.replace('max_bytes: 27','max_bytes: 26'),error='S324',reason='max_bytes')
    # Seven bindings alone do not require seven registers. A second use
    # of each shifted value after a separate reduction really does.
    names=['q'+str(i) for i in range(7)]
    bindings=''.join(f'let {x} = shl_words(rgba,{i});' for i,x in enumerate(names))
    expr=names[0]
    for name in names[1:]: expr=f'add_wrap({expr},{name})'
    pressure=leaf[:leaf.index('        return')].replace('max_bytes: 27','max_bytes: 512')+bindings+'return '+expr+'; } }'
    check(compile_one(pressure)['exports'][0]['proof']['spills']==0,pressure)
    second=names[-1]
    for name in reversed(names[:-1]): second=f'sub_sat({second},{name})'
    pressure=pressure.replace('return '+expr+';',f'return sub_wrap({expr},{second});')
    report=compile_one(pressure,error='S325')['registerPressure']
    check(report['phase']=='leaf' and report['pinnedMask']==0 and
          len(report['liveDefinitions'])==report['available']==6 and report['requiredAtSite']==7,report)
    deep='shl_words('*34+'rgba'+',1)'*34
    bad=leaf[:leaf.index('        return')]+'return '+deep+'; } }'
    check('registerPressure' not in compile_one(bad,error='S402'),bad)

def maps():
    report=compile_one(source)
    entry=report['exports'][0]
    proof=entry['proof']
    data=compile_one(source,'object')
    validate_elf(data,report,{'premultiply_rgba8'})
    check(proof['bytes']<=263 and proof['loops']==2 and proof['vectorLoops']==1,proof)
    check(entry['spec']['inputMasks']['4']==[9,10,12,8],entry)
    wide,tail=proof['loopBodies']
    check(wide['stride']==16 and wide['instructions']<=19 and wide['bytes']<=80,proof)
    check(tail['stride']==4 and tail['instructions']<=10 and tail['bytes']<=41,proof)
    check(max(int(x).bit_length() for x in entry['spec']['inputMasks']['16'])==16,entry)
    check(entry['spec']['inputMasks']['16']==[(1<<i)|(1<<(i|3)) for i in range(16)],entry)
    plain='\n'.join(line for line in source.splitlines() if not line.startswith('@spec'))+'\n'
    check(changed_contract(compile_one(plain,'object'),data),entry)
    check(compile_one(plain)['exports'][0]['arithmetic']=='unverified',entry)
    # Changed names, a dead definition, inlining and CSE must not change .text.
    for s in [source.replace('premultiply_rgba8','other_name').replace('data','raw'),
              source.replace(':u16x4',''),
              source.replace('let a:u16x4','let ignored = splat(37); let a:u16x4'),
              source.replace('mul_lo(p,scale)','mul_lo(widen(data),scale)'),
              source.replace('mul_lo(p,scale)','mul_lo(scale,p)')]:
        other=compile_one(s)['exports'][0]
        check(other['proof']['bytes']<=263 and other['spec']==entry['spec'],other)
        if 'mul_lo(scale,p)' not in s: check(other['hex']==entry['hex'],other)
    for verb in ['header','object','proof']:
        # A different power of two changes the multiplication, well
        # inside the same byte budget. The arithmetic check must catch it.
        d=compile_one(source.replace('splat(257)','splat(256)'),verb,'S324','spec_mismatch')
        compile_one(source.replace('max_bytes: 263','max_bytes: 288').replace('splat(128)','splat(129)'),
                    verb,'S324','spec_mismatch')
        e=d['contractFailure']
        check(e['expected']==(e['c']*e['a']+127)//255!=e['actual'],e)
        check(d['span']['start']==source.index('return pack_sat'),d)
        compile_one(source.replace('3,3,3,3','3,2,3,3'),verb,'S324','spec_dependency')
        d=compile_one(source.replace('max_bytes: 263',f"max_bytes: {proof['bytes']-1}"),verb,'S324','max_bytes')
        check(d['contractFailure']['actual']==proof['bytes'],d)
    for old,new,code in [('widen(data)','widen(byte_len)','S354'),('widen(data)','widen(unknown)','S354'),
                         ('p:u16x4','p:u16x8','S358'),('a:u16x4','p:u16x4','S302'),
                         ('a:u16x4','data:u16x4','S302'),('widen(data)','later','S303'),
                         ('3,3,3,3','3,3,3,4','S358'),('lane(3,','lane(7,','S358'),
                         ('splat(128)','splat(65536)','S358'),('pack_sat','pack','S358'),
                         ('splat(128)','unlisted(128)','S306')]:
        compile_one(source.replace(old,new),error=code)
    compile_one(map_source('return pack_sat(splat(31));'),error='S358')
    compile_one(map_source('return pack_sat(add_wrap(p,splat(3)));'),'proof')
    aliases=''.join(f'let x{i} = p;' for i in range(127))
    compile_one(map_source(aliases+'return pack_sat(x126);'))
    wide=aliases+'let more = p; return pack_sat(more);'
    compile_one(map_source(wide,'c','a'))
    compile_one(map_source(wide,'add(c,1)','a'),error='S324',reason='spec_mismatch')
    compile_one(map_source(aliases+'let x126 = p; return pack_sat(x126);'),error='S302')
    chain='let v0 = p;'+''.join(f'let v{i+1} = add_wrap(add_wrap(add_wrap(add_wrap(add_wrap(v{i},p),p),p),p),p);' for i in range(110))
    compile_one(map_source(chain+'return pack_sat(v110);'),error='S359')
    cases=[
        ('p','c','a'),
        ('add_wrap(p,p)','min(mul(c,2),255)','min(mul(a,2),255)'),
        ('sub_sat(splat(255),p)','sub(255,c)','sub(255,a)'),
        ('shr_words(add_wrap(mul_lo(p,splat(3)),splat(2)),2)','div(add(mul(c,3),2),4)','div(add(mul(a,3),2),4)'),
        ('or_bits(p,lane(3,255))','c','255'),
        ('and_bits(p,lane(3,255))','0','a'),
        ('xor_bits(p,p)','0','0'),
        ('shl_words(p,16)','0','0'),
        ('sar_words(or_bits(p,splat(32768)),15)','0','0'),
        ('mul_hi(p,splat(32768))','div(c,2)','div(a,2)'),
    ]
    for expr,c,a in cases:
        other=compile_one(map_source(f'return pack_sat({expr});',c,a))['exports'][0]
        check(other['arithmetic']=='exhaustive' and other['spec']['rgb']==c,(expr,other))
    for lane in range(4):
        slots=[0,1,2,3]
        slots[lane]=(lane+1)%4
        move='shuffle(p,'+','.join(map(str,slots))+')'
        d=compile_one(map_source('return pack_sat('+move+');','c','a'),error='S324')
        # RGB may read its own alpha, but an identity specification should still fail.
        check(d['contractFailure']['reason'] in ('spec_dependency','spec_mismatch'),d)
    return proof

def execute_leaves():
    # Generate ordinary programs. Their PE/ELF output executes on the host.
    # Equations below use scalar Python integers as an independent oracle.
    rng=Random(0x18c5e)
    cases=0
    for trial in range(28):
        inputs=[[rng.randrange(65536) for _ in range(8)] for j in range(3)]
        a,b,c=inputs
        sh=rng.choice([0,1,3,8,15,16,17,31,255])
        op,calc=rng.choice([
            ('add_wrap',lambda x,y:(x+y)&65535),('sub_wrap',lambda x,y:(x-y)&65535),
            ('add_sat',lambda x,y:min(65535,x+y)),('sub_sat',lambda x,y:max(0,x-y)),
            ('mul_lo',lambda x,y:x*y&65535),('eq_words',lambda x,y:65535 if x==y else 0),
            ('and_bits',lambda x,y:x&y),('or_bits',lambda x,y:x|y),('xor_bits',lambda x,y:x^y)])
        shift,apply=rng.choice([
            ('shl_words',lambda v:v<<sh&65535),('shr_words',lambda v:v>>sh),
            ('sar_words',lambda v:((v if v<32768 else v-65536)>>sh)&65535)])
        expected=[]
        for x,y,z in zip(a,b,c):
            t=calc(x,y)
            expected.append((calc(t,z)-apply(t))&65535)
        program=f"""fn operate(a:[i64;8],b:[i64;8],c:[i64;8])->[i64;8] {{
    kernel u16x8 {{
        let t:u16x8 = {op}(a,b);
        let u = {op}(t,c);
        return sub_wrap(u,{shift}({op}(a,b),{sh}));
    }}
}}
fn main()->unit {{
    let v:[i64;8] = operate({a},{b},{c});
    for i in 0..8 {{ print(v[i]); }}
}}
"""
        exe=compile_one(program,'build')
        got=list(map(int,invoke([exe],work).stdout.split()))
        check(got==expected,(program,got,expected))
        cases+=len(got)
    return cases

if __name__=='__main__':
    with TemporaryDirectory(dir=root/'build',prefix='kernel-expr-') as temp:
        work=Path(temp)
        expressions()
        proof=maps()
        lanes=execute_leaves()
        print(json.dumps(dict(passed=checks,executedLanes=lanes,rgbaBytes=proof['bytes'],spills=proof['spills'])))
