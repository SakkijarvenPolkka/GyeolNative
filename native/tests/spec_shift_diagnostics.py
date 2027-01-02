"""Exercise @spec shift diagnostics and their limits through the public CLI."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import cc, root, host, invoke, ModuleBuilder

checks=0
def check(ok,why):
    global checks
    if not ok: raise AssertionError(why)
    checks+=1

def scalar(ref,body='x * 2',domain='-8 7',poly=False):
    mode='proof:poly ' if poly else ''
    return ('// 결 · UTF-8\r\n'
            f'@spec {{ range0:{domain} {mode}result:{ref} }}\r\n'
            f'fn scale(x:i64)->i64 {{ return {body}; }}\r\n'
            'fn main(n:i64)->i64 { return scale(n); }\r\n')

def mapped(layout,ref,body):
    return (f'@spec {{ layout:{layout} each:{ref} }}\n'
            '@machine_contract {target:x86_64 max_bytes:300 max_branches:8 require_simd:true}\n'
            f'fn transform(data:*mut u8,n:usize)->i32 {{kernel {layout} {{return {body};}}}}')

def detail(d,source,token,parts):
    raw=source.encode()
    start=raw.index(token.encode())
    check(d['offset']==start and d['span']==dict(start=start,end=start+len(token)),d)
    check(all(part in d.get('hint','') for part in parts),d)

def rejected(source,token,parts,code='S357',all_verbs=False):
    # ModuleBuilder uses a fresh output for every attempt and checks that
    # the tool fails, reports the expected code and creates no artifact.
    d=compile_one(source,'check',code)
    detail(d,source,token,parts)
    if not all_verbs: return
    for verb in ('build','object','header','proof'):
        other=compile_one(source,verb,code)
        detail(other,source,token,parts)
    path=work/'unit.gy'
    for args in ([path],['--export',path,'--json'],[path,'--json','--fix-suggestions']):
        report=json.loads(invoke([cc,'dev','check',*args],work,1).stdout)
        if '--fix-suggestions' in args:
            check(not report['ok'] and not report['complete'],report)
            report,=report['diagnostics']
        check(report['code']==code,report)
        detail(report,source,token,parts)

def failures():
    left=('<<','mul(x0,2)','x * 2','i64','range')
    signed=('>>','div(sub(x0,band(x0,1)),2)','round down','cannot use /')
    unsigned=('>>>','div(x0,2)','nonnegative','negatives','cannot use /')
    for op,mnemonic,parts in [('<<','shl',left),('>>','sar',signed),('>>>','shr',unsigned)]:
        rejected(scalar('add(0,x0 '+op+' 1)'),op,parts,all_verbs=True)
        count=('literal','0 to 63')
        rejected(scalar(mnemonic+'(x0,64)'),'64',count)
        rejected(scalar('mul(x0,2)','x '+op+' 128'),'128',count,'S350',True)
    for ref in ('x0<<1','(x0 << 1)','((x0) << 1)','add(x0 << 1,2)',
                'sub(x0,1) << 0','add(0,-1 << 2)','x << 1'):
        rejected(scalar(ref),'<<',left)
    rejected(scalar('x0','x').replace('return x;', 'let unused = x << 129; return x;'),
             '129',('literal','0 to 63'),'S350')
    for ref,body,code in [('x0 >> 2','x','S357'),('x0','x >> 2','S350')]:
        rejected(scalar(ref,body,poly=True),'>>',('poly','addition','multiplication'),code)
    # Infix is still forbidden in a formula, even if it agrees with the body.
    rejected(scalar('x0 << 0','x << 0'),'<<',left)
    # Neither a similarly named call nor a later shift in the body should
    # change an earlier error. A resource-only contract has no @spec.
    invalid=compile_one(scalar('shlMore(x0,1)','x << 1'),'check','S357')
    check('mul(x0,2)' not in invalid.get('hint',''),invalid)
    ordinary=scalar('x0','x / 2')
    err=compile_one(ordinary,'check','S350')
    check('mul(x0,2)' not in err.get('hint',''),err)
    resource='@machine_contract {target:x86_64 max_bytes:64}\n'+scalar('x0','x << 1').split('\n',2)[2]
    compile_one(resource,'check')
    err=compile_one(resource.replace('x << 1','x << 65'),'check','S350')
    check('mul(x0,2)' not in err.get('hint',''),err)
    for ref in ('(add(x0,1) << 1)','add(x0,(mul(x0,2) << 1))','<< (x0,1)'):
        rejected(scalar(ref),'<<',left)
    for name in ('shl_words','sar_words','shr_words'):
        rejected(scalar(name+'(x0,1)'),name,('16-bit','kernel','lane'))
    literal=('integer literals','shift','8')
    for domain,token in [('1 << 2 15','<<'),('0 1<<3','<<'),('0 (1 << 3)','('),('0 shr(8,1)','shr')]:
        rejected(scalar('x0','x',domain),token,literal,'S353')
    bad_budget='@spec {layout:u8 budget:8 << 1 each:x}\nfn main()->unit{}'
    rejected(bad_budget,'<<',literal)
    # The first invalid integer still owns the diagnostic.
    overflow=scalar('x0','x','0 9223372036854775808 << 1')
    issue=compile_one(overflow,'check','S104')
    check('shift' not in issue.get('hint',''),issue)
    help357=json.loads(invoke([cc,'explain','S357'],work).stdout)
    check('shift' in help357['message'].lower() and 'mul(x0,2)' in help357['message'],help357)
    first=work/'other.gy'
    second=work/'bad.gy'
    first.write_bytes(b'fn offset(x:i64)->i64{return x >>> 1;}\n')
    source=scalar('add(0,x0 << 1)')
    second.write_bytes(source.encode())
    args=[cc,'dev','check-many',first,second,'--json']
    d=json.loads(invoke(args,work,1).stdout)
    check(d.get('fileIndex')==2 and d['code']=='S357',d)
    detail(d,source,'<<',left)

def proof_boundaries():
    # Verify the concrete example in the diagnostic on the entire domain.
    src=scalar('mul(x0,2)',domain='-128 127')
    compile_one(src,'check')
    entry,=compile_one(src,'proof')['exports']
    proof=entry['spec']
    check(proof['cases']==256 and proof['evidence']=='decoded-x86-64',proof)
    obj=compile_one(src,'object')
    code=bytes.fromhex(entry['hex'])
    check(obj[entry['offset']:entry['offset']+len(code)]==code,entry)
    check(b'scale' in compile_one(src,'header'),entry)
    exe=compile_one(src)
    check(exe.read_bytes().count(code)==1,entry)
    for n in (-128,-3,0,127):
        check(int(invoke([exe,str(n)],work).stdout)==n<<1,n)
    bad=compile_one(scalar('mul(x0,2)','x + 1'),'proof','S324')['contractFailure']
    check((bad['reason'],bad['inputs'],bad['expected'],bad['actual'])==
          ('spec_mismatch',[-8],-16,-7),bad)
    high=scalar('mul(x0,2)',domain=f'{1<<62} {1<<62}')
    check(compile_one(high,'proof','S324')['contractFailure']['reason']=='spec_domain',high)
    # Ordinary Gyeol retains its own wrapping and shift-count rules.
    for op,expected in [('<<',-6),('>>',-2),('>>>',(1<<63)-2)]:
        exe=compile_one('fn main(n:i64)->i64{return n '+op+' 65;}')
        check(int(invoke([exe,'-3'],work).stdout)==expected,op)

def lane_proofs():
    for layout,token,ref,body in [
            ('u8','shl_words','min(mul(x,2),255)','pack_sat(shl_words(widen(data),1))'),
            ('i16','sar_words','div(sub(x,band(x,1)),2)','sar_words(load(data),1)'),
            ('u8','shr_words','div(x,2)','pack_sat(shr_words(widen(data),1))')]:
        rejected(mapped(layout,token+'(x,1)',body),token,(ref,token,'kernel'))
        scalar_name=token.split('_')[0]
        rejected(mapped(layout,scalar_name+'(x,1)',body),scalar_name,(ref,token,'kernel'))
        src=mapped(layout,ref,body)
        proof=compile_one(src,'proof')['exports'][0]['spec']
        check(proof['evidence']=='decoded-sse2' and proof['lanes']==[ref],proof)
        check(proof['casesPerPath']==(65536 if layout=='i16' else 256),proof)
    bad=mapped('i16','div(x,2)','sar_words(load(data),1)')
    failure=compile_one(bad,'proof','S324')['contractFailure']
    n,=failure['inputs']
    check(failure['reason']=='spec_mismatch' and n<0 and n%2 and
          failure['actual']==n>>1 and failure['expected']==int(n/2),failure)
    lanes='@spec {layout:u8x2 lanes:[x0,add(x1 >>> 1,0)]}\n'
    rejected(lanes+'fn main()->unit{}','>>>',('lane','div(x,2)','shr_words'))

with TemporaryDirectory(dir=root/'build',prefix='spec-shift-') as folder:
    work=Path(folder)
    compile_one=ModuleBuilder(work,check)
    failures()
    proof_boundaries()
    lane_proofs()
    print(json.dumps(dict(passed=checks,host=host)))
