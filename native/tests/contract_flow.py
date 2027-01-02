"""A contract must survive every supported invocation and equivalent spelling."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke,dev_success

checks=0
def check(ok,why):
    global checks
    if not ok: raise AssertionError(why)
    checks+=1

def commands():
    info=invoke([cc,'context','--budget','2000'],work).stdout
    for word in (b'@spec { range0:',b'result: add(',b'@machine_contract',b'contractFailure',b'check --export',b'proof FILE'):
        check(word in info,info[:500])
    for name in ('pcm_double','premultiply_rgba8','premultiply_rgba8_asm','premul_expr'):
        path=root/'examples'/(name+'.gy')
        for args in ([path,'--json'],['--export',path],['--export',path,'--json'],
                     [path,'--export','--json'],[path,'--json','--export']):
            got=json.loads(invoke([cc,'dev','check',*args],work).stdout)
            check(got==dev_success() and not list(work.iterdir()),(args,got))
    unit=work/'check.gy'
    unit.write_text('fn main()->i64 { return 0; }',encoding='ascii')
    check(json.loads(invoke([cc,'dev','check','--export',unit],work,1).stdout)['code']=='S350','no exports')
    example=root/'examples'/'pcm_double.gy'
    check(json.loads(invoke([cc,'dev','build',example,'-o','bad'+suffix],work,1).stdout)['code']=='S308','no entry')
    bad=example.read_text('utf8').replace('add_sat(','add_wrap(')
    unit.write_bytes(bad.encode())
    for args in (['check',unit],['check','--export',unit],['proof',unit,'-o','unexpected'],
                 ['object',unit,'-o','unexpected'],['header',unit,'-o','unexpected']):
        result=json.loads(invoke([cc,'dev',*args],work,1).stdout)
        check(result['code']=='S324' and result['contractFailure']['actual']==-32768,result)
    check(list(work.iterdir())==[unit],'check or a rejected artifact wrote a file')

def stable_order():
    # A shared expression must never inherit its scheduling from a dead use.
    def body(left,right,dead):
        return f"""@spec {{ layout:u8x4 each:min(255,add(x,52)) }}
@machine_contract {{ target:x86_64 max_bytes:320 max_branches:8 require_simd:true }}
fn lift(data:*mut u8,n:usize)->i32 {{
    kernel u8x4 {{
        let p=widen(data);
        let low=sub_wrap(splat(176),p);
        let high=mul_lo(p,splat(2));
        {dead}
        return pack_sat(sub_sat(add_wrap({left},{right}),splat(124)));
    }}
}}
"""
    def read(source):
        path=work/'order.gy'
        path.write_bytes(source.encode())
        target=work/'proof.json'
        invoke([cc,'dev','proof',path,'-o',target],work)
        result=json.loads(target.read_bytes())['exports'][0]
        target.unlink()
        check(result['proof']['spills']==0,result)
        return result
    ref=read(body('low','high',''))
    for a,b in [('low','high'),('high','low')]:
        for dead in ('','let unused=add_wrap(high,low);','let unused=add_wrap(low,high);'):
            current=read(body(a,b,dead))
            check(ref['hex']==current['hex'] and current['arithmetic']=='exhaustive',current)
    # Leaf arguments arrive live even when a subtree first uses them late.
    start="""@machine_contract { target:x86_64 max_bytes:128 require_simd:true }
fn join(a:u16x8,b:u16x8,c:u16x8,d:u16x8)->u16x8 {
    kernel u16x8 {
        let m=mul_lo(a,b); let n=mul_lo(c,d);
        let p=add_wrap(add_wrap(add_sat(m,n),m),n);
        let q=add_wrap(add_wrap(a,c),add_wrap(b,d));
"""
    leaf=[read(start+'return add_wrap('+order+'); } }') for order in ('p,q','q,p')]
    check(leaf[0]['hex']==leaf[1]['hex'],leaf)

def manual():
    def proof(text):
        src=work/'sample.gy'
        src.write_bytes(text.encode())
        out=work/'test.json'
        invoke([cc,'dev','proof',src,'-o',out],work)
        record=json.loads(out.read_bytes())['exports'][0]
        out.unlink()
        check(record['arithmetic']=='exhaustive',record)
    for reg in ('xmm3','eax'):
        proof(f"""@spec {{ layout:i16 each:x }}
@machine_contract {{ target:x86_64 max_bytes:256 max_branches:8 }}
fn pcm(p:*mut u8,n:usize)->i32 {{ asm bytes {{
    loop 16 {{ld v128 xmm2,p,0;st v128 p,0,xmm2;}}
    loop 2 {{ld u16 {reg},p,0;st u16 p,0,{reg};}}
    ret;
}} }}
""")
    for after in (False,True):
        init='pcmpeqw xmm3,xmm3;'
        def block(w,ty):
            load=f'ld {ty} xmm2,p,0;'
            return f'loop {w} {{'+(load+init if after else init+load)+f'pxor xmm2,xmm3;st {ty} p,0,xmm2;}}'
        proof('@spec { layout:u8x4 each:sub(255,x) }\n'
              '@machine_contract { target:x86_64 max_bytes:224 max_branches:8 require_simd:true }\n'
              'fn invert(p:*mut u8,n:usize)->i32 { asm bytes {'+block(16,'v128')+block(4,'u32')+'ret; } }')

def sweep_witness():
    pattern = """@spec { layout:u8x4 budget:24 lanes:[sub(x0,DIFF),x1,x2,x3] }
@machine_contract { target:x86_64 max_bytes:400 max_branches:8 require_simd:true }
fn unchanged(buf:*mut u8, n:usize)->i32 {
    kernel u8x4 {
        let p=widen(buf);
        return pack_sat(mul_lo(p,splat(1)));
    }
}
"""
    # A single input tuple differs. The functions choose different fast
    # coordinates but return witnesses in original reference order.
    for b,term in [(255,'mul(mul(x0,x1),x2)'), (0,'mul(mul(x0,x2),sub(255,x1))')]:
        src=work/'wrong.gy'
        delta='div('+term+',mul(65025,255))'
        src.write_bytes(pattern.replace('DIFF',delta).encode())
        out=work/'bad.o'
        failure=json.loads(invoke([cc,'dev','object',src,'-o',out],work,1).stdout)
        fact=failure['contractFailure']
        check(failure['code']=='S324' and fact['reason']=='spec_mismatch',failure)
        check(fact['inputs']==[255,b,255] and fact['laneMask']==7,failure)
        check(fact['actual']==255 and fact['expected']==254 and not out.exists(),failure)

def packed_allowance():
    src=work/'packed.gy'
    proof=work/'packed.json'
    def trial(shape,cap,claim,reason=None):
        body=('let p=widen(data);return pack_sat(mul_lo(p,splat(1)));' if shape=='u8x4'
              else 'let p=load(data);return mul_lo(p,splat(1));')
        src.write_text(f'@spec {{layout:{shape} budget:{cap} lanes:[{claim}]}}\n'
                       '@machine_contract {target:x86_64 max_bytes:400 max_branches:8 require_simd:true}\n'
                       f'fn identity(data:*mut u8,n:usize)->i32 {{kernel {shape} {{{body}}}}}',encoding='ascii')
        proof.unlink(missing_ok=True)
        result=json.loads(invoke([cc,'dev','proof',src,'-o',proof],work,int(reason is not None)).stdout)
        check(result['ok']==(reason is None) and proof.exists()==result['ok'],result)
        if reason is None: return json.loads(proof.read_bytes())['exports'][0]['spec']
        failure=result['contractFailure']
        check(failure['reason']==reason,failure)
        return failure
    for shape,lanes,width in [('u8x4','x0,x1,x2,x3',8),('u16x2','x0,x1',16),('i16x2','x0,x1',16)]:
        check(trial(shape,width+1,lanes)['casesPerPath']==1<<width,shape)
        trial(shape,width-1,lanes,'spec_budget')
        wrong='add(x0,add(1,add(x1,add(x2,x3)))),x1,x2,x3' if width==8 else 'add(x0,x1),x1'
        trial(shape,31,wrong,'spec_budget')
        trial(shape,'32 work:1',wrong,'spec_budget')
        # The source has enough work to reach a concrete counterexample.
        # No complete two-word or four-byte sweep is required on failure.
        failure=trial(shape,f'32 work:{1<<22}',wrong,'spec_mismatch')
        check(failure['inputs']==([0]*4 if width==8 else [0,1]),failure)

def brightness():
    # Every compiled function exercises a full vector and a four-byte tail.
    # Each byte visits all 256 inputs. The caller checks its own byte buffer.
    recipes=('sub_wrap(splat(K),lane(3,K))','shuffle(lane(3,K),3,3,3,0)',
             'mul_lo(sub_wrap(splat(1),lane(3,1)),splat(K))')
    funcs=[]
    for i,expr in enumerate(recipes):
        for k in range(1,256):
            name=f'bright_{i}_{k}'
            src=f"""@spec {{ layout: rgba8 rgb: min(255,add(c,{k})) alpha: a }}
@machine_contract {{ target:x86_64 max_bytes:1024 max_branches:8 require_simd:true }}
fn {name}(data:*mut u8,n:usize)->i32 {{
    kernel u8x4 {{
        let p = widen(data);
        let bias = {expr.replace("K",str(k))};
        return pack_sat(add_wrap(p,bias));
    }}
}}
"""
            funcs.append((name,k,src))
    for i in range(0,len(funcs),15):
        group=funcs[i:i+15]
        source=''.join(f[2] for f in group)+"""
fn prepare(p:[]mut u8,x:i64)->unit {
    for i in 0..20 { p[i]=(x+i*47)%256; }
}
fn verify(p:[]u8,x:i64,k:i64)->unit {
    for i in 0..20 {
        var v=(x+i*47)%256;
        if i%4 != 3 { v=v+k; if v>255 { v=255; } }
        assert(p[i]==v);
    }
}
fn main()->i64 {
    let p=bytes(20);
    for x in 0..256 {
"""
        for name,k,_ in group:
            source+=f'prepare(p,x); assert({name}(p,20)==0); verify(p,x,{k});\n'
        src=work/'bright.gy'
        src.write_text(source+'} return 0; }\n',encoding='ascii')
        exe=work/(f'b{i}'+suffix)
        status=json.loads(invoke([cc,'dev','build',src,'-o',exe],work).stdout)
        check(status==dev_success(),(i,status))
        check(invoke([exe],work).stdout.strip()==b'0',i)
    return len(funcs)

with TemporaryDirectory(dir=root/'build',prefix='contract-flow-') as tmp:
    work=Path(tmp)
    commands()
    stable_order()
    manual()
    sweep_witness()
    packed_allowance()
    n=brightness()
    print(json.dumps(dict(passed=checks,programs=n,checkedBytes=n*20*256,host=host)))
