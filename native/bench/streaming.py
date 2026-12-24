"""Stream data through an offline native executable. Never call a model or install tools.

Memory readings are snapshots on the child process after pipe writes.
They are neither whole-machine RAM nor promises of a fixed bound.
"""
from pathlib import Path
from subprocess import run,Popen,PIPE
from tempfile import TemporaryDirectory
from threading import Timer
from time import perf_counter_ns
from hashlib import sha256
import argparse,json,os,platform,sys
root=Path(__file__).resolve().parents[1]
win=sys.platform=='win32'
host='windows-x64' if win else 'linux-x64'
suffix='.exe' if win else ''
compiler=root/'build'/('gyeol.exe' if win else 'gyeol-linux-x64')
env={'PATH':''}
if win: env.update({k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ})
# All programs use ordinary language operations. No ownership annotations.
# Every row includes LF. The header and final sentinel are outside row totals.
status='''fn main(n:i64)->i64 {
    let first=read_line();
    let kept=str_slice(first,0,codepoint_count(first));
    var errors=0;
    var total=0;
    for i in 0..n {
        let row=read_line();
        let size=byte_len(row);
        assert(size>0);
        if str_slice(row,15,18)=="500" {errors=errors+1;}
        total=total+size;
    }
    let final=read_line();
    write(kept);
    write(final);
    print(errors);
    return total;
}'''
wide='''fn main()->i64 {
    var total=0;
    while true {
        let row=read_line();
        if byte_len(row)==0 {break;}
        let word=str_slice(row,18,23);
        assert(word=="abc결🌱");
        total=total+byte_len(word);
    }
    return total;
}'''
ascii_pair=b'2026-12-20,GET,200,10\n2026-12-20,GET,500,100\n'
unicode_pair=('결'*18+'abc결🌱\n'+'🌱'*18+'abc결🌱\n').encode()
assert (len(ascii_pair),len(unicode_pair))==(45,148)
def memory(p):
    try:
        if win:
            import ctypes as c
            class Counters(c.Structure):
                _fields_=[('cb',c.c_uint32),('faults',c.c_uint32)]+[(n,c.c_size_t) for n in (
                    'peak','now','pool','peakPool','other','peakOther','page','peakPage')]
            x=Counters(); x.cb=c.sizeof(x)
            if not c.windll.psapi.GetProcessMemoryInfo(c.c_void_p(int(p._handle)),c.byref(x),x.cb):
                return None
            return dict(residentKiB=x.now//1024,peakKiB=x.peak//1024)
        fields={line.split()[0]:int(line.split()[1]) for line in
                Path('/proc',str(p.pid),'status').read_text().splitlines()
                if line.startswith(('VmRSS:','VmHWM:'))}
        return dict(residentKiB=fields['VmRSS:'],peakKiB=fields['VmHWM:'])
    except (KeyError,OSError,AttributeError,ValueError): return None

def trial(work,cc,name,src,rows,expected_failure=False,repeat=None):
    path=work/((repeat or name)+'.gy')
    exe=work/((repeat or name)+suffix)
    build_ns=None
    if repeat is None:
        path.write_bytes(src.encode())
        start=perf_counter_ns()
        build=run([cc,'build',path,'-o',exe],cwd=work,env=env,capture_output=True,timeout=30)
        build_ns=perf_counter_ns()-start
        assert build.returncode==0 and not build.stderr and json.loads(build.stdout)['ok'],build
    else:
        assert path.read_bytes()==src.encode() and exe.is_file()
    table=name.startswith('table'); text=name.startswith('wide')
    block=unicode_pair if text else ascii_pair
    count=rows//2
    args=[] if table or text else [str(rows)]
    samples=[]; sent=0
    start=perf_counter_ns()
    with Popen([exe,*args],stdin=PIPE,stdout=PIPE,stderr=PIPE,cwd=work,env=env,bufsize=0) as p:
        def write(data):
            view=memoryview(data)
            while len(view):
                n=p.stdin.write(view)
                if not n: raise BrokenPipeError()
                view=view[n:]
        watchdog=Timer(120,p.kill); watchdog.start()
        try:
            try:
                if args: write(b'old\n')
                for stop in sorted(set(min(n,count) for n in (50000,500000,count))):
                    while sent<stop:
                        n=min(stop-sent,2048)
                        write(block*n)
                        sent+=n
                    p.stdin.flush()
                    samples.append(dict(rowsSent=sent*2,usage=memory(p)))
                if args: write(b'new\n')
                p.stdin.close()
            except OSError as exc:
                if not expected_failure or exc.errno not in (22,32): raise
                p.stdin.close()
            p.wait(timeout=120)
            out=p.stdout.read(); err=p.stderr.read()
        finally:
            watchdog.cancel()
            if p.poll() is None: p.kill(); p.wait()
    process_ns=perf_counter_ns()-start
    payload=len(block)*count
    wanted=([str(rows),str(count),str(payload)] if table else
            [str(rows*10)] if text else ['old','new',str(count),str(payload)])
    lines=out.decode().splitlines()
    if expected_failure:
        assert p.returncode==2 and err.startswith(b'R014 ') and not out,(p.returncode,err,out)
    else:
        assert p.returncode==0 and not err and lines==wanted,(name,p.returncode,err,lines,wanted)
    return dict(case=name,targetRows=rows,plannedPayloadBytes=payload,
                compilerSHA256=sha256(cc.read_bytes()).hexdigest(),
                programSHA256=sha256(exe.read_bytes()).hexdigest(),sourceSHA256=sha256(path.read_bytes()).hexdigest(),
                buildNs=build_ns,processNs=process_ns,snapshots=samples,exit=p.returncode,output=lines,
                error=err.decode().strip() or None)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--baseline',type=Path,help='optional f420e85 host executable')
    ap.add_argument('--quick',action='store_true')
    opts=ap.parse_args()
    rows=400000 if opts.quick else 3000000
    uni=200000 if opts.quick else 1000000
    with TemporaryDirectory(dir=root/'build',prefix='stream-') as folder:
        w=Path(folder)
        data=[]
        if opts.baseline:
            data.append(trial(w,opts.baseline.resolve(),'status-baseline',status,rows,True))
        data.append(trial(w,compiler,'status',status,rows))
        data.append(trial(w,compiler,'status-repeat',status,rows,repeat='status'))
        assert data[-1]['programSHA256']==data[-2]['programSHA256']
        data.append(trial(w,compiler,'wide',wide,uni))
        data.append(trial(w,compiler,'table',(root/'examples/status_counts.gy').read_text('utf8'),rows))
    print(json.dumps(dict(schema=1,host=host,os=platform.platform(),
        metric='target working set on Windows, VmRSS on Linux, sampled after writes, KiB',
        process='wall time including process startup, pipe writes, memory sampling and output',
        observations=data,passed=len(data)),separators=(',',':')))
if __name__=='__main__': main()
