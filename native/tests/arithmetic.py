"""Strict arithmetic export checks. No external assembler, solver or C toolchain."""
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import copy_compiler,cc,root,suffix,invoke,dev_success
from exports import changed_contract, validate_elf

count=0
serial=0
source=(root/'examples/premultiply_rgba8_asm.gy').read_text('ascii')
rule=next(line for line in source.splitlines() if line.startswith('@spec'))
plain=source.replace(rule,'')
rgb='div(add(mul(c,a),127),255)'
def check(value,detail=''):
    global count
    if not value: raise AssertionError(detail)
    count+=1

def compile_one(text,verb='proof',error='',reason='',compiler=cc):
    global serial
    serial+=1
    src=work/'input.gy'
    src.write_bytes(text.encode())
    out=work/('item-%d'%serial)
    p=invoke([compiler,'dev',verb,src,'-o',out],work,int(bool(error)))
    msg=json.loads(p.stdout)
    if error:
        check(msg.get('code')==error and not out.exists(),(verb,error,msg,text[:200]))
        span=msg['span']
        check(0<=span['start']<=span['end']<=len(text.encode()),span)
        if reason:check(msg['contractFailure']['reason']==reason,msg)
        return msg
    check(msg==dev_success() and out.is_file(),(msg,text[:200]))
    if verb=='proof':return json.loads(out.read_bytes())
    return out.read_bytes()

def kernel(color,alpha,main='',tail=None,init='',name='change'):
    if tail is None:tail=main
    return f"""@spec {{ layout: rgba8 rgb: {color} alpha: {alpha} }}
@machine_contract {{ target:x86_64 max_bytes:2048 max_branches:8 }}
fn {name}(ptr:*mut u8,n:usize)->i32 {{
    asm bytes {{
        {init}
        loop 16 {{ ld v128 xmm0, ptr, 0; {main} st v128 ptr, 0, xmm0; }}
        loop 4 {{ ld u32 xmm0, ptr, 0; {tail} st u32 ptr, 0, xmm0; }}
        ret;
    }}
}}
"""

def positive():
    control=compile_one(plain)['exports'][0]
    check(control['arithmetic']=='unverified' and 'spec' not in control,control)
    proof=compile_one(source)
    item=proof['exports'][0]
    obj=compile_one(source,'object')
    validate_elf(obj,proof,{'premultiply_rgba8'})
    check(changed_contract(obj,compile_one(plain,'object')))
    check(changed_contract(compile_one(plain,'header'),compile_one(source,'header')))
    check(item['proof']==control['proof'] and item['hex']==control['hex'])
    check(item['spec']['rgb']==rgb and item['spec']['alpha']=='a')
    for width in [16,4]:
        check(item['spec']['inputMasks'][str(width)]==[(1<<i)|(1<<(i|3)) for i in range(width)])
    check(sha256(obj).hexdigest()=='1347d01609c671bb8c39bd57d3beed8b105246cb8dcdd10ac029e18814b2a7b0')
    check(compile_one(source.replace('fn premultiply_rgba8','fn another_name'))['exports'][0]['spec']==item['spec'])
    # Alternate formulas and alternative register assignments prevent
    # recognizing this one function or accepting a particular sample hash.
    ones='init { pcmpeqw xmm2, xmm2; }'
    cases=[
        kernel('c','a'),
        kernel('min(c,255)','max(a,0)','movdqa xmm0, xmm0;'),
        kernel('sub(255,c)','sub(255,a)','pxor xmm0, xmm2;',init=ones),
        kernel('min(mul(2,c),255)','min(mul(a,2),255)','paddusb xmm0, xmm0;'),
        kernel('div(add(c,256),2)','div(add(a,256),2)','pavgb xmm0, xmm2;',init=ones),
        kernel('0','0','psubusb xmm0, xmm0;'),
        kernel('0','0','psrlq xmm0, 64;'),
        kernel('0','0','psllw xmm0, 255;'),
        kernel('0','0','pxor xmm0, xmm0;'),
        kernel('255','255','pcmpeqw xmm0, xmm0; psraw xmm0, 255;'),
        kernel('c','a','psrlw xmm0, 0;'),
        kernel('c','a','psllq xmm0, 0;'),
        kernel('c','a','movdqa xmm0, xmm0;'*129),
    ]
    for s in cases:
        entry=compile_one(s)['exports'][0]
        check(entry['arithmetic']=='exhaustive' and entry['spec']['casesPerPath']==65536,s)
    mixed=cases[2]+plain+cases[0].replace('fn change','fn pass_through')
    m=compile_one(mixed)['exports']
    check([x['arithmetic'] for x in m]==['exhaustive','unverified','exhaustive'],m)
    check(m[0]['spec']['rgb']=='sub(255,c)' and m[2]['spec']['rgb']=='c',m)

def paged_formulas():
    # More than 65535 syntax tokens, with the innermost operand still
    # pending after crossing multiple operand, term and node pages.
    depth=13200
    expr='add(0,'*depth+'x'+')'*depth
    text=kernel('c','a').replace('layout: rgba8 rgb: c alpha: a','layout: u8x4 each: '+expr)
    packed=compile_one(text)['exports'][0]['spec']
    check(packed['lanes']==[expr]*4 and packed['inputLaneMasks']==[1,2,4,8])
    check(packed['casesPerPath']==256)
    wrong=text.replace(expr,expr.replace('x','min(x,254)'))
    d=compile_one(wrong,error='S324',reason='spec_mismatch')['contractFailure']
    check((d['actual'],d['expected'])==(255,254),d)
    # Reject the same expression if its live graph exceeds the requested work.
    compile_one(text.replace('each:', 'work:1 each:'),error='S324',reason='spec_budget')
    # An independent field must not overwrite its neighbour.
    lanes=[expr.replace('x','x0'),'x1','x2','x3']
    explicit=text.replace('each: '+expr,'lanes:['+','.join(lanes)+']')
    check(compile_one(explicit)['exports'][0]['spec']['lanes']==lanes)

    # Each identity average creates a distinct physical node per byte.
    # Carry all 16 dependency bits through the inline-to-paged boundary.
    body='pavgb xmm0, xmm0;'*300
    physical=kernel('c','a',body,tail='').replace('layout: rgba8 rgb: c alpha: a','layout: u8x4 each: x')
    proof=compile_one(physical)['exports'][0]['spec']
    check(proof['inputMasks']['16']==[1<<i for i in range(16)])
    bad=physical.replace(body,body+'paddusb xmm0, xmm0;')
    d=compile_one(bad,error='S324',reason='spec_mismatch')['contractFailure']
    check((d['pathBytes'],d['actual'],d['expected'])==(16,2,1),d)
    # Move byte 15 to byte 0 after the spill. Its dependency occupies
    # the sign bit and must survive without sign extension or aliasing.
    cross=physical.replace(body,body+'psrlq xmm0, 56; punpckhbw xmm0, xmm0;')
    d=compile_one(cross,error='S324',reason='spec_dependency')['contractFailure']
    check((d['outputByte'],d['inputMask'],d['allowedMask'])==(0,1<<15,1),d)

def negative():
    for bad in ('layout: rgba8 rgb: c alpha: c','layout: rgba8 rgb: c alpha: scale',
                'layout: unknown rgb: c alpha: a','layout: rgba8 rgb: div(c,2,3) alpha: a',
                'layout: rgba8 rgb: 65536 alpha: a','layout: rgba8 alpha: a',
                'layout: rgba8 rgb: c alpha: a extra: 5','layout: rgba8 rgb: sqrt(c) alpha: a',
                'layout: rgba8 rgb: '+'add(0,'*13+'c'+')'*12+' alpha: a'):
        compile_one(source.replace(rule,'@spec { '+bad+' }'),error='S357')
    compile_one(source.replace('fn premultiply',rule+'\nfn premultiply'),error='S357')
    leaf=(root/'examples/premul.gy').read_text('ascii')
    compile_one(rule+'\n'+leaf,error='S357')
    for expr in ['div(c,0)','sub(0,1)','mul(65535,65535)','256']:
        diag=compile_one(kernel(expr,'a'),error='S324',reason='spec_domain')
        check(diag['contractFailure']['c']==0 and diag['contractFailure']['a']==0,diag)
    # Only the final pair is wrong. It must never be sampled away.
    last=kernel('sub(c,div(mul(c,a),65025))','a')
    for verb in ['object','header','proof']:
        d=compile_one(last,verb,'S324','spec_mismatch')['contractFailure']
        check((d['c'],d['a'],d['actual'],d['expected'])==(255,255,255,254),d)
        tail=kernel('c','a','','pxor xmm0, xmm0;')
        d=compile_one(tail,verb,'S324','spec_mismatch')['contractFailure']
        check(d['pathBytes']==4 and d['instruction']=='movd' and d['actual']!=d['expected'],d)
        s=source.replace('pmullw xmm0, xmm2','pmullw xmm0, xmm7',1)
        d=compile_one(s,verb,'S324','spec_dependency')['contractFailure']
        check(d['pathBytes']==16 and d['inputMask'] & ~d['allowedMask'] and d['outputByte']==0,d)
        check(d['instruction']=='movdqu' and d['byteWindow'][:3]==[243,15,127],d)
        # The final guard must reject arithmetic annotations on an unsupported
        # loop layout even if the normal structural contract can accept it.
        one=kernel('c','a')
        one=one[:one.index('loop 16')]+one[one.index('loop 4'):]
        compile_one(one,verb,'S324','spec_path')
        compile_one(plain+last,verb,'S324','spec_mismatch')
    check(compile_one(last.replace('sub(c,div(mul(c,a),65025))','c'))['exports'][0]['arithmetic']=='exhaustive')
    # Source map must still point at the observing store, in raw UTF-8 bytes.
    mapped='// \uacb0 \u2192 RGBA8\n'+last
    offset=mapped.encode().index(b'st v128')
    d=compile_one('//%%gy1 1\n//%% %d %d 9 120 134\n'%(offset,offset+2)+mapped,
                  error='S324',reason='spec_mismatch')
    check(d['origin']==dict(file=9,start=120,end=134),d)
    # Preserve the length and mutate only the last no-op in the main loop.
    damaged=kernel('c','a','movdqa xmm0, xmm0;'*128+'pxor xmm0, xmm0;',tail='movdqa xmm0, xmm0;'*129)
    d=compile_one(damaged,error='S324',reason='spec_mismatch')['contractFailure']
    check((d['pathBytes'],d['actual'],d['expected'])==(16,0,1),d)
    large=''.join(kernel('add(c,0)','add(a,0)',name='f'+str(i)) for i in range(54))
    # Adjacent exports have independent automatic allowances.
    check(len(compile_one(large)['exports'])==54)
    compile_one(large.replace('rgb:', 'work:1 rgb:'),
                error='S324',reason='spec_budget')
    return bytes.fromhex(compile_one(source)['exports'][0]['hex'])

def damage(code):
    # Damage the completed section before the shared decoding pass.
    # Malformed bytes must fail structural checks first. Valid arithmetic
    # mutations must be distinguished from changes in register dependencies.
    tree=work/'variant'
    copy_compiler(tree)
    machine=tree/'src/machine.gy'
    text=machine.read_text('ascii')
    marker='return obj_verify_buffer(id);'
    check(text.count(marker)==1)
    mul=code.index(bytes.fromhex('660fd5c2'))
    load=code.index(bytes.fromhex('f30f6f07'))
    changes=[
        (mul+3,199,'spec_dependency'),     # second pixel pair's alpha
        (mul+2,253,'spec_mismatch'),       # add instead of multiply
        (mul+2,0,'unexpected_instruction'),             # unknown opcode
        (load+3,6,'memory_operand'),            # wrong base
        (load-4,code[load-4]^1,'branch_target'),
        (code.index(bytes.fromhex('0f83'))+2,1,'branch_target'),
        (mul+3,226,'unexpected_instruction'),           # writes a frozen initializer
        (load+7,207,'unexpected_instruction'),          # reads an undefined register
    ]
    signed=(root/'examples/pcm_double.gy').read_text('ascii')
    pcm=bytes.fromhex(compile_one(signed)['exports'][0]['hex'])
    tail=pcm.index(bytes.fromhex('0fb707660f6e'))
    save=pcm.index(bytes.fromhex('660f7ec0668907'))
    originals=len(changes)
    changes.extend([
        (tail+1,182,'memory_operand'),               # byte instead of word
        (tail+2,6,'memory_operand'),                 # wrong pointer
        (tail+6,193,'unexpected_instruction'),               # wrong GPR
        (tail+9,253,'spec_mismatch'),           # only tail wraps
        (save+3,200,'memory_operand'),               # reads undefined XMM1
        (save+5,136,'memory_operand'),               # stores only a byte
        (save+6,6,'memory_operand'),                 # writes to [RSI]
    ])
    body='let selector:i64 = get(row+OBJ_LIMIT);\n'
    for j,(offset,b,_) in enumerate(changes):
        at=64+offset
        body+='        if selector == %d { _ = obj_put(%d,(section_word(%d) & 0xffffff00) | %d); }\n'%(600+j,at,at,b)
    body+='        '+marker
    machine.write_bytes(text.replace(marker,body).encode('ascii'))
    # Clear the lowering trace while the semantic checker runs.
    verifier=tree/'src/contracts.gy'
    before='let exact:i64 = sp_verify(id);'
    replacement='''let saved:i64 = get(row+OBJ_TRACE_END);
        _ = put(row+OBJ_TRACE_END,0);
        let exact:i64 = sp_verify(id);
        _ = put(row+OBJ_TRACE_END,saved);'''
    code_text=verifier.read_text('ascii')
    check(code_text.count(before)==1,before)
    verifier.write_bytes(code_text.replace(before,replacement).encode('ascii'))
    compiler=tree/('verify-after-trace'+suffix)
    invoke([cc,'rebuild','-o',compiler],tree)
    clean=compile_one(source)
    chk=compile_one(source.replace('max_bytes: 320','max_bytes: 700'),compiler=compiler)
    check(chk['exports'][0]['spec']==clean['exports'][0]['spec'])
    for j,(_,_,reason) in enumerate(changes):
        original,limit=(source,320) if j<originals else (signed,160)
        damaged=original.replace('max_bytes: '+str(limit),'max_bytes: '+str(600+j))
        for verb in ('object','proof','header'):
            d=compile_one(damaged,verb,'S324',reason,compiler)
            check(len(d['contractFailure']['byteWindow'])>0,d)
            if j>=originals and reason=='spec_mismatch':
                result=d['contractFailure']
                check((result['pathBytes'],result['sample'],result['actual'],result['expected'])==
                      (2,16384,-32768,32767),result)
    return len(changes)

with TemporaryDirectory(dir=root/'build',prefix='arithmetic-') as temp:
    work=Path(temp)
    positive()
    paged_formulas()
    code=negative()
    injected=damage(code)
    print(json.dumps(dict(passed=count,byteInjections=injected,exhaustivePairs=65536)))
