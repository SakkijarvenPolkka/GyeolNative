"""Signed map workloads used by both the compiler suite and C consumers."""
from pathlib import Path
from tempfile import TemporaryDirectory
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root
from exports import changed_contract, validate_elf
import kernel_expr as k

double=(root/'examples/pcm_double.gy').read_text('ascii')
saturation='min(32767,max(sub(0,32768),mul(s,2)))'
def change(name,operation,formula):
    return (double.replace('pcm_double',name).replace('add_sat(sample,sample)',operation)
                  .replace(saturation,formula).replace('max_bytes: 160','max_bytes: 384'))

def unverified(s):
    return ''.join(line for line in s.splitlines(True) if not line.startswith('@spec'))

# A high signed product implements floor(s/4). The reference uses only
# nonnegative division, so its rounding is independent of signed shifts.
quarter='sub(div(add(s,32768),4),8192)'
negate=change('pcm_negate','sub_sat(splat(0),sample)','min(32767,sub(0,s))')
scale=change('pcm_quarter','mul_hi(sample,splat(16384))',quarter)
bad=double.replace('add_sat','add_wrap')
control=unverified(bad).replace('pcm_double','pcm_wrap')
verified={'pcm_double','pcm_negate','pcm_quarter'}
module=double+negate+scale+control

def cases():
    build=k.compile_one
    check=k.check
    report=build(module)
    obj=build(module,'object')
    validate_elf(obj,report,pcm=verified)
    entry=report['exports'][0]
    check(changed_contract(build(unverified(module),'object'),obj),report)
    check(changed_contract(build(unverified(module),'header'),build(module,'header')),report)
    check(entry['spec']['sample']==saturation,entry)
    check(entry['proof']['bytes']<=160 and entry['proof']['loops']==2,entry)
    check(entry['proof']==report['exports'][-1]['proof'],entry)
    check(entry['proof']['loopBodies']==[dict(stride=16,instructions=3,bytes=12),
                                         dict(stride=2,instructions=5,bytes=18)],entry)
    check(entry['hex']!=report['exports'][-1]['hex'],entry)
    for item in report['exports'][:3]:
        check(item['memory']['lengthMultiple']==2,item)
        check(item['spec']['inputMasks']=={'16':[3<<(2*i) for i in range(8)],'2':[3]},item)
    for verb in ['header','object','proof']:
        e=build(bad,verb,'S324','spec_mismatch')
        d=e['contractFailure']
        check((d['sample'],d['actual'],d['expected'])==(16384,-32768,32767),d)
        check('c' not in d and 'a' not in d and e['span']['start']==bad.index('return add_wrap'),e)
        broken=negate.replace('sub_sat','sub_wrap')
        d=build(broken,verb,'S324','spec_mismatch')['contractFailure']
        check((d['sample'],d['actual'],d['expected'])==(-32768,-32768,32767),d)
        build(module+k.source.replace('splat(257)','splat(256)'),verb,'S324','spec_mismatch')
        build(k.source+bad,verb,'S324','spec_mismatch')
    mixed=k.source+scale+double
    validate_elf(build(mixed,'object'),build(mixed),{'premultiply_rgba8'},pcm={'pcm_double','pcm_quarter'})
    for expr,ref in [
        ('sar_words(sample,2)',quarter),
        ('add_sat(splat(1),sample)','min(32767,add(s,1))'),
        ('sub_sat(sample,splat(1))','max(sub(0,32768),sub(s,1))'),
        ('mul_hi(sample,splat(32768))','sub(div(sub(32768,s),2),16384)'),
        ('add_wrap(sample,splat(0))','s'),
        ('mul_lo(sample,splat(0))','0'),
        ('xor_bits(sample,splat(65535))','sub(sub(0,1),s)'),
        ('sar_words(sample,15)','sub(div(add(s,32768),32768),1)'),
    ]:
        s=change('transform',expr,ref).replace('let sample:i16','let sample')
        item=build(s)['exports'][0]
        check(item['arithmetic']=='exhaustive' and item['spec']['sample']==ref,item)
    for expr in ('shl_words(sample,16)','shr_words(sample,16)','xor_bits(sample,sample)',
                 'sub_wrap(sample,sample)'):
        clear=change('clear',expr,'0')
        build(clear,error='S324',reason='loop_requires_vector_path')
        accepted=build(clear.replace('require_simd: true','require_simd: false'))['exports'][0]
        check(accepted['arithmetic']=='exhaustive' and not any(accepted['spec']['inputMasks']['16']),accepted)
    identity='add_wrap(sample,splat(0))'
    # Only the last raw word, 0xffff, differs. Sampling cannot pass this gate.
    last=change('last',identity,'add(s,min(1,max(0,sub(1,max(add(1,s),sub(sub(0,1),s))))))')
    d=build(last,error='S324',reason='spec_mismatch')['contractFailure']
    check((d['sample'],d['actual'],d['expected'])==(-1,-1,0),d)
    for ref in ['div(s,0)','sub(s,65535)','mul(65535,65535)','sub(0,mul(65535,65535))','32768']:
        d=build(change('domain',identity,ref),error='S324',reason='spec_domain')['contractFailure']
        check('sample' in d and 'c' not in d and 'a' not in d,d)
    for old,new,code in [
        ('sample:i16','sample:u16x4','S358'),('load(data)','load(byte_len)','S354'),
        ('load(data)','widen(data)','S306'),('add_sat(sample,sample)','splat(5)','S358'),
        ('add_sat(sample,sample)','shuffle(sample,0,1,2,3)','S306'),
        ('mul(s,2)','mul(a,2)','S357'),('mul(s,2)','mul(c,2)','S357'),('sample:','rgb:','S357'),
        ('layout: pcm16','layout: pcm32','S357')]:
        build(double.replace(old,new),error=code)
    build(double.replace('pcm16 sample: '+saturation,'rgba8 rgb: c alpha: a'),error='S324',reason='spec_path')
    return entry['proof']

if __name__=='__main__':
    with TemporaryDirectory(dir=root/'build',prefix='pcm-') as temp:
        k.work=Path(temp)
        proof=cases()
        print(json.dumps(dict(passed=k.checks,pcmBytes=proof['bytes'],samples=65536)))
