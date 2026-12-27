"""Preview 38 machine-code boundary fixtures for the public Gyeol CLI.

Run this file directly with Python 3.10+ and GNU objdump. Generate without
building with --mode generate. Each invocation owns a new --out directory.
Verification builds both hosted x64 targets serially, reads their emitted
bytes, then runs the local target against a signed 64-bit reference.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from g15_binary_formats import audit_image, check, audit_objects, boundary_vectors

MIB = 1 << 20
TABLE = (-(1 << 63), -(1 << 31)-1, -(1 << 31), (1 << 31)-1, 1 << 31,
         (1 << 32)-1, 1 << 32, (1 << 63)-1)


def align(n,a=32):
    return (n+a-1)//a*a

def stride(reps):
    return align(61+129*reps)

def plan(limit,delta):
    # Fit legal functions to an exact final RET, measured relative to the packed text start.
    # Calibrate using Preview 37 lengths. A changed backend must still pass the byte audit.
    # All generated calls and table lookups affect the printed result.
    # The last function absorbs the residue modulo entry alignment.
    extra=delta%32
    tail=192+129*extra
    pairs={}
    for a in range(16,441):
        for b in range(a,441):
            pairs[stride(a)+stride(b)]=(a,b)
    width=384
    guess=(limit-24576)//stride(width)
    for leaves in range(guess-3,guess+4):
        groups=(leaves+31)//32
        if leaves<4:continue
        prefix=24576+64+align(61+14*groups)
        prefix+=sum(align(61+14*min(32,leaves-j)) for j in range(0,leaves,32))
        remain=limit+delta-prefix-tail-(leaves-4)*stride(width)
        for size,pair in pairs.items():
            if remain-size in pairs:
                counts=[width]*(leaves-4)+list(pair+pairs[remain-size])
                return counts,extra
    raise ValueError(('no exact instruction layout',limit,delta))

def program(counts,extra):
    yield 'const N=['+','.join(map(str,TABLE))+'];'
    yield 'fn main(s:i64,k:i64)->i64{return last(s,k);}'
    def fold(name,body):
        return 'fn '+name+'(s:i64,k:i64)->i64{var x=s;'+body+'return x;}'
    yield fold('first',''.join('x=batch%d(x,k);'%i for i in range((len(counts)+31)//32)))
    for i in range(0,len(counts),32):
        yield fold('batch%d'%(i//32),''.join('x=step%d(x,k);'%j for j in range(i,min(i+32,len(counts)))))
    for i,n in enumerate(counts):
        yield fold('step%d'%i,'x=x+array_find(N,k);'*n)
    changes='x=x+array_find(N,k);'*extra
    yield 'fn last(s:i64,k:i64)->i64{var x=first(s,k)+array_find(N,k);'+changes+'return x;}'

def graph(counts, extra):
    batches = (len(counts)+31)//32
    funcs = {'main': (['last'], 0), 'first': (['batch%d'%i for i in range(batches)], 0)}
    for i in range(batches):
        funcs['batch%d'%i] = (['step%d'%j for j in range(32*i,min(32*i+32,len(counts)))], 0)
    for i,n in enumerate(counts):
        funcs['step%d'%i] = ([], n)
    funcs['last'] = (['first'], extra+1)
    return funcs

def digest(path):
    h=sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def save(path,data):
    with path.open('x',encoding='utf8',newline='\n') as stream:
        json.dump(data,stream,indent=2,sort_keys=True)
        stream.write('\n')


def cli(cc,*args,rejection=None):
    job=subprocess.run([cc,*args],capture_output=True,timeout=900)
    check(job.returncode == (1 if rejection else 0) and not job.stderr,
          args,job.returncode,job.stdout[:400],job.stderr[:400])
    response=json.loads(job.stdout)
    check(response['ok'] is (rejection is None),args,str(response)[:250])
    if rejection:
        check(response['code']==rejection and response['message'],args,response)
    return response


def examples(count):
    seeds=[TABLE[0],-1,0,1,TABLE[-1],-(1<<32),1<<31,1<<32,TABLE[0]]
    for s,k in zip(seeds,(*TABLE,99)):
        step=TABLE.index(k) if k in TABLE else -1
        value=s+count*step
        yield s,k,(value+(1<<63))%(1<<64)-(1<<63)


def execute(exe,cases):
    for s,k,expected in cases:
        p=subprocess.run([exe,str(s),str(k)],capture_output=True,timeout=90)
        check(p.returncode==0 and not p.stderr and p.stdout.splitlines()==[str(expected).encode()],
              'runtime mismatch',s,k,expected,p.returncode,p.stdout[:200],p.stderr[:100])
    return len(cases)


def hosted(args,tool,report):
    out=args.out
    counts,extra=plan(args.mib*MIB,args.delta)
    total=sum(counts)+extra+1
    expected=args.mib*MIB+args.delta
    spec=graph(counts,extra)
    src=out/'boundary.gy'
    with src.open('xb') as f:
        for row in program(counts,extra):
            f.write(row.encode('ascii')+b'\n')
    cases=list(examples(total))
    report.update(sourceSHA256=digest(src),sourceBytes=src.stat().st_size,
                  targetUsedBytes=expected,lookups=total,functions=len(spec),cases=cases)
    save(out/'fixture.json',report)
    if args.mode=='generate':
        return
    frames=None
    constant_bytes=struct.pack('<Q8q',len(TABLE),*TABLE)
    for target,suffix in [('windows-x64','.exe'),('linux-x64','.elf')]:
        dest=out/(target+suffix)
        argv=['build',src,'-o',dest,'--target',target]
        result=cli(args.compiler,*argv,rejection=args.diagnostic)
        if args.mode=='reject':
            check(not dest.exists(),'partial artifact after rejection',dest)
            report[target]=dict(rejection=result,artifactPresent=False)
        else:
            symbols=None
            if args.inspect:
                details=cli(args.compiler,'inspect',src,'--symbols','--json','--target',target)
                check(details['target']==target,'inspect target mismatch')
                symbols={f['name']:f['machine']['body'] for f in details['functions']}
                check(set(symbols)==set(spec),'inspect function list')
                save(out/(target+'.inspect.json'),details)
            audit,frames=audit_image(tool,dest,spec,constant_bytes,expected,frames,symbols)
            check(audit['tableRefs']==total,'missing table lookups',total,audit['tableRefs'])
            local=(sys.platform=='win32' if target=='windows-x64' else sys.platform.startswith('linux'))
            audit['hostExecutions']=execute(dest,cases) if local else 0
            report[target]=audit
        save(out/(target+'.audit.json'),report[target])
    if args.mode=='verify':
        check(sum(report[t]['hostExecutions'] for t in ('windows-x64','linux-x64'))==len(cases),
              'requires an x64 Windows or Linux host')
    check(digest(src)==report['sourceSHA256'],'fixture changed')


def objects(args,tool,report):
    src=args.out/'relocations.gy'
    with src.open('wb') as f:
        for i in range(args.exports):
            f.write(('@machine_contract {target:x86_64 max_bytes:8}\n'
                     'fn w%d(x:u32,y:u32)->u32 {kernel u32 {return sub_sat(x,y);}}\n'%i).encode())
    files={}
    report.update(sourceSHA256=digest(src),exports=args.exports)
    for target,extension in [('windows-x64','.obj'),('linux-x64','.o')]:
        dest=args.out/(target+extension)
        cli(args.compiler,'object',src,'-o',dest,'--target',target)
        files[target]=dest
        report[target]=dict(fileBytes=dest.stat().st_size,sha256=digest(dest))
    report['formats']=audit_objects(tool,files['windows-x64'],files['linux-x64'],args.exports)


def compare_small(args, tool, report):
    """Compare RX bytes independently of headers, tables, relocation and version data."""
    from g15_binary_formats import pe, elf, disassemble

    check(args.reference, 'supply --reference with the Preview 37 compiler')
    ref = args.reference.resolve()
    report['reference'] = digest(ref)
    report['sameCompilerBytes'] = report['reference'] == report['compiler']
    report['referenceVersion'] = subprocess.check_output([ref, '--version'], timeout=15).decode().strip()
    check('preview.37' in report['referenceVersion'], 'expected a Preview 37 reference')
    report['programs'] = {}
    failed = []

    def diff(a, b):
        result = dict(equal=a==b, baselineBytes=len(a), comparedBytes=len(b),
                      baselineSHA256=sha256(a).hexdigest(), comparedSHA256=sha256(b).hexdigest())
        if a != b:
            i = next((j for j,(x,y) in enumerate(zip(a,b)) if x!=y),min(len(a),len(b)))
            result.update(firstDifference=i,before=a[i:i+16].hex(),after=b[i:i+16].hex())
        return result

    def floating(a,b):
        x=float(a)
        for i in range(5):
            x=x*0.5+float(b)
        return struct.unpack('<q',struct.pack('<d',x))[0]

    examples_small = {
        'branch': ('fn main(a:i64,b:i64)->i64{if a<b{return a+1;}return b-1;}',
                   lambda a,b:a+1 if a<b else b-1),
        'table': ('\n'.join(program([3,16,33],1)),
                  lambda a,b:a+54*(TABLE.index(b) if b in TABLE else -1)),
        'fp': ('fn main(a:i64,b:i64)->i64{var x=to_f64(a);var i=0;'
               'while i<5{x=x*0.5+to_f64(b);i=i+1;}return f64_bits(x);}',floating),
        'bytes': ('fn main(a:i64,b:i64)->i64{var t=bytes(4);t[1]=a&255;t[3]=b&255;'
                  'return t[1]+t[3]*256;}',lambda a,b:(a&255)+(b&255)*256),
    }
    for name,(source,oracle) in examples_small.items():
        path=args.out/(name+'.gy')
        path.write_bytes((source+'\n').encode('ascii'))
        programs = report['programs'][name] = {}
        compiled = {}
        for label,cc in [('baseline',ref),('compared',args.compiler)]:
            packed, first = None, None
            for target,suffix in [('windows-x64','.exe'),('linux-x64','.elf')]:
                dest = args.out/(name+'-'+label+suffix)
                cli(cc,'build',path,'-o',dest,'--target',target)
                details = cli(cc,'inspect',path,'--symbols','--json','--target',target)
                functions = details['functions']
                raw = dest.read_bytes()
                if target=='windows-x64':
                    text,_,frames,_ = pe(raw,len(functions))
                    packed, first = text.size, frames[0][0]-text.off
                    relative = [(a-text.off, b-text.off) for a,b in frames]
                    begin = text.off
                else:
                    text,_,meta = elf(raw,packed,first)
                    frames = [(text.off+a,text.off+b) for a,b in relative]
                    begin = text.off-meta['runtimePrefix']
                end = text.off+text.size
                sites = {}
                for (lo,hi),fun in zip(frames,functions):
                    body=fun['machine']['body']
                    check(lo<body['start']<body['end']<hi,'body outside frame',name,fun['name'])
                    instructions=list(disassemble(tool,dest,raw,lo,hi))
                    check(instructions[-1][2]=='ret','bad exit',fun['name'])
                    sites[fun['name']] = raw[lo:hi]
                if (target=='windows-x64' and sys.platform=='win32') or (
                        target=='linux-x64' and sys.platform.startswith('linux')):
                    cases=[]
                    for a,b in [(7,-2),(-31,0),(0,1<<32),(TABLE[0],TABLE[-1]),(TABLE[-1],TABLE[0])]:
                        value=(oracle(a,b)+(1<<63))%(1<<64)-(1<<63)
                        cases.append((a,b,value))
                    execute(dest,cases)
                compiled[label,target] = dict(file=raw,rx=raw[begin:end],prelude=raw[begin:frames[0][0]],
                                               outsideRX=raw[:begin]+raw[end:],functions=sites)
        for target in ('windows-x64','linux-x64'):
            a,b = compiled['baseline',target],compiled['compared',target]
            check(a['functions'].keys()==b['functions'].keys(),'different function names')
            record = programs[target] = {k:diff(a[k],b[k]) for k in ('file','rx','prelude','outsideRX')}
            record['functions']={k:diff(v,b['functions'][k]) for k,v in a['functions'].items()}
            if not record['rx']['equal'] or any(not v['equal'] for v in record['functions'].values()):
                failed.append((name,target))
    check(digest(ref)==report['reference'],'reference changed')
    report['rxMismatches']=failed
    save(args.out/'comparison.json',report)
    check(not failed,'inspect byte differences in comparison.json',failed)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode',required=True,choices=['generate','verify','reject','objects','vectors','compare'])
    parser.add_argument('--compiler',type=Path)
    parser.add_argument('--reference',type=Path,help='Preview 37 compiler for compare mode')
    parser.add_argument('--objdump',default='objdump')
    parser.add_argument('--out',type=Path,required=True,help='a new directory')
    parser.add_argument('--mib',type=int,choices=(4,64),default=4)
    parser.add_argument('--delta',type=int,choices=(-513,-1,0,1),default=-1)
    parser.add_argument('--diagnostic',help='explicit expected failure code, only for reject')
    parser.add_argument('--inspect',action='store_true',help='cross-check inspect symbols in verify')
    parser.add_argument('--exports',type=int,default=7,help='COFF boundary counts include 21844, 21845, 21846')
    args=parser.parse_args()
    check((args.mode=='reject')==bool(args.diagnostic),'supply --diagnostic exactly in reject mode')
    check(not args.inspect or args.mode=='verify','--inspect needs --mode verify')
    check(args.exports>0,'positive export count required')
    active=args.mode not in ('vectors','generate')
    report=dict(mode=args.mode,driver=digest(Path(__file__)),reader=digest(Path(__file__).with_name('g15_binary_formats.py')))
    tool=None
    if active:
        check(args.compiler,'supply --compiler')
        args.compiler=args.compiler.resolve()
        report['compiler']=digest(args.compiler)
        report['version']=subprocess.check_output([args.compiler,'--version'],timeout=20).decode().strip()
        if args.mode!='reject':
            tool=shutil.which(args.objdump)
            check(tool,'GNU objdump is required')
            report['objdump']=digest(Path(tool))
    args.out=args.out.resolve()
    args.out.mkdir(parents=True)
    if args.mode=='vectors':
        report['independentOracleOnly']=boundary_vectors()
    elif args.mode=='compare':
        compare_small(args,tool,report)
    elif args.mode=='objects':
        objects(args,tool,report)
    else:
        hosted(args,tool,report)
    if active:
        check(report['compiler']==digest(args.compiler),'compiler changed during run')
    save(args.out/'report.json',report)
    print(args.mode,args.out/'report.json')


if __name__=='__main__':
    main()
