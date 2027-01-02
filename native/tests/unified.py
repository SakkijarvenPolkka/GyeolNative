"""Mixed .gy modules. Compare executed code, verified symbols and diagnostics."""
from pathlib import Path
from tempfile import TemporaryDirectory
from random import Random
import json,sys,struct
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import ModuleBuilder,root,cc,host,suffix,invoke
from exports import validate_elf

checks=0
def check(ok,why):
    global checks
    if not ok: raise AssertionError(why)
    checks+=1

def mixed(src,layouts,rgba=(),pcm=()):
    compile_one(src,'check')
    report=compile_one(src,'proof')
    obj=compile_one(src,'object')
    validate_elf(obj,report,rgba,pcm=pcm,lanes=layouts)
    hdr=compile_one(src,'header').decode('ascii')
    entries=report['exports']
    check([x['symbol'] for x in entries]==list(layouts)+list(rgba)+list(pcm),report)
    check(' main(' not in hdr and ' fill(' not in hdr,hdr)
    for e in entries: check(' '+e['symbol']+'(' in hdr,hdr)
    native=compile_one(src)
    cross=compile_one(src,target='linux-x64' if host.startswith('windows') else 'windows-x64')
    for path in (native,cross):
        data=path.read_bytes()
        for entry in entries:
            body=bytes.fromhex(entry['hex'])
            check(data.count(body)==1,(path,entry['symbol']))
            start=data.index(body)
            # Bind to a real relative call and an executable segment.
            check(any(data[i]==232 and i+5+struct.unpack_from('<i',data,i+1)[0]==start
                      for i in range(max(start-512,0),start-4)),(path,start))
            if data[:2]==b'MZ':
                off=struct.unpack_from('<I',data,60)[0]
                n=struct.unpack_from('<H',data,off+6)[0]
                tab=off+24+struct.unpack_from('<H',data,off+20)[0]
                segments=[struct.unpack_from('<8sIIIIIIHHI',data,tab+i*40) for i in range(n)]
                check(any(r[4]<=start and start+len(body)<=r[4]+r[3] and r[-1]&0x20000000 for r in segments),path)
            else:
                ph=struct.unpack_from('<Q',data,32)[0]
                num=struct.unpack_from('<H',data,56)[0]
                seg=[struct.unpack_from('<IIQQQQQQ',data,ph+i*56) for i in range(num)]
                check(any(r[0]==1 and r[1]&1 and r[2]<=start and start+len(body)<=r[2]+r[5] for r in seg),path)
    return native,entries

def kernel(name,layout,claim,body):
    return ('@spec { layout: '+layout+' '+claim+' }\n'
            '@machine_contract { target:x86_64 max_bytes:768 max_branches:8 require_simd:true }\n'
            'fn '+name+'(buf:*mut u8, n:usize)->i32 { kernel '+layout+' { '+body+' } }\n')

def gir_calls():
    # Same symbol, same verified bytes and same observable prefix contract.
    source=(root/'examples/ir-call.gir').read_text('ascii')
    entry=work/'caller.gir'
    kernel_file=work/'audio.gy'
    pcm_source=(root/'examples'/'pcm_double.gy').read_text('ascii')
    kernel_file.write_bytes(pcm_source.encode())
    ref=compile_one(pcm_source,'proof')['exports'][0]
    obj=compile_one(pcm_source,'object')
    body=bytes.fromhex(ref['hex'])
    check(body in obj,ref)
    for target in ('windows-x64','linux-x64'):
        entry.write_bytes(source.encode())
        path=work/('caller-'+target+suffix)
        info=invoke([cc,'dev','build-many','-o',path,entry,kernel_file,'--target',target],work)
        data=path.read_bytes()
        check(data.count(body)==1,(target,info))
        pos=data.index(body)
        check(any(data[j]==232 and j+5+struct.unpack_from('<i',data,j+1)[0]==pos
                  for j in range(pos-4)),target)
        if target==host:
            for n,expected in [(18,42),(20,22),(-1,22),(17,22),(0,21),(16,21)]:
                check(invoke([path,str(n)],work).stdout.strip()==str(expected).encode(),(target,n))
    for a,b,error in [('pcm_double','none_here','S349'),('2 3 1','2 2 1','S345'),
                      ('2 3 1','2 1 3','S345'),('2 3 1','1 3','S345'),('2 3 1','2 3 7','S344')]:
        entry.write_bytes(source.replace(a,b).encode())
        info=json.loads(invoke([cc,'dev','check-many',entry,kernel_file],work,1).stdout)
        check(info['code']==error and info['fileIndex']==1 and info['origin']==dict(file=7,start=44,end=52),info)
    entry.write_bytes(source.encode())
    kernel_file.write_bytes(pcm_source.replace('add_sat(','add_wrap(').encode())
    info=json.loads(invoke([cc,'dev','check-many',entry,kernel_file],work,1).stdout)
    check(info['code']=='S324' and info['fileIndex']==2 and info['contractFailure']['sample']==16384,info)
    kernel_file.write_bytes(pcm_source.encode())
    entry.write_bytes(source.replace('at 7','free ptr 3\nat 7').encode())
    path=work/('stale'+suffix)
    invoke([cc,'dev','build-many','-o',path,entry,kernel_file],work)
    check(invoke([path,'18'],work,2).stderr.startswith(b'R007 1007:44:52 '),'stale handle')

def pipeline():
    bmp=(root/'examples/bmp.gy').read_text('ascii')
    _,proof=mixed(bmp,{'bgrx_gray':('u8x4',24)})
    check(proof[0]['spec']['inputLaneMasks']==[7,7,7,8],proof)
    example=(root/'examples/byte_pipeline.gy').read_text('ascii')
    program,rows=mixed(example,{'swap_components':('u8x4',8)})
    check(invoke([program],work).stdout.strip()==b'181','pipeline')
    check(rows[0]['spec']['inputLaneMasks']==[4,2,1,8],rows)
    base=example.split('fn main')[0]
    # The checked export receives the selected data pointer and length,
    # including an unaligned interior window. Reject a count that fits
    # the owner but exceeds this slice before modifying any byte.
    window=base+"""fn main(n:i64)->unit{
        let a=bytes(n+8);
        for i in 0..array_len(a){a[i]=i&255;}
        let v=byte_slice(a,3,3+n);
        assert(swap_components(v,n+4)==1);
        for j in 0..array_len(a){assert(a[j]==(j&255));}
        assert(swap_components(v,n)==0);
        for k in 0..array_len(a){print(a[k]);}
    }"""
    sliced,checked=mixed(window,{'swap_components':('u8x4',8)})
    check(checked[0]['hex']==rows[0]['hex'],'unchanged verified kernel')
    for n in [0,4,12,16,20,32,68,260]:
        want=[x&255 for x in range(n+8)]
        for i in range(3,3+n,4): want[i],want[i+2]=want[i+2],want[i]
        check(list(map(int,invoke([sliced,str(n)],work).stdout.split()))==want,n)
    src=base+"""fn main(n:i64)->i64 {
        let src=bytes(n);
        let dst=bytes(n);
        fill(src,23);
        copy(dst,src);
        copy(dst,dst);
        assert(find(dst,9)==-1);
        assert(swap_components(dst,-1)==1);
        assert(swap_components(dst,n+4)==1);
        assert(swap_components(dst,n)==0);
        return sum(dst);
    }
    """
    prog=compile_one(src)
    for n in [0,4,8,12,16,20,28,32,60,4096,65540]:
        check(invoke([prog,str(n)],work).stdout.strip()==str(23*n).encode(),n)
    p=compile_one("""fn main()->i64 {
        var total:i64 = 0;
        for i in 0..50000 {
            let b=bytes(1024);
            total=total+b[1023];
            b[1023]=255;
        }
        return total;
    }""")
    check(invoke([p],work).stdout.strip()==b'0','zero reused storage')
    # A non-exported body cannot hide a type error in an object build.
    for verb in ('check','build','object','header','proof'):
        invalid=example.replace('return sum(out);','return true;')
        info=compile_one(invalid,verb,'S305')
        check(info['offset']==invalid.index('true;',invalid.index('fn main')),info)
        info=compile_one(example.replace('max_bytes: 224','max_bytes: 8'),verb,'S324')
        check(info['contractFailure']['reason']=='max_bytes',info)
        info=compile_one(example.replace('shuffle(words,2,1,0,3)','shuffle(words,0,1,2,3)'),verb,'S324')
        check(info['contractFailure']['reason']=='spec_dependency',info)
    before=example.index('fn fill')
    # The same declaration is useful in an object without main and
    # when hidden behind a regular helper in another source file.
    check(compile_one(base,'object')==compile_one(example[:before],'object'),'selection')
    a=work/'library.gy'; b=work/'caller.gy'; a.write_bytes(example[:before].encode()); b.write_bytes(example[before:].encode())
    o=work/('linked'+suffix)
    invoke([cc,'dev','build-many','-o',o,a,b],work)
    check(invoke([o],work).stdout.strip()==b'181','two units')

def gir_scalars():
    gy=work/'scalar.gy'
    gy.write_bytes((root/'examples/affine.gy').read_bytes().split(b'fn main')[0])
    entry=work/'scalar.gir'
    source=(root/'examples/ir-affine.gir').read_text('ascii')
    entry.write_bytes(source.encode())
    body=bytes.fromhex(compile_one(gy.read_text('ascii'),'proof')['exports'][0]['hex'])
    for system in ('windows-x64','linux-x64'):
        dest=work/('scalar-'+system+suffix)
        invoke([cc,'dev','build-many','-o',dest,entry,gy,'--target',system],work)
        check(dest.read_bytes().count(body)==1,system)
        if system==host:
            for x in range(32):
                check(int(invoke([dest,str(x)],work).stdout)==4*x+5,x)
            for x in (-1,32,4294967296):
                check(invoke([dest,str(x)],work,2).stderr.startswith(b'R008 1023:8:19 '),x)
    for a,b in [('affine 3 1 2 3','affine 2 1 2'),('imm i64 2','imm u8 2')]:
        entry.write_bytes(source.replace(a,b).encode())
        info=json.loads(invoke([cc,'dev','check-many',entry,gy],work,1).stdout)
        check(info['code']=='S345' and info['origin']==dict(file=23,start=8,end=19),info)
    # Keep the same one-input GIR entry, load signed arguments from two live
    # temporaries, and reuse the original value on the far side of both calls.
    gy.write_bytes(gy.read_bytes()+(root/'examples/signed_offset.gy').read_bytes().split(b'fn main')[0])
    entry.write_text(source.replace('add i64 5 4 1\nret i64 5',
        'imm i64 5 -17\ncall i64 6 signed_offset 2 4 5\nadd i64 7 6 1\nret i64 7'),encoding='ascii')
    dest=work/('composed'+suffix)
    invoke([cc,'dev','build-many','-o',dest,entry,gy],work)
    for x in (0,3,17,31):
        check(int(invoke([dest,str(x)],work).stdout)==x*4-12,x)

def bounds():
    head='fn main()->i64 { let b=bytes(4); '
    for line,err in [
        ('b[-1]=0;','R007'),('b[4]=0;','R007'),('b[0]=-1;','R007'),('b[0]=256;','R007'),
        ('return b[4];','R007'),('return b[-1];','R007'),
        ('return b[9223372036854775807];','R007'),('return b[-9223372036854775808];','R007'),
        ('let c=bytes(-1);','R023'),('let c=bytes(9223372036854775807);','R023')]:
        body=head+line+('}' if line.startswith('return') else 'return 0;}')
        program=compile_one(body)
        check(invoke([program],work,2).stderr.startswith(err.encode()+b' '),line)
    for line,err in [
        ('let r:[]u8=b; r[0]=5;','S304'),('let r:[]u8=b; let w:[]mut u8=r;','S305'),
        ('let a=[b,b];','S305'),('var c=b; c=b;','S304'),('b[false]=1;','S305'),
        ('b[0]=true;','S305'),('let a=bytes(false);','S305')]:
        info=compile_one(head+line+'return 0;}','check',err)
        if 'w:[]mut' in line: check((info['expected'],info['actual'])==('[]mut u8','[]u8'),info)
    for prefix,err in [
        ('fn bad(b:[]u8)->[]u8{return b;}','S334'),
        ('fn bad()->[]mut u8{return bytes(4);}','S334'),
        ('fn bad(b:[]u8)->unit{b[0]=1;}','S304'),
        ('struct Bad { p:[]mut u8 }','S328'),
        ('fn bad(b:[]mut u8)->unit{b[1]=1;}fn g(r:[]u8)->unit{bad(r);}','S305')]:
        compile_one(prefix+'fn main()->i64{return 0;}','build',err)
    # Original UTF-8 byte intervals survive kernel and byte service failures.
    def mapped(src,word):
        lo=src.encode().index(word.encode())
        return '//%%gy1 1\n//%% %d %d 12 33 42\n'%(lo,lo+len(word.encode()))+src
    src='// \uacb0\n'+head+'b[4]=10;return 0;}'
    trap=invoke([compile_one(mapped(src,'['))],work,2)
    check(trap.stderr.startswith(b'R007 1012:33:42 '),trap.stderr)
    source=(root/'examples/byte_pipeline.gy').read_text('ascii').replace('224','20')
    for cmd in ('check','build','object','proof','header'):
        info=compile_one(mapped(source,'max_bytes'),cmd,'S324')
        check(info.get('origin')==dict(file=12,start=33,end=42),info)

def channel_maps():
    # The oracle has no dependency on compiler expression or byte evaluators.
    rng=Random(201912)
    cases=[]
    p='let p=widen(buf); '
    cases.append(('bits85','u8','each:add(band(x,85),42)',
                  p+'return pack_sat(add_wrap(and_bits(p,splat(85)),splat(42)));',8,
                  lambda a:[(a[0]&85)+42]))
    cases.append(('swap2','u8x2','lanes:[x1,x0]',
                  p+'return pack_sat(shuffle(p,1,0));',8,lambda a:a[::-1]))
    cases.append(('tone','u8x4','lanes:['+('div(add(mul(x,x),127),255),'*3)+'x]',
                  p+'let sq=mul_lo(p,p); let y=mul_hi(add_wrap(sq,splat(128)),splat(257));'
                  'let mask=lane(3,255); let rgb=and_bits(y,xor_bits(splat(65535),mask));'
                  'return pack_sat(or_bits(rgb,and_bits(p,mask)));',8,
                  lambda a:[(x*x+127)//255 for x in a[:3]]+a[3:]))
    cases.append(('blend','u8x4','each:div(add(add(mul(x,x3),mul(sub(255,x3),32)),127),255)',
                  p+'let a=shuffle(p,3,3,3,3); let left=mul_lo(p,a);'
                  'let right=mul_lo(sub_wrap(splat(255),a),splat(32));'
                  'return pack_sat(mul_hi(add_wrap(add_wrap(left,right),splat(128)),splat(257)));',16,
                  lambda a:[(x*a[3]+32*(255-a[3])+127)//255 for x in a]))
    cases.append(('addwords','u16','each:min(65535,add(x,50000))',
                  'return add_sat(load(buf),splat(50000));',16,lambda a:[min(65535,a[0]+50000)]))
    cases.append(('stereo','i16x2','lanes:[x1,x0]',
                  'return shuffle(load(buf),1,0);',16,lambda a:a[::-1]))
    cases.append(('reverse','u16x4','lanes:[x3,x2,x1,x0]',
                  'return shuffle(load(buf),3,2,1,0);',16,lambda a:a[::-1]))
    cases.append(('negative','i16','each:max(sub(0,32768),min(32767,sub(0,x)))',
                  'return sub_sat(splat(0),load(buf));',16,lambda a:[min(32767,-a[0])]))
    cases.append(('bounded','i16x4','each:min(32767,add(x,250))',
                  'return add_sat(load(buf),splat(250));',16,lambda a:[min(32767,x+250) for x in a]))
    for name,layout,claim,body,bits,reference in cases:
        signed=layout.startswith('i')
        width=1 if layout.startswith('u8') else 2
        count=int(layout.split('x')[1]) if 'x' in layout else 1
        stride=width*count
        src=kernel(name,layout,claim,body)
        # Execute lengths exercising a zero path, full loads, tails and
        # repeated iterations. Source bytes are deliberately uncorrelated.
        source=src+'fn main(n:i64)->unit { let data=bytes(n); for i in 0..n { data[i]=(i*61+i*i*23+197)%256; }'
        source+='assert('+name+'(data,n)==0); for i in 0..n { print(data[i]); } }'
        program,entry=mixed(source,{name:(layout,bits)})
        s=entry[0]['spec']
        for size in (0,stride,16,16+stride,32+3*stride,256+stride*rng.randrange(1,6)):
            data=bytes((i*61+i*i*23+197)%256 for i in range(size))
            values=[int.from_bytes(data[k:k+width],'little',signed=signed) for k in range(0,size,width)]
            target=b''.join(v.to_bytes(width,'little',signed=signed)
                            for i in range(0,len(values),count) for v in reference(values[i:i+count]))
            got=bytes(map(int,invoke([program,str(size)],work).stdout.split()))
            check(got==target,(name,size,got[:24],target[:24],s))
    return len(cases)

def byte_lifetimes():
    # 4K RGBA buffers individually fit, two live ones must not.
    head='fn main(n:i64)->i64{var total=0;'
    first='let a=bytes(n);a[0]=7;a[n-1]=8;'
    second='let b=bytes(n);assert(b[0]==0);assert(b[n-1]==0);b[0]=5;'
    for before,want in [
        (first+'total=total+a[0];',12),
        ('if true{'+first+'total=total+a[n-1];}',13),
        (first+'let alias:[]u8=a;total=total+alias[0];',12),
        ('vec t:i64;for i in 0..3{'+first+'vec_push(t,a[0]);}total=total+t[2];',12),
        ('for i in 0..2{if true{'+first+'total=total+a[0];}let x=bytes(n);total=total+x[0];}',19)]:
        exe=compile_one(head+before+second+'return total+b[0];}')
        for n in (9,33177600):
            check(int(invoke([exe,str(n)],work).stdout)==want,(before,n))
    for alias,read in [('','a[0]'),('let c:[]u8=a;','c[0]'),('let t=a;let c:[]u8=t;','c[0]')]:
        exe=compile_one(head+first+alias+second+'return b[0]+'+read+';}')
        check(int(invoke([exe,'9'],work).stdout)==12,alias)
        check(int(invoke([exe,'33177600'],work).stdout)==12,alias)
    # Lifetime uses resolve to one declaration, even in nested scopes,
    # after an unrelated member access or a later declaration of its name.
    for field in ('buf','other'):
        src=f'struct Box{{{field}:i64}}\nfn main(n:i64)->i64{{let buf=bytes(n);buf[0]=1;'
        src+=f'let x=buf[0];let next=bytes(n);let s=Box(41);return x+next[0]+s.{field};}}'
        exe=compile_one(src)
        check(int(invoke([exe,'20000000'],work).stdout)==42,field)
    src=head+'if true{'+first+'total=a[0];'+second+'total=total+b[0];}let a=bytes(1);return total+a[0];}'
    check(int(invoke([compile_one(src),'20000000'],work).stdout)==12,src)
    # A call or indexed write is a use, even at the end of a long body
    # whose IR is truncated. The first allocation must remain live.
    for use in ('total=read(a);','a[0]=2;','for i in 0..a[0]{total=total+1;}'):
        src='fn read(a:[]u8)->i64{return a[0];}'+head+first+'total=total+1;'*1100+second+use+'return b[0];}'
        exe=compile_one(src)
        check(int(invoke([exe,'20000000'],work).stdout)==5,use)
        check(int(invoke([exe,'9'],work).stdout)==5,use)
    # A younger allocation may expire earlier. The older borrowed bytes
    # still belong to the outer activation and retain their contents.
    src='fn use(p:[]u8,n:i64)->i64{let x=bytes(n);x[0]=2;return p[0]+x[0];}'+head+first
    src+='let tmp=bytes(1300);let other=a;tmp[0]=8;total=total+tmp[0];'
    src+='for i in 0..6{let d=bytes(40);d[0]=1;total=total+d[0]+use(other,825);}return total+a[n-1];}'
    exe=compile_one(src)
    check(int(invoke([exe,'33177600'],work).stdout)==8+6*(1+7+2)+8,src)
    # Early exits must rewind bytes without discarding an escaping vector.
    # Unbound allocations given to calls stay live across later arguments.
    use='fn take(p:[]mut u8)->i64{p[0]=3;return p[0];}'
    pair='fn pair(p:[]mut u8,q:[]mut u8,z:i64)->i64{p[0]=4;q[0]=5;return p[0]+q[0]+z;}'
    wide='fn wide(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64,g:i64,h:i64,p:[]mut u8)->i64{p[0]=8;return p[0]+h;}'
    for prefix,body,want in [
        ('','vec v:i64;for i in 0..5{let a=bytes(n);a[0]=i;vec_push(v,a[0]);if i<4{continue;}break;}total=v[3]+v[4];',7),
        (use,'total=take(bytes(n))+take(bytes(n));',6),
        (use+pair,'total=pair(bytes(40),bytes(35),take(bytes(n)))+take(bytes(n));',15),
        (wide,'total=wide(0,1,2,3,4,5,6,7,bytes(n))+array_len(bytes(n))-n;',15),
        ('','total=array_len(bytes(n))+array_len(bytes(n))-2*n;',0)]:
        exe=compile_one(prefix+head+body+second+'return total+b[0];}')
        check(int(invoke([exe,'33177600'],work).stdout)==want+5,body)
    exe=compile_one(pair+head+'return pair(bytes(n),bytes(n),0);}')
    check(int(invoke([exe,'33177600'],work).stdout)==9,'temporary arguments')
    # A growing vector must not invalidate an independent byte view.
    for code in ['vec t:i64;vec_push(t,1);let a=bytes(n);return t[0]+a[0];',
                 'let a=bytes(n);vec t:i64;vec_push(t,1);return t[0]+a[0];']:
        exe=compile_one(head+code+'}')
        check(int(invoke([exe,'33554424'],work).stdout)==1,code)
        check(int(invoke([exe,'33177600'],work).stdout)==1,code)

def timing_controls():
    from link_kernels import timing
    # Alternating order reverses the first-run penalty. Block medians
    # must survive both machine-wide drift and an isolated slow pair.
    def paired(blocks):
        data=dict(blockSize=16,order=[0,1,1,0]*36,gyeolTicks=[],intrinsicTicks=[])
        for i,k in enumerate(data['order']):
            scale=1000*(i+1)
            data['gyeolTicks'].append(scale*blocks[i//16]*(1+k))
            data['intrinsicTicks'].append(scale*100*(2-k))
        data['gyeolTicks'][0]*=100
        return data
    for ratios,verdict in [([105]*9,'within'),([120]*9,'over'),([110]*5+[125]*4,'inconclusive')]:
        result=timing(paired(ratios))
        check(result['outcome']==verdict and abs(result['median']-ratios[0]/100)<1e-8,result)
    bad=paired([100]*9)
    bad['order'][0]=bad['order'][1]
    try: timing(bad)
    except RuntimeError: check(True,'imbalanced pair rejected')
    else: check(False,'ambiguous order accepted')

with TemporaryDirectory(dir=root/'build',prefix='unified-') as tmp:
    work=Path(tmp)
    compile_one=ModuleBuilder(work,check)
    timing_controls()
    byte_lifetimes()
    pipeline()
    gir_calls()
    gir_scalars()
    bounds()
    cases=channel_maps()
    print(json.dumps(dict(passed=checks,layouts=cases,host=host)))
