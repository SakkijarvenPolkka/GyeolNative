"""Optional C and C++ consumers. Run from the native source tree.

On Windows pass --zig PATH_TO_PORTABLE_ZIG_EXE. The ELF functions are
included byte for byte in test-only COFF sections. Both the object bytes
and the final linked code are checked. Linux links the original .o directly.
This harness, its compiler and the C runtimes never enter a Gyeol rebuild.
"""
import argparse, json, os, platform, re, statistics, struct, subprocess, sys
from hashlib import sha256
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from exports import validate_elf
from variants import root, cc, win, invoke

def check(ok,msg):
    if not ok: raise RuntimeError(msg)

def digest(path): return sha256(path.read_bytes()).hexdigest()

def execute(args,ok=True,timeout=300):
    p=subprocess.run(args,cwd=out,env=env,stdout=subprocess.PIPE,
                     stderr=subprocess.PIPE,input=b'',timeout=timeout)
    if ok: check(p.returncode==0,(args,p.returncode,p.stderr[-1800:]))
    return p

def verify_linux(file,records):
    data=file.read_bytes()
    h=struct.unpack_from('<16sHHIQQQIHHHHHH',data)
    check(h[0][:7]==b'\x7fELF\x02\x01\x01' and h[1] in (2,3) and h[2]==62,file)
    sections=[struct.unpack_from('<IIQQQQIIQQ',data,h[6]+i*64) for i in range(h[12])]
    def raw(s): return data[s[4]:s[4]+s[5]]
    symbols={}
    for s in sections:
        if s[1]!=2: continue
        names=raw(sections[s[6]])
        for key,info,other,idx,addr,size in struct.iter_unpack('<IBBHQQ',raw(s)):
            if 0<idx<len(sections) and info==18 and size:
                name=names[key:names.index(b'\0',key)].decode('ascii','replace')
                dst=sections[idx]
                if (dst[2]&6)==6 and not (dst[2]&1):
                    start=addr-dst[3]
                    symbols[name]=raw(dst)[start:start+size]
    for f in records:
        check(symbols.get(f['symbol'])==bytes.fromhex(f['hex']),(file,f['symbol']))
    return len(records)

def verify_win(file,records,pe):
    data=file.read_bytes()
    base=struct.unpack_from('<I',data,60)[0]+4 if pe else 0
    if pe: check(data[base-4:base]==b'PE\0\0',file)
    machine,n,_,_,_,opt,_=struct.unpack_from('<HHIIIHH',data,base)
    check(machine==0x8664,file)
    text=[]
    for i in range(n):
        s=struct.unpack_from('<8sIIIIIIHHI',data,base+20+opt+40*i)
        if s[-1]&0x20000000 and not (s[-1]&0x80000000):
            text.append(data[s[4]:s[4]+s[3]])
    for f in records:
        check(any(bytes.fromhex(f['hex']) in section for section in text),(file,f['symbol']))
    return len(records)

def linker_input(obj, report):
    if not win:
        return obj
    # The assembly must change when its input changes. Some assemblers
    # cache an unchanged .incbin directive across different object files.
    data=obj.read_bytes()
    lines=['.text']
    for f in report['exports']:
        name=f['symbol']
        check(re.fullmatch('[a-zA-Z][a-zA-Z0-9_]*',name),name)
        lines+=['.p2align 4','.globl '+name,name+':']
        start=f['offset']
        body=data[start:start+f['proof']['bytes']]
        for pos in range(0,len(body),16):
            lines.append('.byte '+','.join(map(str,body[pos:pos+16])))
    asm = obj.with_suffix('.S')
    asm.write_bytes(('\n'.join(lines)+'\n').encode('ascii'))
    return asm

def artifact(label,source,*,verified=(),signed=(),lanes=None,results=None):
    p=out/(label+'.gy')
    p.write_bytes(source.encode('ascii'))
    for verb,ext in [('object','o'),('header','h'),('proof','json')]:
        invoke([cc,verb,p,'-o',out/(label+'.'+ext)],out,timeout=300)
    report=json.loads((out/(label+'.json')).read_bytes())
    obj=out/(label+'.o')
    validate_elf(obj.read_bytes(),report,verified,pcm=signed,lanes=lanes,results=results)
    if win:
        asm = linker_input(obj,report)
        execute(cmd+['-target','x86_64-windows-gnu','-c',asm.name,'-o',label+'.obj'])
        verify_win(out/(label+'.obj'),report['exports'],False)
    return report['exports']

def consume(name,source,inputs,debug=False,timeout=300):
    groups=[r for x in inputs for r in records[x]]
    is_cpp=source.suffix=='.cpp'
    flags=['-O3','-msse2','-mno-avx','-std='+('c++17' if is_cpp else 'c11'),'-I.']
    if debug: flags+=['-DGYEOL_DEBUG']
    result={}
    for windows in ([True,False] if win else [False]):
        target='x86_64-windows-gnu' if windows else 'x86_64-linux-musl'
        suffix='.obj' if windows else '.o'
        exe=out/(name+('.exe' if windows else '-linux'))
        unit=name+'-caller'+suffix
        if zig:
            compiler=cmd+['-target',target]
            cpu=['-mcpu=x86_64']
        else:
            compiler=['c++' if is_cpp else 'cc']
            cpu=['-march=x86-64']
        execute(compiler+flags+cpu+['-c',source,'-o',unit])
        libs=['-lpsapi'] if windows and name=='rgba' else []
        execute(compiler+[unit]+[x+suffix for x in inputs]+libs+['-o',exe])
        if windows: matched=verify_win(exe,groups,True)
        else: matched=verify_linux(exe,groups)
        meta=dict(codeMatches=matched,sha256=digest(exe),executed=windows==win)
        if windows==win:
            data=json.loads(execute([exe],timeout=timeout).stdout)
            if debug:
                failed=execute([exe,'out-of-range'],False)
                check(failed.returncode in (-4,0xc000001d,-1073741795),('unexpected debug status',failed.returncode))
                data['debugTrap']=True
            result.update(data)
        result['windows' if windows else 'linux']=meta
    return result

def native_mutations():
    """Replay the structurally accepted variants in batches of ELF symbols."""
    from tempfile import TemporaryDirectory
    import spec_mutations
    inputs=[]; entries=[]; includes=[]; pending=[]
    def flush():
        if not pending: return
        key='variant'+str(len(inputs))
        functions=artifact(key,''.join(row[1] for row in pending))
        records[key]=functions
        check(len(functions)==len(pending),key)
        for fn,(tag,_,obj) in zip(functions,pending):
            # Compare against the original single-symbol ELF. Only the
            # function name and linked address may change between exports.
            code=bytes.fromhex(fn['hex'])
            check(fn['symbol']==tag and code==obj[64:64+len(code)],tag)
        includes.append(f'#include "{key}.h"')
        inputs.append(key)
        pending.clear()

    def collect(tag,source,obj,kind,d):
        body=source.replace('fn premultiply_rgba8(',f'fn {tag}(')
        pending.append((tag,body,obj))
        vals=[0]*5
        if kind=='spec_mismatch':
            vals=[d[k] for k in ('pathBytes','outputByte','c','a','actual')]
        line=','.join(map(str,[int(kind=='accepted')]+vals))
        entries.append(f'    {{{tag},"{tag}",{line}}},')
        if len(pending)==28:flush()

    with TemporaryDirectory(dir=out,prefix='single-') as folder:
        metrics=spec_mutations.check(Path(folder),collect)
        flush()
    header=includes+['static const Variant variants[] = {']+entries+['};']
    (out/'variants.h').write_bytes(('\n'.join(header)+'\n').encode('ascii'))
    result=consume('variants',root/'tests/check_variants.c',inputs)
    check(result['executed']==len(entries),result)
    result['replay']=metrics
    return result

def timing(sample):
    """Preserve all pairs and report dispersion, including an inconclusive result."""
    g,c,order=sample['gyeolTicks'],sample['intrinsicTicks'],sample['order']
    width=sample['blockSize']
    check(width==16 and len(g)==len(c)==len(order)==9*width and min(g+c)>0,'timing sample')
    check(all(sorted(order[i:i+2])==[0,1] for i in range(0,len(order),2)),'unbalanced timing')
    # A common slowdown within a pair cancels in the ratio. A consistent
    # first/second penalty cancels in the geometric mean of the two orders.
    pairs=[x/y for x,y in zip(g,c)]
    blocks=[]
    for i in range(0,len(pairs),width):
        first,second=[statistics.median(pairs[j] for j in range(i,i+width) if order[j]==k)
                      for k in (0,1)]
        blocks.append((first*second)**0.5)
    q1,mid,q3=statistics.quantiles(blocks,n=4,method='inclusive')
    return dict(blocks=blocks,median=mid,q1=q1,q3=q3,limit=1.15,
                outcome='within' if q3<=1.15 else 'over' if q1>1.15 else 'inconclusive')

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--zig',type=Path,required=win)
    cli.add_argument('--out',type=Path,required=True)
    cli.add_argument('--mutations',action='store_true',help='also execute every structurally valid RGBA8 mutation')
    cli.add_argument('--all-pixels',action='store_true',help='long check of every 32-bit RGBA value in all seven positions')
    cli.add_argument('--luma',action='store_true',help='compile and execute a three-input 24-bit proof')
    opts=cli.parse_args()
    out=opts.out.resolve()
    out.mkdir(exist_ok=False,parents=True)
    zig=opts.zig.resolve() if opts.zig else None
    env=os.environ.copy()
    cmd=[zig,'cc'] if zig else ['cc']
    if zig:
        for variable,folder in [('ZIG_GLOBAL_CACHE_DIR','global-cache'),('ZIG_LOCAL_CACHE_DIR','local-cache'),
                                ('TEMP','tmp'),('TMP','tmp')]:
            local=out.parent/folder
            local.mkdir(exist_ok=True)
            env[variable]=str(local)
    compiler=execute(cmd+['--version']).stdout.decode().splitlines()[0]
    src=(root/'examples/premul.gy').read_text('ascii')
    wrong=src.replace('fn premul(','fn premul_bad(').replace('psrlw xmm4, 8','psrlw xmm4, 9')
    expr=(root/'examples/premul_expr.gy').read_text('ascii')
    row=(root/'examples/premultiply_rgba8.gy').read_text('ascii')
    widths=(root/'examples/widths.gy').read_text('ascii')
    import pcm
    records={'leaf3':artifact('leaf3',src+wrong+expr),
             'rgba8':artifact('rgba8',row,verified={'premultiply_rgba8'}),
             'pcm':artifact('pcm',pcm.module,signed=pcm.verified),
             'affine':artifact('affine',(root/'examples/affine.gy').read_text('ascii'),results={'affine':65536}),
             'offset':artifact('offset',(root/'examples/signed_offset.gy').read_text('ascii'),results={'signed_offset':65536}),
             'widths':artifact('widths',widths)}
    plain=consume('scalar',root/'tests/check_scalar.c',['affine','offset'],True)
    check(plain['comparisons']==131072 and plain['mismatches']==0,plain)
    leaf=consume('leaf',root/'tests/check_leaf.cpp',['leaf3'],True)
    widths=consume('width',root/'tests/check_width.c',['widths','rgba8'])
    signed=consume('pcm16',root/'tests/check_pcm.c',['pcm'])
    check(signed['mismatches']==0 and signed['controlDifferences']==32768*15,signed)
    rgba=consume('rgba',root/'bench/rgba.cpp',['rgba8'])
    g=rgba['gyeolTicks']; c=rgba['intrinsicTicks']; hz=rgba['frequency']
    med=statistics.median
    comparison=timing(rgba)
    summary=dict(host=platform.system(),cpu=platform.processor(),isa='x86-64 SSE2',
        flags='-O3 -msse2 -mno-avx',callerCompiler=compiler,seedSHA256=digest(cc),
        objects={n:digest(out/(n+'.o')) for n in records},scalar=plain,leaf=leaf,widths=widths,pcm16=signed,rgba=rgba,
        gyeolMedianMs=1000*med(g)/hz,cppMedianMs=1000*med(c)/hz,medianRatio=med(g)/med(c),
        pairedRatio=med(x/y for x,y in zip(g,c)),timing=comparison,payloadGBperSecond=rgba['frameBytes']*hz/med(g)/1e9)
    if opts.luma:
        for key,file,name,bits in [('pipeline','byte_pipeline','swap_components',8),('luma','luma','gray',24)]:
            text=(root/'examples'/(file+'.gy')).read_text('ascii')
            records[key]=artifact(key,text,lanes={name:('u8x4',bits)})
            summary['objects'][key]=digest(out/(key+'.o'))
        wide=consume('luma-check',root/'tests/check_luma.c',['pipeline','luma'])
        check(wide['comparisons']==7*2**24 and wide['mismatches']==0,wide)
        summary['luma']=wide
    if opts.all_pixels:
        full=consume('pixels',root/'tests/check_pixels.c',['rgba8'],timeout=1800)
        check(full['distinctPixels']==2**32 and full['comparisons']==7*2**32 and full['mismatches']==0,full)
        summary['allPixels']=full
    if opts.mutations: summary['mutations']=native_mutations()
    (out/'measurements.json').write_bytes((json.dumps(summary,indent=2)+'\n').encode('ascii'))
    print(json.dumps(dict(ok=True,leafErrors=leaf['asmErrors'],mutant=leaf['mutantErrors'],
        scalar=plain,pcm16=signed,expressionErrors=leaf['exprErrors'],widthTests=widths['cWidthCases'],rgbaErrors=rgba['mismatches'],
        debugTrap=leaf['debugTrap'],native=summary['host'],linuxMatched=rgba['linux']['codeMatches'],
        linuxRan=rgba['linux']['executed'],ratio=comparison['median'],timing=comparison,luma=summary.get('luma'),allPixels=summary.get('allPixels'),mutations=summary.get('mutations'))))
