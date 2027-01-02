"""Freestanding contract, ELF and decoder tests. No external compiler."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json, re, struct, sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import copy_compiler,root,cc,host,suffix,invoke,dev_success

count=0
def check(ok,why):
    global count
    if not ok: raise AssertionError(why)
    count+=1

def changed_contract(old,new):
    """The contract field alone may change in a header or an entire ELF."""
    tag=rb'(gyeol_v1_[ws][iuvdpnb]{2,5}_)[0-9a-f]{16}(?=_[0-9a-f]{16}_[a-zA-Z])'
    return old!=new and re.sub(tag,rb'\1',old)==re.sub(tag,rb'\1',new)

def validate_elf(data,report,verified=frozenset(),*,pcm=frozenset(),lanes=None,results=None):
    """Parse ELF independently and bind reports by symbol, offset and length."""
    h=struct.unpack_from('<16sHHIQQQIHHHHHH',data)
    check(h[:6]==(b'\x7fELF\x02\x01\x01'+bytes(9),1,62,1,0,0),h)
    check(h[7:]==(0,64,0,0,64,6,4),h)
    check(h[6]+384==len(data)==report['objectBytes'],h)
    check(report['format']=='ELF64' and report['abi']=='sysv-amd64',report)
    sh=[struct.unpack_from('<IIQQQQIIQQ',data,h[6]+i*64) for i in range(h[12])]
    def raw(s): return data[s[4]:s[4]+s[5]]
    def name(table,idx):
        return table[idx:table.index(b'\0',idx)].decode('ascii')
    check(sh[0]==(0,)*10,sh)
    names=raw(sh[h[13]])
    check([name(names,s[0]) for s in sh]==['','.text','.symtab','.strtab','.shstrtab','.note.GNU-stack'],names)
    check([s[1] for s in sh]==[0,1,2,3,3,1],sh)
    check([s[2] for s in sh]==[0,6,0,0,0,0] and sh[5][5]==0,sh)
    for s in sh[1:]:
        check(s[4]%s[8]==0 and 64<=s[4]<=s[4]+s[5]<=h[6],s)
    check(sh[1][8]==16 and sh[2][6:]==(3,1,8,24),sh)
    syms=raw(sh[2]); strings=raw(sh[3]); exports=report['exports']
    check(syms[:24]==bytes(24) and len(syms)==24*(len(exports)+1),syms)
    prev=sh[1][4]
    for i,f in enumerate(exports,1):
        key,info,other,index,value,size=struct.unpack_from('<IBBHQQ',syms,i*24)
        link=f['linkSymbol']
        check(link.startswith('gyeol_v1_s') and link.endswith('_'+f['symbol']),f)
        check((info,other,index)==(18,0,1) and name(strings,key)==link,f)
        start=sh[1][4]+value
        check(start==f['offset'] and start%16==0 and prev<=start<start+size<=sh[1][4]+sh[1][5],f)
        check(data[prev:start]==b'\x90'*(start-prev) and data[start:start+size].hex()==f['hex'],f)
        p=f['proof']
        check(size==p['bytes'] and p['scope']=='function' and not any(p[k] for k in ('stackBytes','calls','spills','heapAllocations')),p)
        check(f['performance']=='unmeasured',f)
        if f['symbol'] in pcm:
            spec=f['spec']
            check(f['arithmetic']=='exhaustive' and spec['layout']=='pcm16',f)
            check(spec['paths']==[16,2] and spec['domainBits']==16 and spec['casesPerPath']==65536,spec)
            check(spec['independentSamples'] is True and spec['evidence']=='decoded-sse2',spec)
        elif f['symbol'] in verified:
            spec=f['spec']
            check(f['arithmetic']=='exhaustive' and spec['layout']=='rgba8',f)
            check(spec['paths']==[16,4] and spec['domainBits']==16 and spec['casesPerPath']==65536,spec)
            check(spec['independentPixels'] is True and spec['independentChannels'] is True,spec)
            check(spec['evidence']=='decoded-sse2',spec)
        elif results and f['symbol'] in results:
            spec=f['spec']
            check(f['arithmetic']=='exhaustive' and spec['domain']=='inputRanges',f)
            check(spec['evidence']=='decoded-x86-64' and spec['cases']==results[f['symbol']],spec)
            cases=1
            for i,r in enumerate(f['inputRanges']):
                check(r['argument']==i and -(1<<63)<=r['min']<=r['max']<(1<<63),r)
                cases*=r['max']-r['min']+1
            check(cases==spec['cases'],spec)
        elif lanes and f['symbol'] in lanes:
            layout,bits=lanes[f['symbol']]
            spec=f['spec']
            word=8 if layout.startswith('u8') else 16
            group=int(layout.split('x')[1]) if 'x' in layout else 1
            check(f['arithmetic']=='exhaustive' and spec['layout']==layout,f)
            check(spec['laneBits']==word and len(spec['lanes'])==group,spec)
            check(spec['paths']==[16,group*word//8] and spec['domainBits']==bits,spec)
            check(spec['casesPerPath']==1<<bits and spec['evidence']=='decoded-sse2',spec)
            check(spec['independentGroups'] is True and len(spec['inputLaneMasks'])==group,spec)
        else:
            check(f['arithmetic']=='unverified' and 'spec' not in f,f)
        prev=start+size
    check(prev==sh[1][4]+sh[1][5],prev)

def kernel(body,simd=False,limit=320):
    return ('@machine_contract {target:x86_64 max_bytes:%s max_branches:8 require_simd:%s}\n'
            'fn transform(p:*mut u8,n:usize)->i32 { asm bytes { %s ret; } }\n')%(limit,str(simd).lower(),body)
def artifact(source,verb='object',err=None,compiler=cc):
    src=work/'input.gy'; src.write_text(source,encoding='utf8',newline='\n')
    output=work/('artifact-%d'%count)
    r=invoke([compiler,'dev',verb,src,'-o',output],work,1 if err else 0)
    d=json.loads(r.stdout)
    if err:
        check(d.get('code')==err and not output.exists(),(d,err,source[:125]))
        return d
    check(d==dev_success() and output.is_file(),r.stdout)
    return output.read_bytes()

if __name__=='__main__':
  with TemporaryDirectory(dir=root/'build',prefix='exports-') as folder:
    work=Path(folder)
    leaf=(root/'examples/premul.gy').read_text('ascii')
    row=(root/'examples/premultiply_rgba8_asm.gy').read_text('ascii')
    mutant=leaf.replace('fn premul(','fn altered(').replace('psrlw xmm4, 8','psrlw xmm4, 9')
    scalar='@machine_contract {target:x86_64 max_bytes:8 range0: 0 1024}\nfn a(x:u32,y:u32)->u32 {kernel u32 {return sub_sat(x,y);}}\n'
    # Each of the first four names shared a 31-bit lookup value with a
    # reserved spelling. Preserve source names in the header and proof,
    # and as the suffix of each link symbol. Also exercise prefixes.
    legal=('filter_zrcfyk','pixel_uaiiwv','copy_qtefyk','set_jmgqll',
           'au','auto_filter','gyeol','gyeolx','uint64_tone','consteval1')
    named=''.join(leaf.replace('fn premul(', 'fn '+name+'(') for name in legal)
    manifest=json.loads(artifact(named,'proof'))
    check([e['symbol'] for e in manifest['exports']]==list(legal),manifest)
    validate_elf(artifact(named),manifest)
    declarations=artifact(named,'header').decode()
    for name in legal: check(' '+name+'(' in declarations,name)
    for name in ('and_eq','auto','bitand','and','GYEOL_DEBUG','size_t',
                 'INT64_MAX','UINT64_MAX','gyeol_','gyeol_ok','gyeol_link','gyeol_v1_affine','a__b','_hidden'):
        artifact(leaf.replace('fn premul(', 'fn '+name+'('),err='S351')
    combined=leaf+mutant+row+scalar
    report=json.loads(artifact(combined,'proof'))
    obj=artifact(combined)
    validate_elf(obj,report,{"premultiply_rgba8"})
    check(obj==artifact(combined),'deterministic ELF')
    hdr=artifact(combined,'header').decode()
    link=report['exports'][2]['linkSymbol']
    check('int __attribute__((sysv_abi)) premultiply_rgba8(uint8_t *gyeol_a0, size_t gyeol_a1) __asm__("'+link+'");' in hdr,hdr)
    check('#define' not in hdr and '#undef' not in hdr,hdr)
    check('gyeol_valid_premul' in hdr and 'gyeol_checked_a' in hdr and '#ifdef GYEOL_DEBUG' in hdr,hdr)
    leaf1,bad,buffer,number=report['exports']
    check(leaf1['proof']==bad['proof'] and leaf1['proof']['bytes']==27 and leaf1['proof']['instructions']==7,leaf1)
    check(sum(a!=b for a,b in zip(bytes.fromhex(leaf1['hex']),bytes.fromhex(bad['hex'])))==1,'mutation')
    check([r['max'] for r in leaf1['inputRanges']]==[255,255,128],leaf1)
    p=buffer['proof']
    check(p['branches']==p['verifiedBranchTargets']==8 and p['loops']==2 and p['vectorLoops']==1,p)
    check(buffer['memory']['lengthMultiple']==4 and p['bytes']<=320 and p['simdInstructions']>0,buffer)
    check(number['hex']=='31c029f70f43c7c3',number)
    for verb in ('object','header','proof'):
        d=artifact(leaf.replace('max_bytes: 27','max_bytes: 26'),verb,'S324')
        fail=d['contractFailure']
        check(fail['reason']=='max_bytes' and (fail['actual'],fail['limit'])==(27,26) and fail['instruction']=='ret',d)
        check(fail['byteWindow']==[195] and leaf[d['span']['start']:d['span']['end']]=='max_bytes',d)
    d=artifact(row.replace('max_branches: 8','max_branches: 7'),err='S324')
    check(d['contractFailure']['reason']=='max_branches' and d['contractFailure']['instruction']=='jae rel32',d)
    src=leaf.replace('max_bytes: 27','max_bytes: 26')
    off=src.index('max_bytes')
    d=artifact('//%%gy1 1\n//%% %d %d 17 31 42\n'%(off,off+9)+src,err='S324')
    check(d['origin']==dict(file=17,start=31,end=42),d)
    for s,err in [
        ('fn main()->i64 { return 0; }','S350'), ('','S350'),
        (leaf+leaf,'S301'),(leaf.replace('fn premul','fn int'),'S351'),
        (leaf.replace('fn premul','fn gyeol_valid_x'),'S351'),
        (leaf.replace('range1: 0 255','range0: 0 255'),'S353'),
        (leaf.replace('range1: 0 255','range3: 0 255'),'S353'),
        (leaf.replace('0 255','1 65536'),'S353'),
        (leaf.replace('0 255','2 1'),'S353'),
        (row.replace('byte_len:usize','byte_len:u32'),'S354'),
        (row.replace('loop 4','loop 5'),'S355'),
        (row.replace('loop 4','loop 16'),'S355'),
        (row.replace('ld v128 xmm0, data, 0','ld v128 xmm0, data, 1'),'S354'),
        (row.replace('st u32 data, 0','st u32 data, 3'),'S354'),
        (row.replace('ld u32 xmm0, data','ld u32 xmm0, byte_len'),'S354'),
        (row.replace('pxor xmm5, xmm5','pxor xmm5, xmm1'),'S356'),
        (row.replace('movdqa xmm1, xmm0','movdqa xmm4, xmm0'),'S356'),
        (row.replace('pxor xmm5, xmm5','call helper'),'S356'),
        (row.replace('pxor xmm5, xmm5','push rax'),'S356'),
        (kernel('loop 1 {ld u8 eax,p,0; st u8 p,0,eax;}',True),'S324'),
        (kernel('init {pxor xmm2,xmm2;} loop 16 {ld v128 xmm0,p,0; st v128 p,0,xmm0;}',True),'S324'),
        (kernel('loop 4 {ld u16 eax,p,0; st u16 p,0,eax; ld u16 eax,p,2; st u16 p,2,eax;}'),'S354'),
        (kernel('loop 8 {ld u32 eax,p,0; st u32 p,0,eax;}'),'S354'),
        (kernel('loop 2 {ld u16 eax,p,1; st u16 p,0,eax;}'),'S354'),
        (kernel('loop 1 {ld u8 eax,p,0; st u8 p,0,eax; st u8 p,0,eax;}'),'S354'),
        (kernel('loop 1 {ld u8 eax,p,0; st u8 p,0,eax;} loop 2 { }'),'S355'),
        (kernel('loop 1 {st u8 p,0,eax;}'),'S354')]:
        artifact(s,err=err)
    for width,name in [(1,'u8'),(2,'u16'),(4,'u32')]:
        s=kernel('loop %d { ld %s eax,p,0; xor eax,255; st %s p,0,eax; }'%(width,name,name))
        r=json.loads(artifact(s,'proof'))
        check(r['exports'][0]['memory']['lengthMultiple']==width,r)
        validate_elf(artifact(s),r)
    expr=(root/'examples/premul_expr.gy').read_text('ascii')
    expression=json.loads(artifact(expr,'proof'))['exports'][0]
    check((expression['proof']['bytes'],expression['proof']['instructions'])==(27,7),expression)
    artifact(expr.replace('max_bytes: 27','max_bytes: 26'),err='S324')
    check(artifact(leaf.replace('[i64;8]','u16x8'))==artifact(leaf),'native ABI lane alias')
    # Shape changes and register choices must go through the general encoder.
    for name,op in {'movdqa':111,'pxor':239,'pcmpeqw':117,'paddw':253,'psubw':249,
                    'paddusw':221,'psubusw':217,'pmullw':213,'pmulhuw':228,'por':235,
                    'pand':219,'packuswb':103,'punpcklbw':96,'punpckhbw':104,
                    'paddusb':220,'psubusb':216,'pavgb':224,
                    'paddsw':237,'psubsw':233,'pmulhw':229}.items():
        body='loop 32 {ld v128 xmm7,p,0; ld v128 xmm6,p,16; %s xmm7,xmm6; st v128 p,0,xmm7; st v128 p,16,xmm6;}'%name
        code=bytes.fromhex(json.loads(artifact(kernel(body),'proof'))['exports'][0]['hex'])
        check(bytes([102,15,op,254]) in code,(name,code))
        check(b'\xf3\x0f\x6f\x77\x10' in code and b'\xf3\x0f\x7f\x77\x10' in code,name)
    for op,enc in [('psrlw','660f71d7'),('psraw','660f71e7'),('psllw','660f71f7'),
                   ('psrlq','660f73d7'),('psllq','660f73f7'),('pshuflw','f20f70ff'),('pshufhw','f30f70ff')]:
        args='xmm7,xmm7' if op.startswith('pshuf') else 'xmm7'
        s=kernel('loop 16 {ld v128 xmm7,p,0; %s %s,255; st v128 p,0,xmm7;}'%(op,args),True)
        # A logical shift by 255 destroys every input bit. The encoding
        # remains legal, but it cannot discharge a data-dependent SIMD claim.
        cleared=op in ('psrlw','psllw','psrlq','psllq')
        if cleared:
            rejected=artifact(s,err='S324')
            check(rejected['contractFailure']['reason']=='loop_requires_vector_path',rejected)
            s=kernel('loop 16 {ld v128 xmm7,p,0; %s %s,255; st v128 p,0,xmm7;}'%(op,args))
        r=json.loads(artifact(s,'proof'))['exports'][0]
        check(enc+'ff' in r['hex'] and r['proof']['vectorLoops']==int(not cleared),r)
        s=kernel('loop 16 {ld v128 xmm7,p,0; %s %s,1; st v128 p,0,xmm7;}'%(op,args),True)
        r=json.loads(artifact(s,'proof'))['exports'][0]
        check(enc+'01' in r['hex'] and r['proof']['vectorLoops']==1,r)
    # Loading a single dword, a copy or a syntactic no-op is insufficient.
    for op in ('psrlw xmm0,0','psllq xmm0,0','pshufhw xmm0,xmm0,228',
               'por xmm0,xmm0','pand xmm0,xmm0','pavgb xmm0,xmm0','movdqa xmm0,xmm0'):
        body='loop 16 { ld v128 xmm0,p,0; '+op+'; st v128 p,0,xmm0; }'
        err=artifact(kernel(body,True),err='S324')
        check(err['contractFailure']['reason']=='loop_requires_vector_path',err)
        f=json.loads(artifact(kernel(body),'proof'))['exports'][0]
        check(f['proof']['vectorLoops']==0,f)
    body='loop 16 { ld u32 xmm0,p,0; paddw xmm0,xmm0; st v128 p,0,xmm0; }'
    check(artifact(kernel(body,True),err='S324')['contractFailure']['reason']=='loop_requires_vector_path',body)
    # Exercise all seven permitted strides at once, including disp8.
    loops=[]
    for width in (64,32,16,8,4,2,1):
        unit=min(16,width) if width!=8 else 4
        name={16:'v128',4:'u32',2:'u16',1:'u8'}[unit]
        regs=['xmm'+str(i) if unit>=4 else 'eax' for i in range(width//unit)]
        loads=''.join(f'ld {name} {r},p,{i*unit};' for i,r in enumerate(regs))
        stores=''.join(f'st {name} p,{i*unit},{r};' for i,r in enumerate(regs))
        loops.append(f'loop {width} {{ {loads} {stores} }}')
    all_strides=kernel(' '.join(loops),False,1024).replace('max_branches:8','max_branches:18')
    p=json.loads(artifact(all_strides,'proof'))['exports'][0]['proof']
    check([x['stride'] for x in p['loopBodies']]==[64,32,16,8,4,2,1],p)
    check([x['instructions'] for x in p['loopBodies']]==[8,4,2,4,2,2,2],p)
    check(p['instructions']==13+6*7+sum(x['instructions'] for x in p['loopBodies']),p)
    check(p['bytes']==49+28*7+sum(x['bytes'] for x in p['loopBodies']),p)
    # A partial vector store cannot mask a missing second computation.
    partial=kernel('loop 32 {ld v128 xmm0,p,0;ld v128 xmm1,p,16;psrlw xmm0,2;st v128 p,0,xmm0;st v128 p,16,xmm1;}',True)
    check(artifact(partial,err='S324')['contractFailure']['reason']=='loop_requires_vector_path','partial vector')
    for op,byte in [('xor',53),('add',5),('and',37),('sub',45),('or',13)]:
        s=kernel('loop 1 {ld u8 eax,p,0; %s eax,4294967295; st u8 p,0,eax;}'%op)
        code=bytes.fromhex(json.loads(artifact(s,'proof'))['exports'][0]['hex'])
        check(bytes([byte])+b'\xff'*4 in code,op)
    many=''.join(leaf.replace('fn premul(',f'fn export_{i}(') for i in range(80))
    many_report=json.loads(artifact(many,'proof'))
    check(len(many_report['exports'])==80,'multi-symbol counts')
    validate_elf(artifact(many),many_report)
    # Never overwrite a pre-existing file, even when all verification succeeds.
    sent=work/'preserved'; sent.write_bytes(b'unchanged')
    for verb in ('object','header','proof'):
        invoke([cc,'dev',verb,work/'input.gy','-o',sent],work,1)
        check(sent.read_bytes()==b'unchanged','exclusive output '+verb)
    # Build one isolated diagnostic compiler. Damage the finished object
    # after encoding, with individual budgets selecting each corruption.
    tree=work/'variant';tree.mkdir()
    copy_compiler(tree)
    file=tree/'src/machine.gy'
    buf=file.read_text('ascii')
    tag='let symbols:i64 = obj_layout(n);'
    check(buf.count(tag)==1,tag)
    code=bytes.fromhex(buffer['hex'])
    changes=[
       (0,232,'call rel32','unexpected_instruction'),
       (0,85,'push','unexpected_instruction'),
       (5,code[5]+1,'je rel32','branch_target'),
       (4,code[4]+1,'jne rel32','branch_target'),
       (code.index(bytes.fromhex('f30f6f07'))+3,4,'movdqu','memory_operand'),
       (code.index(bytes.fromhex('f20f70'))+4,253,'pshuflw','unexpected_instruction'),
       (code.index(bytes.fromhex('0f83'))+2,1,'jae rel32','branch_target'),
       (len(code)-1,144,'unclassified','unexpected_instruction')]
    body=tag+'\n    let budget:i64 = get(obj_meta(export_id(0))+OBJ_LIMIT);\n'
    for i,(off,byte,_,_) in enumerate(changes):
        body+='    if budget == %d { _ = obj_put(%d,(section_word(%d) & 0xffffff00) | %d); }\n'%(400+i,64+off,64+off,byte)
    body+='    if budget == 411 { _ = obj_put(symbols+40,1); }\n'
    body+='    if budget == 412 { _ = obj_put(section_word(40)+72,7); }\n'
    body+='    if budget == 413 { _ = obj_put(section_word(40)+96,1); }\n'
    body+='    if budget == 414 { _ = obj_put(16,4063234); }\n'
    body+='    if budget == 415 { _ = obj_put(symbols+48,1); }\n'
    # Corrupt just the resolved spelling, leaving the symbol record intact.
    for budget,offset in enumerate((9,10,11,14,31,48),416):
        body+='    if budget == %d { let p:i64 = get(obj_meta(export_id(0))+OBJ_SYMBOL)+%d; _ = obj_put(p,section_word(p)^1); }\n'%(budget,offset)
    file.write_bytes(buf.replace(tag,body).encode('ascii'))
    # Hide the whole translation trace, summary and liveness while the
    # structural decoder runs. It must recover the facts on its own.
    contracts=tree/'src/contracts.gy'
    marker='    let status:i64 = bd_walk(id);'
    text=contracts.read_text('ascii')
    check(text.count(marker)==1,marker)
    isolated='''    let probe:i64 = obj_meta(id);
    let saved:i64 = get(probe+OBJ_TRACE_END);
    _ = put(probe+OBJ_TRACE_END,0);
    _ = put(probe+OBJ_BODY,0);
    _ = put(probe+OBJ_STRIDE,0);
    _ = put(probe+OBJ_GROUPS,0);
    _ = put(probe+BUF_INIT,255);
    _ = put(probe+BUF_LIVE,255);
    _ = put(probe+BUF_CALC,255);
    let status:i64 = bd_walk(id);
    _ = put(probe+OBJ_TRACE_END,saved);'''
    contracts.write_bytes(text.replace(marker,isolated).encode('ascii'))
    variant=tree/('damaged'+suffix)
    invoke([cc,'rebuild','-o',variant],tree)
    check(artifact(row,compiler=variant)==artifact(row),'variant control')
    check(artifact(row,'proof',compiler=variant)==artifact(row,'proof'),'byte-only report')
    check(artifact(all_strides,'proof',compiler=variant)==artifact(all_strides,'proof'),'all stride summaries')
    for i,(_,_,instruction,reason) in enumerate(changes):
        s=row.replace('max_bytes: 320','max_bytes: %d'%(400+i))
        for verb in ('object','header','proof'):
            # A legal shuffle that changes arithmetic now fails on its
            # first affected store. With no @spec the separate lowering
            # check must still reject the changed immediate itself.
            if instruction=='pshuflw':
                diag=artifact(s,verb,'S324',variant)['contractFailure']
                check(diag['reason']=='spec_dependency' and diag['instruction']=='movdqu',diag)
                plain=s[s.index('@machine_contract'):]
                r=artifact(plain,verb,'S324',variant)
            else:
                r=artifact(s,verb,'S324',variant)
            detail=r['contractFailure']
            check(detail['reason']==reason and detail['instruction']==instruction and detail['byteWindow'],r)
            check(0<=r['span']['start']<r['span']['end']<=len(s),r)
    artifact(row.replace('max_bytes: 320','max_bytes: 411'),err='S352',compiler=variant)
    for v in range(412,416):
        artifact(row.replace('max_bytes: 320','max_bytes: '+str(v)),err='S352',compiler=variant)
    for v in range(416,422):
        for verb in ('object','header','proof'):
            artifact(row.replace('max_bytes: 320','max_bytes: '+str(v)),verb,'S352',variant)
    print(json.dumps(dict(passed=count,target=host,damagedInstructions=len(changes),damagedSymbols=7,damagedLayouts=4)))
