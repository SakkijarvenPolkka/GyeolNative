"""Check ordinary i64 bodies at the language, object and machine boundaries."""
import json, sys
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import cc, root, host, invoke, suffix, copy_compiler, ModuleBuilder
from exports import changed_contract, validate_elf

checks=0
def check(ok,why):
    global checks
    if not ok: raise AssertionError(why)
    checks+=1

def polynomial():
    source=(root/'examples/polynomial.gy').read_text('ascii')
    compile_one(source,'check')
    proof=compile_one(source,'proof')
    export,=proof['exports']
    spec=export['spec']
    check(export['arithmetic']=='polynomial' and spec['grid']==[2,2,2],export)
    check(spec['cases']==8 and spec['domain']=='inputRanges' and spec['evidence']=='decoded-x86-64',spec)
    body=bytes.fromhex(export['hex'])
    obj=compile_one(source,'object')
    check(obj[export['offset']:export['offset']+len(body)]==body,export)
    check(b'blend_sum' in compile_one(source,'header'),export)
    for target in ('linux-x64','windows-x64'):
        exe=compile_one(source,target=target)
        check(exe.read_bytes().count(body)==1,(export,target))
        if target==host:
            check(invoke([exe],work).stdout.strip()==b'32640',target)
    for verb in ('check','proof','header','object','build'):
        bad=source.replace('(b-a)','(b+a)')
        fail=compile_one(bad,verb,'S324')['contractFailure']
        check(fail['reason']=='spec_mismatch' and fail['inputs']==[1,0,1],fail)
        compile_one(source.replace('max_bytes: 48','max_bytes: 5'),verb,'S324')
    # A wrong implementation agrees on the first four input values.
    # The proof must derive its degree from both independent graphs.
    decl='@spec { range0:0 1000000 proof: poly result:x0 }\n'
    test=decl+'fn f(x:i64)->i64{return x+x*(x-1)*(x-2)*(x-3);}\nfn main()->i64{return f(4);}'
    error=compile_one(test,'proof','S324')['contractFailure']
    check((error['inputs'],error['expected'],error['actual'])==([4],4,28),error)
    full='@spec { range0:-9223372036854775808 9223372036854775807 proof:poly result:x0 }\n'
    ident='fn ident(x:i64)->i64 {return x;}\n'
    module=full+ident+source
    report=compile_one(module,'proof')
    check([f['spec']['grid'] for f in report['exports']]==[[2],[2,2,2]],report)
    entry=full+ident+'fn main(n:i64)->i64{return ident(n);}'
    exe=compile_one(entry)
    for i in (-2**63,-10,0,2**63-1):
        check(int(invoke([exe,str(i)],work).stdout)==i,i)
    # A physical path can wrap. A mathematical reference may never
    # overflow, even if all grid points happen to give equal words.
    for ref,body in [('add(x0,1)','x+1'),('mul(x0,x0)','x*x'),('bxor(x0,1)','x^1')]:
        bad=entry.replace('result:x0','result:'+ref).replace('return x;','return '+body+';')
        fail=compile_one(bad,'proof','S324')['contractFailure']
        check(fail['reason']=='spec_path',fail)
    too='@spec {range0:0 128 range1:0 128 range2:0 128 proof:poly result:x0}\n'
    too+='fn large(x:i64,y:i64,z:i64)->i64{let a0=x*y*z;'
    too+=''.join(f'let a{i+1}=a{i}*a{i};' for i in range(6))
    too+='return a6;}fn main()->i64{return large(0,1,2);}'
    fail=compile_one(too,'build','S324')['contractFailure']
    # This grid now fits the module's operation budget. The first
    # disagreement must surface even with 65**3 required points.
    check((fail['reason'],fail['inputs'],fail['expected'],fail['actual'])==
          ('spec_mismatch',[1,0,0],1,0),fail)
    larger=too.replace('return a6;', 'return a6*a6;')
    fail=compile_one(larger,'build','S324')['contractFailure']
    check(fail['reason']=='spec_budget' and fail['actual']==129**3 and
          65**3 < fail['limit'] < fail['actual'],fail)
    # Whole axes shorter than the degree use their entire range.
    bounded=decl.replace('0 1000000','-1 0').replace('result:x0','result:mul(x0,x0)')
    bounded+='fn short_box(x:i64)->i64{return 0-x;}fn main()->i64{return short_box(-1);}'
    check(compile_one(bounded,'proof')['exports'][0]['spec']['grid']==[2],bounded)
    equal='@spec {range0:-64 64 range1:-32 32 proof:poly result:mul(add(x0,x1),sub(x0,x1))}'
    equal+='fn diff(a:i64,b:i64)->i64{return a*a-b*b;}fn main(a:i64,b:i64)->i64{return diff(a,b);}'
    check(compile_one(equal,'proof')['exports'][0]['spec']['grid']==[3,3],equal)
    exe=compile_one(equal)
    rng=Random(310033)
    for _ in range(30):
        a=rng.randint(-64,64)
        b=rng.randint(-32,32)
        check(int(invoke([exe,str(a),str(b)],work).stdout)==(a+b)*(a-b),(a,b))
    for x,y in ((65,0),(0,-33)):
        check(invoke([exe,str(x),str(y)],work,2).stderr.startswith(b'R008 '),(x,y))
    unknown=compile_one(equal.replace('proof:poly','proof:unknown'),'check','S357')
    check('proof: auto' in unknown['hint'] and 'proof: poly' in unknown['hint'],unknown)

def affine(source):
    # The same symbol is present in all outputs. A caller is not a new export.
    compile_one(source,'check')
    proof=compile_one(source,'proof')
    obj=compile_one(source,'object')
    validate_elf(obj,proof,results={'affine':65536})
    f,=proof['exports']
    check(f['spec']['result']=='add(mul(x0,x1),x2)',f)
    body=bytes.fromhex(f['hex'])
    check(len(body)<=11 and body[-1]==195,f)
    bare=source.split('\n',1)[1]
    check(changed_contract(compile_one(bare,'object'),obj),'spec changed more than the contract field')
    poly=source.replace('result:', 'proof:poly result:')
    check(changed_contract(compile_one(poly,'object'),obj),'proof mode must change only the contract field')
    check(compile_one(bare,'proof')['exports'][0]['arithmetic']=='unverified',bare)
    check(compile_one(source.replace('let product','let unused = bias + value; let product'),'object')==obj,'dead let')
    head=compile_one(source,'header')
    check(b'int64_t' in head and b'affine' in head and b'GYEOL_DEBUG' in head,head)
    for system in ('windows-x64','linux-x64'):
        exe=compile_one(source,target=system)
        check(exe.read_bytes().count(body)==1,system)
        if system==host: check(invoke([exe],work).stdout.strip()==b'41',system)
    program=source.split('fn main')[0]+"""
fn main()->i64 {
    var count=0;
    for x in 0..32 {
        for y in 0..32 {
            for z in 0..64 {
                assert(affine(x,y,z)==x*y+z);
                count=count+1;
            }
        }
    }
    return count;
}"""
    check(invoke([compile_one(program)],work).stdout.strip()==b'65536','native sweep')
    for args in ('-1,3,5','12,32,5','12,3,64','4294967296,1,1'):
        prog=compile_one(source.replace('12, 3, 5',args))
        e=invoke([prog],work,2)
        check(e.stderr.startswith(b'R008 '),(e.stderr,args))

def hexadecimal():
    src="""@spec { range0:0 0xff range1:0 0xFF result: add(add(x0,x1),0x2a) }
@machine_contract { target:x86_64 max_bytes:0x20 }
fn plus(x:i64,y:i64)->i64 { return x+y+0x2A; }
fn main()->i64 { return plus(0xa,0xB); }"""
    decimal=src.replace('0x2a','42').replace('0x2A','42').replace('0x20','32')
    decimal=decimal.replace('0xff','255').replace('0xFF','255').replace('0xa','10').replace('0xB','11')
    for verb in ('check','proof','object','header','build'):
        output=compile_one(src,verb)
        if verb=='build':
            check(invoke([output],work).stdout.strip()==b'63',output)
        elif verb=='proof':
            record,=output['exports']
            check(record['hex']==compile_one(decimal,verb)['exports'][0]['hex'],record)
        elif verb in ('object','header'):
            check(output==compile_one(decimal,verb),verb)
        wrong=compile_one(src.replace('0x2A','0x2B'),verb,'S324')['contractFailure']
        check((wrong['reason'],wrong['inputs'],wrong['expected'],wrong['actual'])==
              ('spec_mismatch',[0,0],42,43),wrong)
        high=compile_one(src.replace('0xFF','0x100 work:6 proof:exhaustive'),verb,'S324')['contractFailure']
        check((high['reason'],high['actual'],high['limit'])==('spec_budget',65792,65536),high)

def signed():
    src=(root/'examples/signed_offset.gy').read_text('ascii')
    proof=compile_one(src,'proof')
    validate_elf(compile_one(src,'object'),proof,results={'signed_offset':65536})
    check(invoke([compile_one(src)],work).stdout.strip()==b'-73',src)
    def call(args): return compile_one(src.replace('-115, 42',args))
    for args in ('-129, 0','-128, 128','0, -129','4294967295, 1'):
        check(invoke([call(args)],work,2).stderr.startswith(b'R008 '),args)
    for args,want in [('-128, -128',-256),('127, 127',254),('-1, 1',0)]:
        check(int(invoke([call(args)],work).stdout)==want,args)
    broken=src.replace('sample + delta','sample - delta')
    failure=compile_one(broken,'proof','S324')['contractFailure']
    check(failure['inputs']==[-128,-128] and failure['expected']==-256 and failure['actual']==0,failure)
    narrow=src.replace('-128 127','-17 -12')
    proof=compile_one(narrow,'proof')
    validate_elf(compile_one(narrow,'object'),proof,results={'signed_offset':36})
    for r in ('-1 -2','128 -128'):
        error=compile_one(src.replace('-128 127',r),'proof','S353')
        check('signed i64' in error['hint'],error)
    wide=src.replace('-128 127','-32768 32767')
    check(compile_one(wide,'proof')['exports'][0]['spec']['grid']==[2,2],wide)
    compile_one(wide.replace('result:', 'proof:exhaustive result:'),'proof','S324')
    byte_leaf='@machine_contract {target:x86_64 max_bytes:8 range0:-1 0}\nfn a(x:u32,y:u32)->u32 {kernel u32 {return sub_sat(x,y);}}\n'
    compile_one(byte_leaf,'proof','S353')

def reject(source):
    entry='@machine_contract {target:x86_64 max_bytes:32}\nfn main(x:i64)->i64 {return x;}'
    site=entry.index('machine_contract')
    for verb in ('check','proof','object','header','build'):
        info=compile_one(entry,verb,'S324')
        check(info['span']==dict(start=site,end=site+len('machine_contract')),info)
    wrong=source.replace(' + bias',' - bias')
    pos=wrong.index('- bias')
    mapped='//%gy1 1\n//% '+str(pos)+' '+str(pos+1)+' 7 11 14\n'+wrong
    for verb in ('check','proof','object','header','build'):
        info=compile_one(wrong,verb,'S324')
        bad=info['contractFailure']
        check(bad['reason']=='spec_mismatch' and bad['inputs']==[0,0,1],info)
        check((bad['expected'],bad['actual'],bad['instruction'])==(1,-1,'sub r64'),bad)
        check(info['span']==dict(start=pos,end=pos+1),info)
        info=compile_one(mapped,verb,'S324')
        check(info.get('origin')==dict(file=7,start=11,end=14),info)
    for old,new,code in [
        ('range0: 0 31','','S353'),('range0: 0 31 range1: 0 31 range2: 0 63','range0: 0 65536 range1: 0 31 range2: 0 63 proof:exhaustive','S324'),
        ('x2)','x3)','S357'),(' * factor',' / factor','S350'),
        ('return product','let unused = bias / factor; return product','S350'),
        ('return product','if true { return 2; } return product','S350'),
        ('return product','return product / 0 + product','S350')]:
        compile_one(source.replace(old,new),'proof',code)
    for old,new,reason in [('range2: 0 63','range2: 0 64 work:6 proof:exhaustive','spec_budget'),
                           ('max_bytes: 32','max_bytes: 10','max_bytes'),
                           ('add(mul(x0, x1), x2)','div(x1,x0)','spec_domain')]:
        bad=compile_one(source.replace(old,new),'proof','S324')['contractFailure']
        check(bad['reason']==reason,bad)
        if reason=='spec_budget': check((bad['actual'],bad['limit'])==(66560,65536),bad)

def simple():
    # Exercise sign extension, nonzero lower bounds, a direct argument,
    # both immediate widths, unary complement and the signed reference.
    pairs=[('x','x0'),('~x','sub(sub(0,x0),1)'),('-x','sub(0,x0)'),
           ('4294967296 + x - 4294967296','x0'),('x * 0 - 7','sub(0,7)'),
           ('(x | 64) ^ 2','bxor(bor(x0,64),2)'),('x & 5','band(x0,5)'),
           ('x * 8 + 3','add(mul(x0,8),3)')]
    src=''
    for i,(expr,ref) in enumerate(pairs):
        src+='@spec {range0:7 11 result: '+ref+'}\n@machine_contract {target:x86_64 max_bytes:96}\n'
        src+=f'fn single{i}(x:i64)->i64 {{return {expr};}}\n'
    src+='fn main()->i64 { for i in 7..12 {\n'
    src+=''.join('print(single%d(i));\n'%i for i in range(len(pairs)))+'} return 0; }\n'
    proofs=compile_one(src,'proof')
    validate_elf(compile_one(src,'object'),proofs,results={f'single{i}':5 for i in range(len(pairs))})
    ran=invoke([compile_one(src)],work)
    want=[n for x in range(7,12) for n in (x,~x,-x,x,-7,(x|64)^2,x&5,x*8+3)]+[0]
    check(list(map(int,ran.stdout.split()))==want,ran.stdout)
    mixed=src.split('fn main')[0]+(root/'examples/byte_pipeline.gy').read_text('ascii')
    validate_elf(compile_one(mixed,'object'),compile_one(mixed,'proof'),
                 results={f'single{i}':5 for i in range(len(pairs))},lanes={'swap_components':('u8x4',8)})
    check(invoke([compile_one(mixed)],work).stdout.strip()==b'181','mixed exports')

def differential():
    # Python computes the oracle from values, without parsing either program.
    import operator as op
    ops=[('+','add',op.add),('-','sub',op.sub),('*','mul',op.mul),
         ('&','band',op.and_),('|','bor',op.or_),('^','bxor',op.xor)]
    rng=Random(190331)
    domain=[(i,j) for i in range(3,12) for j in range(17,25)]
    src=''
    want=[]
    for i in range(48):
        operands=[('a','x0',[a for a,b in domain]),('b','x1',[b for a,b in domain])]
        left,ref,values=rng.choice(operands)
        for step in range(4):
            k=rng.randrange(2,19)
            right,other,vs=rng.choice(operands+[(str(k),str(k),[k]*len(domain))])
            symbol,name,func=rng.choice(ops)
            if rng.getrandbits(1): left,right,ref,other,values,vs=right,left,other,ref,vs,values
            left=f'({left} {symbol} {right})'
            ref=f'{name}({ref},{other})'
            values=list(map(func,values,vs))
        want.append(values)
        src+=f'@spec {{range0:3 11 range1:17 24 result:{ref}}}\n@machine_contract {{target:x86_64 max_bytes:160}}\n'
        src+=f'fn calc{i}(a:i64,b:i64)->i64 {{return {left};}}\n'
    src+='fn main()->i64 {for a in 3..12 {for b in 17..25 {'
    src+=''.join(f'print(calc{i}(a,b));' for i in range(len(want)))+'}} return 0;}\n'
    validate_elf(compile_one(src,'object'),compile_one(src,'proof'),
                 results={f'calc{i}':len(domain) for i in range(len(want))})
    data=list(map(int,invoke([compile_one(src)],work).stdout.split()))
    expected=[x for row in zip(*want) for x in row]+[0]
    check(data==expected,[(i,a,b) for i,(a,b) in enumerate(zip(data,expected)) if a!=b][:4])
    return len(expected)-1

def translated():
    # Feed the real Gyeol-built producer. The Python driver only supplies
    # source and checks results. All tokenization and mapping run in Gyeol.
    frontend=compile_one((root/'examples/contract_compiler.gy').read_text('ascii'))
    for lf in (b'\n',b'\r\n'):
        title='\uacb0 \U0001f331'.encode()+lf
        for ref,body,oracle in [(b'x 3 * 7 +',b'7 x 3 * +',lambda x:3*x+7),
                                (b'x 255 ^',b'255 x ^',lambda x:255^x),
                                (b'9 x -',b'9 x -',lambda x:9-x)]:
            src=title+ref+lf+body+lf
            code=invoke([frontend],work,raw=src).stdout.decode('ascii')
            proof=compile_one(code,'proof')
            validate_elf(compile_one(code,'object'),proof,results={'apply':256})
            exe=compile_one(code)
            for x in (0,1,17,128,255):
                check(int(invoke([exe,str(x)],work).stdout)==oracle(x),(src,x))
        src=title+b'x 3 * 7 +'+lf+b'x 3 * 7 -'+lf
        code=invoke([frontend],work,raw=src).stdout.decode('ascii')
        op=src.index(b'-')
        for verb in ('check','proof','object','build','header'):
            err=compile_one(code,verb,'S324')
            bad=err['contractFailure']
            check(err['origin']==dict(file=1,start=op,end=op+1),err)
            check((bad['inputs'],bad['expected'],bad['actual'])==([0],7,-7),bad)
            check(code[err['span']['start']:err['span']['end']]=='-',err)
        # Bad postfix is a failure of this small example frontend. It must
        # reject the source before producing even a partial compilation unit.
        for expr in (b'+',b'256',b'x x',b'x 1 /',b'x '*129):
            bad=invoke([frontend],work,2,raw=title+b'x'+lf+expr+lf)
            check(not bad.stdout and bad.stderr.startswith(b'R008 '),bad)

def placement():
    score="""@spec { range0:0 15 range1:0 15 result:add(mul(add(x0,x1),add(x0,7)),sub(x0,x1))}
@machine_contract {target:x86_64 max_bytes:32 }
fn score(x:i64,y:i64)->i64 {
    let total=x+y;
    return total*(x+8)-total+(x-y);
}"""
    costly="""@machine_contract {target:x86_64 max_bytes:93}
fn pressure(x:i64,y:i64)->i64 {
    let a=(x+4)*(3+14);
    let b=2*(y+12)+(18-12*y);
    return (a-b)*(14*y)+18;
}"""
    checked=compile_one(score,'proof')['exports'][0]
    check(checked['arithmetic']=='exhaustive' and len(bytes.fromhex(checked['hex']))<=32,checked)
    check(compile_one(costly,'object')==compile_one(costly.replace('(3+14)','17'),'object'),'folded placement')
    bad=score.replace('x+8','x+9')
    dead=bad.replace('let total','let unused=(x+y)*(x+9)-(x+y)+(x-y); let total')
    for src in (bad,dead):
        data=compile_one(src,'proof','S324')
        check(data['contractFailure']['reason']=='spec_mismatch' and data['span']['start']>src.index('return'),data)
    check(compile_one(score.replace('max_bytes:32','max_bytes:10'),'proof','S324')['contractFailure']['reason']=='max_bytes',score)

def register_pressure():
    # Each temporary feeds both halves of the expression. All six must
    # remain live, in addition to the accumulator for the first half.
    vs=['v'+str(i) for i in range(6)]
    src='@machine_contract {target:x86_64 max_bytes:512}\nfn f(x:i64,y:i64,z:i64)->i64 {\n'
    src+=''.join(f'let {v}=x*{7*i+2}+y;\n' for i,v in enumerate(vs))
    src+='return '+'+'.join(vs)+'-'+'*'.join(vs)+';}'
    proof,=compile_one(src,'proof')['exports']
    check(proof['proof']['stackBytes']==proof['proof']['spills']==0,proof)
    check(bytes.fromhex(proof['hex']) in compile_one(src,'object'),proof)
    # An irreducible tree keeps six inputs live through a deep balanced
    # subtraction. Check all live locations after failed recovery trials.
    def tree(depth,i):
        if not depth: return f"({'abcdef'[i%6]}*{i+2})"
        return f"({tree(depth-1,i*2)}-{tree(depth-1,i*2+1)})"
    src='@machine_contract {target:x86_64 max_bytes:512}\n'
    src+='fn deep(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64)->i64 {return '+tree(8,0)+';}'
    src+="\nfn main()->i64 {return deep(1,2,3,4,5,6);}"
    info=compile_one(src,'object','S325')
    diag=info['registerPressure']
    check((diag['class'],diag['phase'],diag['available'],diag['requiredAtSite'])==
          ('gpr','leaf',13,14),diag)
    defs=diag['liveDefinitions']
    check(len(defs)==13 and all(0<=i<len(src) for i in defs),defs)
    for mode in ('proof','check','header','build'):
        retry=compile_one(src,mode,'S325')
        check(retry['span']==info['span'] and retry['registerPressure']==diag,retry)

def wide_spec():
    def fn(body,ref,limit=65535):
        return (f'@spec {{range0:0 {limit} result:{ref}}}\n'
                '@machine_contract {target:x86_64 max_bytes:96}\n'
                'fn calc(x:i64)->i64{return '+body+';}\n'
                'fn main(n:i64)->i64{return calc(n);}')
    src=fn('x*x','mul(x0,x0)')
    report=compile_one(src,'proof')
    validate_elf(compile_one(src,'object'),report,results={'calc':65536})
    prog=compile_one(src)
    for x in [0,1,46340,46341,65535]:
        check(int(invoke([prog,str(x)],work).stdout)==x*x,x)
    bad=compile_one(fn('(x*x)&2147483647','mul(x0,x0)'),'proof','S324')['contractFailure']
    check((bad['inputs'],bad['expected'],bad['actual'])==([46341],46341**2,46341**2-2**31),bad)
    # 2^63 cannot be represented in the reference. Its negative can.
    p16='add(65535,1)'
    p32=f'mul({p16},{p16})'
    lo=f'mul(mul({p32},32768),sub(0,{p16}))'
    for ref,n in [(lo,-2**63),(f'mod({lo},sub(0,1))',0),
                  (f'mul({p16},32768)',2**31),(f'mul({p32},{p16})',2**48)]:
        expr='-9223372036854775807-1' if n==-2**63 else str(n)
        sample=fn('x*0+('+expr+')',ref,1)
        code=compile_one(sample)
        check(int(invoke([code,'1'],work).stdout)==n,ref)
    for ref in [f'div({lo},sub(0,1))', f'sub({lo},1)',f'mul({p32},{p32})',
                f'mul(sub(0,1),{lo})',f'add({lo},sub(0,1))', 'mod(x0,0)', 'div(1,sub(x0,x0))']:
        # Even an enclosing expression annihilating the value cannot
        # legitimize overflow or division by zero in the reference.
        invalid=fn('x*0',f'band({ref},0)',1)
        problem=compile_one(invalid,'object','S324')['contractFailure']
        check(problem['reason']=='spec_domain',(ref,problem))
    narrow=('@spec {layout:u8 each:0}\n'
            '@machine_contract {target:x86_64 max_bytes:300 max_branches:8 require_simd:true}\n'
            'fn clear(data:*mut u8,len:usize)->i32 {kernel u8 {'
            'let p=widen(data);return pack_sat(mul_lo(p,splat(0)));}}')
    for spec in ['0','sub(x,x)','mul(x,0)']:
        check(compile_one(narrow.replace('each:0','each:'+spec),'proof')['exports'][0]['spec']['casesPerPath']==256,spec)
    problem=compile_one(narrow.replace('splat(0)','splat(1)'),'proof','S324')['contractFailure']
    check(problem['reason']=='spec_mismatch',problem)
    small=narrow.replace('layout:u8','layout:u16 budget:8').replace('kernel u8','kernel u16')
    small=small.replace('widen(data)','load(data)').replace('pack_sat(mul_lo(p,splat(0)))','mul_lo(p,splat(0))')
    check(compile_one(small,'object','S324')['contractFailure']['reason']=='spec_budget',small)


def independent_spec():
    source="""@spec {range0: -7 7 range1: -5 5 result: sub(max(x0,x1),min(x0,x1))}
fn distance(a:i64,b:i64)->i64 { let d=a-b; return max(d,-d); }
fn main(a:i64,b:i64)->i64 {return distance(a,b);}
"""
    proof=compile_one(source,'proof')
    obj=compile_one(source,'object')
    validate_elf(obj,proof,results={'distance':165})
    f,=proof['exports']
    check(not {'maxBytes','maxInstructions','maxBranches','requireSimd'}.intersection(f['proof']),f)
    limits='@machine_contract {target:x86_64 max_bytes:64 max_instructions:16}\n'
    def constrained(header):
        return source.replace('fn distance',header+'fn distance')
    compile_one(limits+source,'object','S357')
    combined=constrained(limits)
    check(changed_contract(compile_one(combined,'object'),obj),'machine limits must change only the contract field')
    check(compile_one(combined,'proof')['exports'][0]['proof']['maxInstructions']==16,combined)
    header=compile_one(source,'header')
    check(b'distance' in header and b'GYEOL_DEBUG' in header,header)
    compile_one(source,'check')
    for system in ('windows-x64','linux-x64'):
        exe=compile_one(source,target=system)
        check(exe.read_bytes().count(bytes.fromhex(f['hex']))==1,system)
        if host==system:
            for x,y in [(-7,5),(-5,-5),(0,-2),(7,-5)]:
                check(int(invoke([exe,str(x),str(y)],work).stdout)==abs(x-y),(x,y))
            for x,y in [(-8,0),(7,-6),(0,6)]:
                check(invoke([exe,str(x),str(y)],work,2).stderr.startswith(b'R008 '),(x,y))
    for verb in ('check','build','object','proof','header'):
        for code,why in [(source.replace('d=a-b','d=a+b'),'spec_mismatch'),
                        (source.replace('-7 7','-4096 4096').replace('result:', 'work:1 proof:exhaustive result:'),'spec_budget'),
                        (constrained(limits.replace('instructions:16','instructions:1')),'max_instructions')]:
            failure=compile_one(code,verb,'S324')['contractFailure']
            check(failure['reason']==why,failure)
            if why=='spec_mismatch':
                a,b=failure['inputs']
                check(failure['actual']==abs(a+b) and failure['expected']==abs(a-b),failure)
    for bad in [source.replace('range1: -5 5',''),source.replace('-7 7','7 -7'),
                source.replace('range1','range0'),constrained(limits.replace('target:', 'range1: 0 1 target:'))]:
        compile_one(bad,'proof','S353')
    # A second declaration must never inherit limits from the first.
    second='@spec { range0: -1 1 result: x0 }\nfn identity(x:i64)->i64 {return x;}\n'
    rows=compile_one(combined+second,'proof')['exports']
    check('maxBytes' in rows[0]['proof'] and 'maxBytes' not in rows[1]['proof'],rows)
    # A standalone buffer reference still has to pass the independent
    # decoder, memory-boundary checks and exhaustive arithmetic proof.
    pcm=(root/'examples/pcm_double.gy').read_text('ascii')
    simple=pcm.split('@machine_contract')[0]+'fn pcm_double'+pcm.split('fn pcm_double')[1]
    plain=compile_one(simple,'object')
    check(changed_contract(plain,compile_one(pcm,'object')),simple)
    validate_elf(plain,compile_one(simple,'proof'),pcm={'pcm_double'})
    failure=compile_one(simple.replace('mul(s,2)','mul(s,1)'),'proof','S324')['contractFailure']
    check(failure['reason']=='spec_mismatch',failure)
    compile_one(simple.replace('layout:', 'range0: 0 1 layout:'),'proof','S353')

def selections():
    source=(root/'examples/clamp_offset.gy').read_text('ascii')
    proof=compile_one(source,'proof')
    validate_elf(compile_one(source,'object'),proof,results={'clamp_offset':96})
    f,=proof['exports']
    body=bytes.fromhex(f['hex'])
    p=f['proof']
    check(p['instructions']==p['maxInstructions']==8 and p['branches']==0,p)
    check(b'4294967264u' in compile_one(source,'header'),f)
    for platform in ('linux-x64','windows-x64'):
        code=compile_one(source,target=platform)
        check(code.read_bytes().count(body)==1,platform)
        if platform!=host: continue
        for x in range(4294967264,4294967360):
            expected=min(max(x,4294967296),4294967312)
            check(int(invoke([code,str(x)],work).stdout)==expected,x)
        for x in (0,-1,4294967263,4294967360,8589934592):
            check(invoke([code,str(x)],work,2).stderr.startswith(b'R008 '),x)
    plain=source.replace('max_instructions: 8','')
    check(changed_contract(compile_one(plain,'object'),compile_one(source,'object')),'instruction budget changed code')
    for field in ['max_instructions: 8 max_instructions: 8','max_instructions: true',
                  'max_instructions: -1','max_instructions2: 7','max_instxuctions: 7']:
        compile_one(source.replace('max_instructions: 8',field),'proof','S323')
    # A shadowing declaration wins over the intrinsic, even when the
    # intrinsic would otherwise qualify for a contracted body.
    compile_one('fn min(a:i64,b:i64)->i64 { return a; }\n'+source,'proof','S350')
    for verb in ('check','build','proof','object','header'):
        compile_one(source,verb)
        bad=compile_one(source.replace('return min','return max'),verb,'S324')['contractFailure']
        check((bad['reason'],bad['inputs'],bad['expected'],bad['actual'],bad['instruction'])==
              ('spec_mismatch',[4294967264],4294967296,4294967312,'cmovl r64'),bad)
        for limit,op in [(1,'cmp r64'),(2,'cmovl r64'),(5,'cmovg r64'),(7,'ret')]:
            info=compile_one(source.replace('instructions: 8',f'instructions: {limit}'),verb,'S324')
            failure=info['contractFailure']
            at=source.index('max_instructions')
            check(info['span']==dict(start=at,end=at+len('max_instructions')),info)
            check((failure['reason'],failure['actual'],failure['limit'],failure['instruction'])==
                  ('max_instructions',8,limit,op),failure)
        huge=source.replace('4294967264 4294967359','-9223372036854775808 9223372036854775807 work:6 proof:exhaustive')
        refuse=compile_one(huge,verb,'S324')['contractFailure']
        check((refuse['reason'],refuse['limit'],refuse['actual'])==('spec_budget',65536,2**63-1),refuse)
    pcm=(root/'examples/pcm_double.gy').read_text('ascii')
    record,=compile_one(pcm,'proof')['exports']
    raw_count=record['proof']['instructions']
    for limit in [0,1,raw_count-1,raw_count]:
        src=pcm.replace('target:',f'max_instructions:{limit} target:')
        if limit<raw_count:
            err=compile_one(src,'proof','S324')['contractFailure']
            check((err['reason'],err['limit'],err['actual'])==('max_instructions',limit,raw_count),err)
        else:
            check(compile_one(src,'proof')['exports'][0]['proof']['maxInstructions']==raw_count,src)
    # Named GIR calls reuse the exact symbol and check the incoming
    # full-width word. Keep source information for an out-of-range call.
    gir=work/'caller.gir'
    gir.write_text('gir1\nfn 0 i64\nbb 0 1 1 i64\nat 23 8 19 call i64 2 clamp_offset 1 1\nret i64 2\nend\n','ascii')
    module=work/'clamp.gy'
    module.write_text(source.split('fn main')[0],'ascii')
    code=work/('caller'+suffix)
    invoke([cc,'dev','check-many',gir,module],work)
    invoke([cc,'dev','build-many','-o',code,gir,module],work)
    check(code.read_bytes().count(body)==1,gir)
    check(int(invoke([code,'4294967264'],work).stdout)==4294967296,gir)
    for x in (0,4294967360):
        problem=invoke([code,str(x)],work,2)
        check(problem.stderr.startswith(b'R008 1023:8:19'),problem.stderr)

def signed_limits():
    low,high=-(1<<63),(1<<63)-1
    def make(lo,hi,ref,body):
        domain=f'range0:{lo} {hi}'
        claim=('@spec {'+domain+' result:'+ref+'}\n') if ref else ''
        return (claim+'@machine_contract {target:x86_64 max_bytes:80'+('' if ref else ' '+domain)+'}\n'
                'fn choose(x:i64)->i64{return '+body+';}\nfn main(y:i64)->i64{return choose(y);}')
    rng=Random(163)
    bounds=[low,low+1,-(1<<32),-(1<<31)-8,-32769,65536,1<<31,1<<32,high-8]
    bounds.extend(rng.randint(low,high-8) for _ in range(13))
    for lo in bounds:
        hi=lo+8
        middle=lo+4
        ref=f'min(x0,{middle})'
        src=make(lo,hi,ref,f'min(x,{middle})')
        f,=compile_one(src,'proof')['exports']
        check(f['spec']['result']==ref and f['spec']['cases']==9,f)
        check((f['inputRanges'][0]['min'],f['inputRanges'][0]['max'])==(lo,hi),f)
        code=compile_one(src)
        for x in range(lo,hi+1):
            check(int(invoke([code,str(x)],work).stdout)==min(x,middle),x)
        for x in [lo-1,hi+1,lo+(1<<32),hi-(1<<32)]:
            if low<=x<=high:
                check(invoke([code,str(x)],work,2).stderr.startswith(b'R008 '),x)
    # The machine guard can represent the entire signed interval. A
    # structural proof carries no arithmetic claim over that interval.
    for lo,hi in [(low,high),(low,0),(low,-1),(-1,high),(low,low),(high,high)]:
        src=make(lo,hi,'','x')
        proof=compile_one(src,'proof')['exports'][0]
        check(proof['arithmetic']=='unverified',proof)
        head=compile_one(src,'header')
        check(f'{abs(lo)}u >{hi-lo}u'.encode() in head,head)
        code=compile_one(src)
        for x in (low,low+1,-1,0,1,high-1,high):
            if lo<=x<=hi: check(int(invoke([code,str(x)],work).stdout)==x,x)
            else: check(invoke([code,str(x)],work,2).stderr.startswith(b'R008 '),x)
    for n in (low,high):
        src=make(n,n,f'max(x0,{n})',f'max(x,{n})')
        validate_elf(compile_one(src,'object'),compile_one(src,'proof'),results={'choose':1})
        check(int(invoke([compile_one(src),str(n)],work).stdout)==n,n)
    broken=make(low,low,f'max(x0,{high})',f'min(x,{high})')
    err=compile_one(broken,'proof','S324')['contractFailure']
    check((err['inputs'],err['actual'],err['expected'])==([low],low,high),err)
    for s in [f'add({high},1)',f'sub({low},1)',f'div({low},-1)']:
        err=compile_one(make(0,0,s,'x'),'proof','S324')['contractFailure']
        check(err['reason']=='spec_domain',err)
    multiple=(f'@spec {{range0:{low} {high} range1:0 3 result:max(x0,x1)}}\n'
              '@machine_contract {target:x86_64 max_bytes:48}\n'
              'fn highest(x:i64,y:i64)->i64{return max(x,y);}')
    check(compile_one(multiple,'proof')['exports'][0]['arithmetic']=='bitvector',multiple)
    compile_one(multiple.replace('result:', 'proof:exhaustive result:'),'proof','S324')

def argument_order():
    # Replay of a verified expression can hide an ABI error in the exported
    # bytes. Keep a real call with @unsafe on the caller (no raw operations).
    src="""@spec {range0:-2 2 range1:-2 2 result:sub(x0,x1)}
@machine_contract {target:x86_64 max_bytes:7 max_instructions:3}
fn diff(x:i64,y:i64)->i64{return x-y;}
@unsafe fn main()->unit{for x in -2..3 {for y in -2..3 {print(diff(x,y));}}}"""
    pairs=[(x,y) for x in range(-2,3) for y in range(-2,3)]
    def replay(compiler):
        def make(verb): return compile_one(src,verb,compiler=compiler)
        make('check')
        report=make('proof')
        validate_elf(make('object'),report,results={'diff':len(pairs)})
        check(b' diff(' in make('header'),report)
        exe=make('build')
        main,fn=json.loads(invoke([compiler,'inspect',work/'unit.gy','--symbols'],work).stdout)['functions']
        check(main['machine']['ir']['inlinedCalls']==0 and main['calls'][0]['target']==fn['index'],main)
        span=fn['machine']['leaf']
        code=exe.read_bytes()[span['start']:span['end']]
        check(code.hex()==report['exports'][0]['hex'],span)
        # Non-commuting register subtraction, a move to RAX and RET.
        # Both register operations take three bytes. Check tight bounds
        # and one step below without using the reported cost as the oracle.
        check(len(code)==7 and code[-1]==0xc3,code)
        for key,cost in [('max_bytes',len(code)),('max_instructions',3)]:
            short=src.replace(f'{key}:{cost}',f'{key}:{cost-1}')
            d=compile_one(short,'object','S324',compiler=compiler)['contractFailure']
            check((d['reason'],d['actual'],d['limit'])==(key,cost,cost-1),d)
        values=list(map(int,invoke([exe],work).stdout.split()))
        check(len(values)==len(pairs),values)
        return [(x,y,x-y,v) for (x,y),v in zip(pairs,values) if x-y!=v]

    errors=replay(cc)
    check(not errors,errors)
    tree=work/'abi'
    copy_compiler(tree)
    path=tree/'src/scalar_contract.gy'
    text=path.read_bytes()
    # Swap RDI and RSI first in the encoder alone, then in both sides.
    # sc_register now delegates argument placement to sysv_arg. Exchange
    # just the first two indices here, leaving the shared helper untouched.
    args=b'return sysv_arg(r-before);'
    reversed_args=b'if r < 2 { return sysv_arg(1-r); } return sysv_arg(r-before);'
    decode=b'put(sc_slot(sysv_arg(next)),sv_node(i))'
    reversed_decode=b'put(sc_slot(sysv_arg(1-next)),sv_node(i))'
    for label,sites in [
        ('emit',(args,)),
        ('both',(decode,))]:
        for site in sites:
            check(text.count(site)==1,site)
            text=text.replace(site,reversed_args if label=='emit' else reversed_decode)
        path.write_bytes(text)
        variant=tree/(label+suffix)
        invoke([cc,'rebuild','-o',variant],tree)
        if label=='emit':
            d=compile_one(src,'proof','S324',compiler=variant)['contractFailure']
            x,y=d['inputs']
            check((d['reason'],d['expected'],d['actual'])==('spec_mismatch',x-y,y-x),d)
        else:
            errors=replay(variant)
            check(errors==[(x,y,x-y,y-x) for x,y in pairs if x!=y],errors)
    return len(errors)

def corrupt_selections():
    tree=work/'conditions'
    copy_compiler(tree)
    backend=tree/'src/loop_scalar.gy'
    original=backend.read_bytes()
    src=(root/'examples/clamp_offset.gy').read_text('ascii')
    # A reversed comparison is well-formed but computes the wrong result.
    # Stale flags, exchanged registers and a missing conditional move are
    # invalid even when the arithmetic clause is omitted.
    compare=b'_ = x64_rr(57,dst,rhs);'
    for i,(old,new) in enumerate([
            (b'if op == IR_MAX { test = IR_LT; }',b'if op == IR_MAX { test = IR_GT; }'),
            (compare,b'_ = x64_rr(57,rhs,dst);'),
            (compare,b'_ = x64_rr(1,dst,rhs);'),
            (compare,compare+b' if op == IR_MAX { return x64_rr(137,dst,rhs); }')]):
        check(original.count(old)==1,old)
        backend.write_bytes(original.replace(old,new))
        variant=tree/('condition'+str(i)+suffix)
        invoke([cc,'rebuild','-o',variant],tree)
        info=compile_one(src,'object','S324',compiler=variant)['contractFailure']
        check(info['reason']==('spec_mismatch' if i==0 else 'unexpected_instruction'),info)
        if i==0:
            check((info['inputs'],info['actual'],info['expected'])==
                  ([4294967264],4294967264,4294967296),info)
        compile_one(src.split('\n',1)[1],'proof','S324' if i else '',compiler=variant)

def corrupt(source):
    # Change emission only. The legal opcode swap must pass structural
    # verification and fail the reference. A stack write must fail both.
    tree=work/'compiler'
    copy_compiler(tree)
    pattern=b'if code >= 0 { return x64_rr(code,dst,src); }'
    path,=(p for p in (tree/'src').glob('*.gy') if pattern in p.read_bytes())
    original=path.read_bytes()
    check(original.count(pattern)==1,pattern)
    # Also corrupt the optimizer in the opposite direction. A decoder
    # that invokes its evaluator on SUB would now hide the ADD->SUB error.
    folding=tree/'src/ir_fold.gy'
    op=b'if op == IR_SUB { return x-y; }'
    text=folding.read_bytes()
    check(text.count(op)==1,op)
    folding.write_bytes(text.replace(op,op.replace(b'x-y',b'x+y')))
    for i,mutation in enumerate((b'41,dst,src',b'1,4,src')):
        path.write_bytes(original.replace(pattern,b'if op == IR_ADD { return x64_rr('+mutation+b'); }\n    '+pattern))
        variant=tree/('mutant'+str(i)+suffix)
        invoke([cc,'rebuild','-o',variant],tree)
        result=compile_one(source,'proof','S324',compiler=variant)['contractFailure']
        check(result['reason']==('unexpected_instruction' if i else 'spec_mismatch'),result)
        if not i:
            check((result['inputs'],result['expected'],result['actual'])==([0,0,1],1,-1),result)
        plain=source.split('\n',1)[1]
        compile_one(plain,'object','S324' if i else '',compiler=variant)

with TemporaryDirectory(dir=root/'build',prefix='scalar-contract-') as d:
    work=Path(d)
    compile_one=ModuleBuilder(work,check)
    src=(root/'examples/affine.gy').read_text('ascii')
    polynomial()
    independent_spec()
    selections()
    signed_limits()
    abi_mismatches=argument_order()
    corrupt_selections()
    affine(src)
    reject(src)
    hexadecimal()
    signed()
    simple()
    comparisons=differential()
    translated()
    placement()
    wide_spec()
    register_pressure()
    corrupt(src)
    print(json.dumps(dict(passed=checks,host=host,nativeCases=65536,differential=comparisons,
                          compilerMutants=8,abiMutantMismatches=abi_mismatches)))
