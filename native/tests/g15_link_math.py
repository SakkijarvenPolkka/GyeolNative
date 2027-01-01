"""Exercise the real checked-size functions without allocating gigabyte images.

Extract complete declarations byte-for-byte from the specified native/src
directories and compile a small public Gyeol caller. Separate source trees are
supported during integration. The independent oracle uses Python integers.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from g15_binary_formats import GIB, REL32, SPAN, PE_SPAN, align, boundary_vectors, check

ROOT = Path(__file__).resolve().parents[1] / 'src'
S64 = (1 << 63)-1


def select(data, name):
    # Only top-level scalar helpers with complete bodies. Refuse duplicates.
    matches = list(re.finditer(rb'^(?:const|fn) '+name.encode()+rb'\b', data, re.M))
    check(len(matches)==1, 'missing or ambiguous declaration', name)
    start = matches[0].start()
    if data.startswith(b'const', start):
        end = data.index(b';', start)+1
    else:
        depth = 1
        end = data.index(b'{', start)+1
        while depth:
            if data[end:end+2] == b'//':
                end = data.index(b'\n', end)
            check(data[end] != 34, 'not a pure arithmetic declaration', name)
            depth += (data[end] == 123) - (data[end] == 125)
            end += 1
    return data[start:end]


def extract(args):
    declarations = []
    inputs = {}
    for role, root, file, names in [
        ('schema', args.schema, 'arena.gy',
         'K_LAYOUT_BYTES arena_fits arena_end arena_grow'),
        ('emitter', args.emitter, 'host_scan.gy', 'hs_round'),
        ('emitter', args.emitter, 'host_data.gy',
         'APP_TEXT_SIZE APP_WORK_RVA app_text_bytes app_text_delta app_layout_delta app_elf_delta'),
        ('emitter', args.emitter, 'word_x64.gy', 'x64_wide x64_rel32'),
        ('linker', args.linker, 'link.gy', 'link_u32 link_align link_status link_table_bytes'),
        ('linker', args.linker, 'gir_read.gy', 'G_LINK_HEAD gir_link_end')]:
        source = (root/file).read_bytes()
        selection = {}
        for name in names.split():
            declaration = select(source, name)
            declarations.append(declaration)
            selection[name] = sha256(declaration).hexdigest()
        inputs[role+'/'+file] = dict(fileSHA256=sha256(source).hexdigest(), functions=selection)
    return inputs, b'\n'.join(declarations)


def vectors():
    oracle = boundary_vectors()
    for row in oracle['codeBytes']:
        n = row['length']
        if n <= S64:
            yield 'link_status', (n, 0, 0), 0 if row['withinQuota'] else 411
    for row in oracle['layout']:
        values = row['text'], row['dataAndGaps'], row['constants']
        if max(values) <= S64:
            yield 'link_status', values, 0 if row['withinQuota'] else 411
    for row in oracle['signedAllocation']:
        values = row['base'], row['count'], row['width'], S64
        yield 'arena_end', values, -1 if row['end'] is None else row['end']
    for row in oracle['rel32']:
        yield 'x64_rel32', (row['nextIP'],row['target']), row['fits']
    for site, target in [(S64, 0), (0, S64), (-1, 0), (0, -1), (S64, S64),
                         (S64, S64-REL32), (S64, S64-REL32-1)]:
        yield 'x64_rel32', (site,target), min(site,target)>=0 and -REL32 <= target-site < REL32
    for row in oracle['fieldWidths']:
        if row['signed64']:
            yield 'link_u32', (row['n'],), row['unsigned32']
    for code in (-1025, -1, 0, 1, 511, 512, 513, GIB-1, GIB, GIB+1, REL32, REL32+1, PE_SPAN, 1<<32, S64-4095, S64-4094, S64-1024):
        text = align(code,512) if 0 <= code <= SPAN-1024 else -1
        slide = max(0,align(code,4096)-(4<<20)) if text>=0 and align(code,4096)<=SPAN else -1
        yield 'app_text_bytes', (code+1024,), text
        yield 'app_text_delta', (code+1024,), slide
    for limit in (4<<20, 64<<20, GIB, REL32, PE_SPAN-1024, SPAN-4095, SPAN-1025):
        for d in (-1, 0, 1):
            code = limit+d
            text = align(code,512) if code <= SPAN-1024 else -1
            yield 'app_text_bytes', (code+1024,), text
            # P37 reserves 193 pages between .rdata and .reloc for .pdata.
            reserve = 193*4096
            aligned = align(code,4096)
            slide = max(0,aligned-(4<<20))
            for entries in (0, reserve//12, reserve//12+1, PE_SPAN//12+1, SPAN//12-512, SPAN//12, SPAN//12+1):
                pdata = align(12*entries,4096)
                size = slide+max(0,pdata-reserve)
                expected = size if max(aligned,pdata,size)<=SPAN else -1
                yield 'app_layout_delta', (code+1024, entries), expected
            for imports in (0,1,1<<32,SPAN//8,SPAN):
                need = aligned+align(imports*8,4096)
                expected = max(slide,need-(4997120-4096)) if need<=SPAN else -1
                yield 'app_elf_delta', (code+1024, imports), expected
    last_page = (SPAN//4096)*512
    for value in (-1,0,1,511,512,513,REL32//8+1,last_page-1,last_page,last_page+1,SPAN//8,SPAN//8+1,S64):
        padded = max(4096,align(value*8,4096)) if value >= 0 else -1
        yield 'link_table_bytes', (value,), padded if padded<=SPAN else -1
    for base,size in ((GIB,GIB-1),(GIB,GIB),(GIB,GIB+1),(GIB,SPAN-GIB),(GIB,SPAN-GIB+1),(-1,0),(SPAN,-1),(S64,1),(1,S64)):
        yield 'arena_end', (base,size,1,SPAN), base+size if min(base,size)>=0 and base+size<=SPAN else -1
    for n,step,cap in ((S64,1,S64),(S64,2,S64),(SPAN-1,4096,SPAN),(PE_SPAN+1,4096,SPAN),
                       (0,0,S64),(-1,512,SPAN),(1,S64,S64)):
        top = (n+step-1)//step*step if step>0 else -1
        yield 'link_align', (n,step,cap), top if n>=0 and top<=cap else -1
    for n,step in ((-1,512),(0,512),(1,1),(511,512),(512,512),(513,512),
                   (GIB-1,512),(PE_SPAN+1,4096),((1<<32)-1,4096),(1,0),(1,-1),
                   (S64-1,2),(S64,2),(S64,1),(S64,S64),(S64-1,S64)):
        value = (n+step-1)//step*step if n>=0 and step>0 else -1
        yield 'hs_round', (n,step), value if value<=S64 else -1
    for cap,need,limit in ((0,0,GIB),(0,1,GIB),(1024,1025,GIB),(1<<22,(1<<22)+1,GIB),
                           (GIB,GIB+1,GIB),(S64-1,S64,S64),(-1,0,GIB),(1,-1,GIB)):
        if not 0<=need<=limit or not 0<=cap<=limit:
            expected = -1
        elif need <= cap:
            expected = cap
        else:
            start = max(cap,1)
            expected = min(limit, start << ((need-1)//start).bit_length())
        yield 'arena_grow', (cap,need,limit), expected
    for r,t in ((1,1),(PE_SPAN,1),(1<<32,1),((1<<32)-1,(1<<32)-1),(1,1<<32),(-1,1),(0,1)):
        for d in (0,1):
            size = 16+r+t+d
            valid = 0 < r < 1<<32 and 0 < t < 1<<32 and d==0
            yield 'gir_link_end', (r,t,size), 16+r if valid else -1


def encoded_fields(cc, out, source):
    # Only the write sink and its current address are supplied by this test.
    # Use the emitter's signed guard, relative arithmetic and byte writer.
    names = ['x64_wide','x64_rel32','x64_relative','x64_le']
    code = b'\n'.join(select(source,name) for name in names)
    results = []
    for i,pc in enumerate(((1<<32)-4, S64-4, S64-3, -1)):
        stub = ('fn x64_pc()->i64{return '+str(pc)+';}\n'
                'fn x64_byte(x:i64)->i64{print(x);return x;}\n'
                'fn main(dest:i64)->unit{_ = x64_relative(dest);}').encode()
        src = out/('field%d.gy'%i)
        src.write_bytes(code+b'\n'+stub+b'\n')
        dest = src.with_suffix('.exe' if sys.platform=='win32' else '.bin')
        proc = subprocess.run([cc,'build',src,'-o',dest],capture_output=True,timeout=60)
        check(proc.returncode==0 and not proc.stderr and json.loads(proc.stdout)['ok'],
              'field probe build', proc.stdout[:250])
        targets = [-1, 0, S64]
        if i==0:
            targets.extend(row['target'] for row in boundary_vectors()['rel32'])
        if i==1:
            targets.extend([S64-REL32,S64-REL32-1])
        for target in dict.fromkeys(targets):
            p = subprocess.run([dest,str(target)],capture_output=True,timeout=15)
            check(p.returncode==0 and not p.stderr,'field probe failed',p.stderr[:200])
            observed = [int(x) for x in p.stdout.splitlines()]
            d = target-(pc+4)
            valid = 0<=pc<=S64-4 and target>=0 and -REL32<=d<REL32
            expected = list(d.to_bytes(4,'little',signed=True)) if valid else [-1]
            results.append(dict(fieldPosition=pc,target=target,expected=expected,actual=observed))
    return dict(sourceSHA256=sha256(source).hexdigest(), declarationsSHA256=sha256(code).hexdigest(),
                checks=results)


def application_limits(args, cc, out, helpers, inputs):
    """Run the real final layout check with small synthetic arena records."""
    declarations = []
    for role, root, file, names in [
            ('schema', args.schema, 'arena.gy',
             'C_ARRAY_POOL_TOP C_ELF_MODE C_HOST_KIND C_LINK_DELTA C_NEXT_ENTRY C_RESOLVE_PASS '
             'C_PLACED_TEXT C_PLACED_WORK C_PLACED_POOL C_PLACED_TABLES C_PLACED_END'),
            ('emitter', args.emitter, 'host_data.gy', 'APP_STORAGE APP_ELF_TEXT'),
            ('linker', args.linker, 'link.gy', 'link_pool link_measure link_application rel_jump link_quad')]:
        data = (root/file).read_bytes()
        previous = inputs[role+'/'+file]
        check(sha256(data).hexdigest()==previous['fileSHA256'], 'source changed', file)
        for name in names.split():
            declaration = select(data,name)
            previous['functions'][name] = sha256(declaration).hexdigest()
            declarations.append(declaration)
    module = helpers+b'\n'+b'\n'.join(declarations)
    # Capture writes to the section, and the actual diagnostic call. Do not
    # allocate the requested image or replace any of the linker's arithmetic.
    sink = b"""
fn put(cell:i64,value:i64)->i64 {print(cell);print(value);return value;}
fn write_word(at:i64,value:i64)->i64 {
    print(at);print(value&4294967295);return 0;
}
fn fault(number:i64,position:i64)->i64 { print(number);print(position);return -1; }
fn main(op:i64,at:i64,origin:i64,dest:i64)->i64 {
    if op==1 { return rel_jump(at,origin,dest); }
    if op==2 { return link_quad(at,dest); }
    return link_application();
}
"""
    checks = []
    for linux in (0,1):
        # Actual P37 application mapping before code growth, including work
        # and the ELF prelude. The first lookup table is page aligned.
        base = 41713664 + linux * 28672
        slide = GIB - (4 << 20)
        # Both writers receive signed i64 records. Only the PE writer
        # requires a serialized DWORD size. Exercise both sides of 4 GiB.
        limit = SPAN if linux else PE_SPAN
        words = ((limit-base-slide)//4096)*512
        limits = [(GIB, slide, words+x) for x in (-512,0,1)]
        limits += [(1<<35,(1<<35)-(4<<20),1), (GIB,0,1),
                   (GIB-1,slide,1), (GIB+1,slide,1), (GIB,slide,S64),
                   (GIB,slide,-1), (GIB,S64,1), (GIB,-1,1)]
        for n,(code,delta,pool) in enumerate(limits):
            state = ('fn get(cell:i64)->i64{'
                     'if cell==C_HOST_KIND || cell==C_RESOLVE_PASS{return 0;}'
                     'if cell==C_ELF_MODE{return %d;}'
                     'if cell==C_NEXT_ENTRY{return %d;}'
                     'if cell==C_LINK_DELTA{return %d;}'
                     'if cell==C_ARRAY_POOL_TOP{return %d;}'
                     'return -1;}'%(linux,code+1024,delta,pool)).encode()
            src = out/('application%d_%d.gy'%(linux,n))
            src.write_bytes(module+b'\n'+state+sink)
            exe = src.with_suffix('.exe' if sys.platform=='win32' else '.bin')
            p = subprocess.run([cc,'build',src,'-o',exe],capture_output=True,timeout=60)
            check(p.returncode==0 and not p.stderr and json.loads(p.stdout)['ok'],
                  'application probe',p.stdout[:400],p.stderr[:100])

            def run(name,params,argv,wanted):
                p = subprocess.run([exe,*map(str,argv)],capture_output=True,timeout=15)
                check(p.returncode==0 and not p.stderr, name, p.stderr[:200])
                actual = list(map(int,p.stdout.splitlines()))
                checks.append(dict(function=name,args=params,expected=wanted,actual=actual))

            tables = max(4096,align(pool*8,4096)) if pool>=0 else -1
            ro = base+delta
            work = ro-36716544
            top = ro+tables
            text = align(code,512)
            start = 32768 if linux else 4096
            accept = tables>0 and delta>=0 and start+text<=work and top<=limit
            expected = [411,0,-1]
            if accept:
                names = ('TEXT','WORK','POOL','TABLES','END')
                expected = []
                for key,value in zip(names,(text,work,ro,tables,top)):
                    slot = int(select(module,'C_PLACED_'+key).split(b'=')[1][:-1])
                    expected.extend((slot,value))
                expected.append(0)
            run('link_application',[linux,code,delta,pool],[0,0,0,0],expected)
            if linux or n:
                continue
            for at,start,end in [(0,0,REL32+4),(0,0,REL32+5),(REL32,REL32-5,0),
                                 (REL32,REL32-4,0),(SPAN-5,SPAN-5,SPAN-1),
                                 (0,0,SPAN-1),(SPAN-5,SPAN-5,0),(0,0,0),(0,0,SPAN),
                                 (SPAN-4,0,0),(0,SPAN-4,0),(-1,0,0),(0,-1,0),
                                 (0,0,-1),(S64,S64,S64),(0,1<<32,1<<32)]:
                d = end-start-5
                valid = (0<=at<=SPAN-5 and 0<=start<=SPAN-5 and 0<=end<SPAN and -REL32<=d<REL32)
                expected = [at,233,at+1,d&0xffffffff,0] if valid else [-1]
                run('rel_jump',[at,start,end],[1,at,start,end],expected)
            for at,value in [(0,0),(0,(1<<32)-1),(0,1<<32),(SPAN-8,S64),
                             (SPAN-7,0),(S64,1),(-1,0),(0,-1)]:
                expected = [at,value&0xffffffff,at+4,value>>32,0] if (
                    0<=at<=SPAN-8 and value>=0) else [-1]
                run('link_quad',[at,value],[2,at,0,value],expected)
    return checks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for role in ('schema', 'emitter', 'linker'):
        parser.add_argument('--'+role, type=Path, default=ROOT)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    out = args.out.resolve()
    cc = args.compiler.resolve()
    identity = sha256(cc.read_bytes()).hexdigest()
    inputs, helpers = extract(args)
    rows = list(dict.fromkeys(vectors()))
    prints = []
    for name, numbers, expected in rows:
        # A runtime zero keeps these calls off the constant-only path.
        params = ','.join('salt+('+str(x)+')' for x in numbers)
        prints.append('    print('+name+'('+params+'));')
    module = helpers+b'\nfn main(salt:i64)->unit{\n'+'\n'.join(prints).encode()+b'\n}\n'
    out.mkdir(parents=True)
    src = out/'helpers.gy'
    src.write_bytes(module)
    dest = out/('helpers.exe' if sys.platform=='win32' else 'helpers')
    for verb,tail in [('check',['--json']),('build',['-o',dest])]:
        p = subprocess.run([cc, verb, src, *tail], capture_output=True, timeout=60)
        check(p.returncode==0 and not p.stderr and json.loads(p.stdout)['ok'],
              verb, p.returncode, p.stdout[:500], p.stderr[:200])
    p = subprocess.run([dest,'0'], capture_output=True, timeout=60)
    check(p.returncode==0 and not p.stderr, 'execution error', p.returncode, p.stderr[:200])
    actuals = p.stdout.decode('ascii').splitlines()
    check(len(actuals)==len(rows), 'missing output', len(rows), len(actuals))
    results = [dict(function=fn, args=nums, expected=str(expected).lower(), actual=actual)
               for (fn,nums,expected), actual in zip(rows,actuals)]
    fields = encoded_fields(cc,out,(args.emitter/'word_x64.gy').read_bytes())
    check(fields['sourceSHA256']==inputs['emitter/word_x64.gy']['fileSHA256'],'emitter changed')
    application = application_limits(args,cc,out,helpers,inputs)
    failed = [r for r in results+fields['checks']+application if r['expected']!=r['actual']]
    check(identity==sha256(cc.read_bytes()).hexdigest(), 'compiler changed')
    report = dict(inputs=inputs, compiler=identity, module=sha256(module).hexdigest(),
                  isolatedHelpersOnly=True, emittedFields=fields, application=application,
                  mismatches=failed, checks=results)
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    check(not failed, 'calculation mismatch', failed[:5])
    print(len(rows),len(fields['checks']),len(application),'isolated size and encoding comparisons',out/'report.json')


if __name__=='__main__':
    main()
