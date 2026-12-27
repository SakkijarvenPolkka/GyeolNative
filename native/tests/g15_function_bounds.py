"""Public CLI tests for the Preview 37 and Preview 38 per-function limits.

Use --mode observe with an uncapped development compiler first. It measures
the exact length of each valid input, including the one which a phase-one
compiler must reject. Observe never constitutes a passing conformance test.
Verify takes that earlier report, an actual P37 binary and a candidate.
Every run probes both the old body field and the full unwind interval.
The phase-one decision is always made on the full interval, excluding alignment.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from g15_image_bounds import TABLE, cli, digest, save, execute
from g15_binary_formats import pe, elf, function, references, loader_call, check, read

SMALL = 64*1024
LIMIT = 128*1024


def fit(wanted):
    # Profiled sizes guide generation only. All sizes are verified again from
    # instructions, unwind records, and mutually independent target files.
    for lookups in range((wanted-14)//129,0,-1):
        remain = wanted-14-129*lookups
        for masked in range(remain//44+1):
            scaled,rest = divmod(remain-44*masked,45)
            if not rest:
                return lookups,masked,scaled
    raise ValueError(('cannot fit body',wanted))


def fixture(wanted):
    n,a,b = fit(wanted)
    src = ('const N=['+','.join(map(str,TABLE))+'];\n'
           'fn main(s:i64,k:i64)->i64{return work(s,k);}\n'
           'fn work(s:i64,k:i64)->i64{var x=s;'+
           'x=x+array_find(N,k);'*n+'x=x+(k&7);'*a+'x=x+k*3;'*b+'return x;}\n')
    cases = []
    for s,k in [(0,99),(1,TABLE[0]),(-1,TABLE[-1]),(TABLE[-1],1<<32),(TABLE[0],1<<31)]:
        idx = TABLE.index(k) if k in TABLE else -1
        expected = s+n*idx+a*(k&7)+b*k*3
        cases.append((s,k,(expected+(1<<63))%(1<<64)-(1<<63)))
    return src.encode('ascii'), n, cases


def audit(tool,cc,src,dst,target,wanted,n,cases,layout):
    raw = dst.read_bytes()
    if target=='windows-x64':
        text,table,frames,_ = pe(raw,2)
        layout = (text.size,[(lo-text.off,hi-text.off) for lo,hi in frames])
        entry = text.file(read(raw,read(raw,60,'I')[0]+40,'I')[0])
    else:
        size,relative = layout
        text,table,header = elf(raw,size,relative[0][0])
        frames = [(text.off+lo,text.off+hi) for lo,hi in relative]
        entry = header['loaderEntry']
    main,work = frames
    loader_call(tool,dst,raw,entry,main[0])
    function(tool,dst,raw,*main,[work[0]],0)
    refs,_,count = function(tool,dst,raw,*work,[],n)
    references(raw,*work,refs,text,table)
    constants = struct.pack('<Q8q',len(TABLE),*TABLE)
    check(raw[table.off:table.off+len(constants)]==constants,'wrong table bytes')
    # P37 packed_begin adds a 29-byte prologue, then grants the body
    # budget. packed_end appends the 18-byte epilogue outside that budget.
    size = work[1]-work[0]
    check(size==wanted+29+18,'wrong physical work extent',wanted,size)
    info = cli(cc,'inspect',src,'--symbols','--json','--target',target)
    body, = [f['machine']['body'] for f in info['functions'] if f['name']=='work']
    check(info['target']==target and body['start']==work[0]+29 and body['end']==work[1]-18 and
          body['end']-body['start']==wanted,'wrong inspect extent',target,body,work)
    local = (sys.platform=='win32' if target=='windows-x64' else sys.platform.startswith('linux'))
    return dict(body=body,bodyBytes=size-47,functionBytes=size,instructions=count,
                tableRefs=len(refs),first=work[0],lastRet=work[1]-1,packed=text.size,
                userSHA256=sha256(raw[work[0]:work[1]]).hexdigest(),sha256=digest(dst),
                fileBytes=len(raw),executions=execute(dst,cases) if local else 0),layout


def trial(tool,cc,path,folder,label,wanted,n,cases):
    layout = None
    rows = {}
    for target,suffix in [('windows-x64','.exe'),('linux-x64','.elf')]:
        dest=folder/(label+suffix)
        p=subprocess.run([cc,'build',path,'-o',dest,'--target',target],
                         capture_output=True,timeout=150)
        check(p.returncode in (0,1) and not p.stderr,target,p.returncode,p.stdout[:300],p.stderr[:300])
        response=json.loads(p.stdout)
        if p.returncode:
            check(response['ok'] is False and response['message'] and not dest.exists(),
                  'invalid failure or leftover artifact',target,response)
            record=dict(accepted=False,diagnostic=response,artifactPresent=dest.exists())
        else:
            check(response['ok'] is True and dest.exists(),target,response)
            record,layout=audit(tool,cc,path,dest,target,wanted,n,cases,layout)
            record['accepted']=True
        rows[target]=record
        save(folder/(label+'-'+target+'.json'),record)
    if all(v['accepted'] for v in rows.values()):
        check(rows['windows-x64']['userSHA256']==rows['linux-x64']['userSHA256'],'cross-target work bytes')
        check(sum(v['executions'] for v in rows.values())==len(cases),'unsupported test host')
    return rows


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--mode',choices=['observe','verify'],required=True)
    ap.add_argument('--compiler',type=Path,required=True)
    ap.add_argument('--reference',type=Path,help='Preview 37 compiler')
    ap.add_argument('--witness',type=Path,help='directory of the uncapped observation')
    ap.add_argument('--objdump',default='objdump')
    ap.add_argument('--out',type=Path,required=True)
    args=ap.parse_args()
    strict=args.mode=='verify'
    tool=shutil.which(args.objdump)
    check(tool,'GNU objdump required')
    check(strict==bool(args.reference) and strict==bool(args.witness),'reference and witness only in verify')
    cc=args.compiler.resolve()
    root=args.out.resolve()
    info=dict(mode=args.mode,compiler=digest(cc),objdump=digest(Path(tool)),
              driver=digest(Path(__file__)),programs={},violations=[])
    if strict:
        ref=args.reference.resolve()
        check('preview.37' in subprocess.check_output([ref,'--version'],timeout=20).decode(),'expected P37')
        info['reference']=digest(ref)
        prior=json.loads((args.witness/'report.json').read_bytes())
        check(prior['mode']=='observe' and prior['compiler']!=info['compiler'],'independent witness required')
        info['witness']=prior['compiler']
    root.mkdir(parents=True)
    for bound in (SMALL-47,SMALL,LIMIT-47,LIMIT):
        for delta in (-1,0,1):
            wanted=bound+delta
            frame=wanted+47
            key=str(wanted)
            folder=root/key
            folder.mkdir()
            src,n,cases=fixture(wanted)
            path=folder/'body.gy'
            path.write_bytes(src)
            record=info['programs'][key]=dict(sourceSHA256=digest(path),cases=cases,bodyBytes=wanted,functionBytes=frame)
            if strict:
                before=prior['programs'][key]
                check(before['sourceSHA256']==record['sourceSHA256'],'witness source',key)
                for t,suffix in [('windows-x64','.exe'),('linux-x64','.elf')]:
                    measured=before['candidate'][t]
                    check(measured['accepted'] and measured['bodyBytes']==wanted and measured['functionBytes']==frame and
                          measured['sha256']==digest(args.witness/key/('candidate'+suffix)),
                          'unmeasured boundary input',key,t)
                record['p37']=trial(tool,ref,path,folder,'p37',wanted,n,cases)
            current=record['candidate']=trial(tool,cc,path,folder,'candidate',wanted,n,cases)
            check(digest(path)==record['sourceSHA256'],'source changed')
            for target,suffix in [('windows-x64','.exe'),('linux-x64','.elf')]:
                now=current[target]
                if now['accepted']!=(frame<=LIMIT):
                    info['violations'].append([frame,target,'128 KiB full function acceptance'])
                if not now['accepted'] and frame>LIMIT:
                    err=now['diagnostic']
                    if err['code']!='S405' or not re.search(r'128\s*KiB|131,?072',err['message'],re.I):
                        info['violations'].append([frame,target,'unclear function diagnostic',err])
                if strict:
                    old=record['p37'][target]
                    if old['accepted']!=(wanted<=SMALL):
                        info['violations'].append([wanted,target,'unexpected P37 reference result'])
                    if old['accepted'] and now['accepted']:
                        same=(folder/('p37'+suffix)).read_bytes()==(folder/('candidate'+suffix)).read_bytes()
                        now['sameAsP37']=same
                        if frame<=SMALL and not same:
                            info['violations'].append([frame,target,'P37 full file mismatch'])
            print('body',wanted,'full',frame,[a['accepted'] for a in current.values()],flush=True)
    check(digest(cc)==info['compiler'] and (not strict or digest(ref)==info['reference']),'compiler changed')
    save(root/'report.json',info)
    if strict:
        check(not info['violations'],'phase-one violations',info['violations'])
        print('Verified phase-one full function limits',root)
    else:
        print('Measurement only, not a conformance result',info['violations'],root)


if __name__=='__main__':
    main()
