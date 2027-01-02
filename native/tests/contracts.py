"""Actual leaf bytes, bad encoder regression and nonzero effect fixtures."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import copy_compiler,root,cc,host,suffix,invoke
n=0
def check(ok,why):
    global n
    assert ok,why
    n+=1

contract='@machine_contract { target:x86_64 max_bytes:6 max_stack:0 max_branches:0 allow_heap:false allow_calls:false allow_spill:false require_simd:true }\n'
args=[0,1,2,17,32767,32768,65534,65535]
def source(op,header=contract):
    return header+'fn f(a:[i64;8])->[i64;8]{'+op+'}\nfn main()->unit{let items=f('+str(args)+');for i in 0..8{print(items[i]);}}'

with TemporaryDirectory(dir=root/'build',prefix='leaf-') as folder:
    w=Path(folder)
    src=w/'leaf.gy'
    def build(s,exe=cc,err=None):
        src.write_bytes(s.encode())
        out=w/(str(n)+suffix)
        if err:
            for cmd in ([exe,'dev','check',src,'--json'],[exe,'dev','build',src,'-o',out]):
                data=json.loads(invoke(cmd,w,1).stdout)
                check(data.get('code')==err and not out.exists(),(s,data))
            return None
        data=json.loads(invoke([exe,'inspect',src,'--symbols'],w).stdout)
        check(data['functions'][0]['machine']['proof'] is None,data)
        invoke([exe,'dev','build',src,'-o',out],w)
        return out,data
    def verify(form,code,expected,header=contract):
        out,data=build(source(form,header))
        machine=data['functions'][1]['machine']
        span=machine['leaf']
        check(out.read_bytes()[span['start']:span['end']]==code,(data,code))
        report=machine['proof']
        check(report==dict(scope='leaf',bytes=len(code),instructions=2,stackBytes=0,
                           branches=0,heapAllocations=0,calls=0,spills=0,
                           simdInstructions=1,checkedFields=255 if header else 0),report)
        got=list(map(int,invoke([out],w).stdout.split()))
        check(got==expected,(form,got,expected))
    for op,expr,asm in [(2,'shr_words','psrlw'),(4,'sar_words','psraw'),(6,'shl_words','psllw')]:
        for bits in (0,1,15,16,17,255):
            code=bytes([102,15,113,192+op*8,bits,195])
            want=[x>>bits if op==2 else (x<<bits)&65535 if op==6 else
                  (((x+32768)%65536-32768)>>bits)&65535 for x in args]
            for form in ('kernel u16x8 { return %s(a,%d); }'%(expr,bits),
                         'asm u16x8 { %s xmm0,%d; ret; }'%(asm,bits),
                         'machine x86_64 { '+code.hex(' ')+' }'):
                verify(form,code,want)
    form='machine x86_64 { 66 0F 71 D0 01 C3 }'
    for header in (contract.replace('stack:0','stack:99999').replace('branches:0','branches:500')
                   .replace(':false',':true'),''):
        verify(form,bytes.fromhex('660f71d001c3'),[x//2 for x in args],header)
    for bad,err in [('66 0F 71 10 01 C3','S322'),('66 0F 71 D6 01 C3','S321'),
                    ('66 0F 71 D1 01 C3','S321'),('66 0F 71 D0 C3','S322'),
                    ('66 0F 71 C0 00 C3','S322'),('66 0F 71 D0 01','S322')]:
        build(source('machine x86_64 { '+bad+' }'),err=err)
    for bad,err in [('asm u16x8 { psllw xmm0,256;ret; }','S322'),
                    ('asm u16x8 { psraw xmm1,1;ret; }','S321'),
                    ('kernel u16x8 { return shr_words(a,-1); }','S322'),
                    ('kernel u16x8 { return shr_words(a,256); }','S322'),
                    ('machine x86_64 { C3 }','S324')]:
        build(source(bad),err=err)
    build(source(form,contract.replace('max_bytes:6','max_bytes:5')),err='S324')
    for form in ('kernel u16x8 { return shr_words(a,1); }','asm u16x8 { psrlw xmm0,1; ret; }',form):
        limited=contract.replace('max_bytes:6','max_bytes:6 max_instructions:2')
        build(source(form,limited))
        build(source(form,limited.replace('max_instructions:2','max_instructions:1')),err='S324')
    out,_=build(source('kernel u16x8 { return add_wrap(shr_words(a,1),a); }',''))
    check(list(map(int,invoke([out],w).stdout.split()))==[(x+x//2)&65535 for x in args],'destructive reuse')

    # Link the actual typed predicate as user code. Each currently
    # unreachable nonzero effect gets an independent rejection case.
    unit=(root/'src/contracts.gy').read_text('utf8').split('fn current_limits')[0]
    entries=[]
    for field in range(8):
        facts=[6,2,0,0,0,0,0,1]
        facts[field]=facts[field]+1 if field!=7 else 0
        fact='LeafProof('+','.join(map(str,facts))+')'
        entries.append('assert(!meets_limits(strict,'+fact+'));')
        entries.append('assert(meets_limits(loose,'+fact+'));')
    test=unit+'''fn main()->i64{
      let strict=LeafLimits(6,2,0,0,false,false,false,true);
      let loose=LeafLimits(7,3,1,1,true,true,true,false);
      '''+'\n'.join(entries)+'return 42;}'
    out,_=build(test)
    check(invoke([out],w).stdout.strip()==b'42','limit predicate')

    # Simulate an encoder regression. A legal source still passes the
    # parser. The changed extension byte is not a supported encoding.
    # The candidate must reject it before an output file can be created.
    tree=w/'variant'; tree.mkdir()
    copy_compiler(tree)
    reg=tree/'src/x64.gy'
    buf=reg.read_bytes()
    needle=b'x64_byte(192+8*buf_shift_group(op.kind)+op.dst)'
    check(buf.count(needle)==1,needle)
    reg.write_bytes(buf.replace(needle,b'x64_byte(192+op.dst)'))
    variant=tree/('bad-encoder'+suffix)
    invoke([cc,'rebuild','-o',variant],tree)
    build(source(form),exe=variant,err='S324')
    build(source(form,''),exe=variant,err='S324')
print(json.dumps(dict(passed=n,target=host,shiftCombinations=54,contractCases=len(entries))))
