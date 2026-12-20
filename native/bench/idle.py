"""Isolate Windows launch from stream contents. No input sent while taking snapshots."""
from pathlib import Path
from subprocess import run,Popen,PIPE
from tempfile import TemporaryDirectory
from time import perf_counter_ns,sleep
from hashlib import sha256
import argparse, ctypes as c, sys, json, platform
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'bench'))
from streaming import compiler,env,status
if not __debug__ or sys.platform!='win32':
    raise SystemExit('Use a Windows host with assertions enabled.')
def digest(path):
    return sha256(path.read_bytes()).hexdigest()
class Counts(c.Structure):
    _fields_=[('cb',c.c_uint32),('faults',c.c_uint32)]+[(n,c.c_size_t) for n in (
        'peak','now','pool','peakPool','other','peakOther','page','peakPage','private')]
def capture(p):
    x=Counts(); x.cb=c.sizeof(x)
    assert p.poll() is None
    assert c.windll.psapi.GetProcessMemoryInfo(c.c_void_p(int(p._handle)),c.byref(x),x.cb)
    return (x.now//1024,x.peak//1024,x.faults,x.page//1024,x.private//1024)
def sample(w,exe):
    result=[]
    with Popen([exe,'0'],cwd=w,env=env,stdin=PIPE,stderr=PIPE,stdout=PIPE) as p:
        start=perf_counter_ns()
        try:
            for t in (10,50,100,250,400,550,700,850,1000,1250,1500,1800,2100,2500):
                sleep(max(0,t/1000-(perf_counter_ns()-start)/1e9))
                values=capture(p)
                result.append([perf_counter_ns()-start,*values])
            out,err=p.communicate(b'old\nnew\n',timeout=20)
            assert not err and p.returncode==0 and out.splitlines()==[b'old',b'new',b'0',b'0']
        finally:
            if p.poll() is None: p.kill();p.wait()
    return result
def image(path):
    data=path.read_bytes()
    pos=int.from_bytes(data[60:64],'little')
    assert data[pos:pos+4]==b'PE\x00\x00'
    opt=pos+24
    sections=int.from_bytes(data[pos+6:pos+8],'little')
    table=opt+int.from_bytes(data[pos+20:pos+22],'little')
    def u32(k): return int.from_bytes(data[k:k+4],'little')
    ranges=[dict(name=data[i:i+8].rstrip(b'\x00').decode(),virtualBytes=u32(i+8),
                 rawBytes=u32(i+16)) for i in range(table,table+40*sections,40)]
    return dict(fileBytes=len(data),imageBytes=u32(opt+56),sections=ranges)

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--stable',type=Path,required=True,help='f420e85 Windows compiler')
    cli.add_argument('--prior',type=Path,required=True,help='1c0935d Windows compiler')
    args=cli.parse_args()
    compilers={'stable':args.stable.resolve(),'prior':args.prior.resolve(),'current':compiler}
    hashes={k:digest(v) for k,v in compilers.items()}
    assert hashes['stable']=='c5205e6c14c95f720b219e78a32158118e6d378d07767d401056e212147587a9'
    assert hashes['prior']=='1f8e6c603a332ac01bfee36fad6ce2aae673d1ae6996686b7555c49741deb40a'
    assert len(set(hashes.values()))==3
    samples=[]
    programs={}
    with TemporaryDirectory(dir=root/'build',prefix='idle-control-') as temp:
        w=Path(temp)
        src=w/'status.gy'
        src.write_bytes(status.encode())
        # Every version appears once at each within-block position.
        order=['current','prior','stable','prior','stable','current','stable','current','prior']
        for rep,name in enumerate(order):
            exe=w/f'idle{rep}.exe'
            check=run([compilers[name],'build',src,'-o',exe],cwd=w,env=env,capture_output=True,timeout=30)
            assert check.returncode==0 and not check.stderr and json.loads(check.stdout)['ok']
            data=dict(sha256=digest(exe),layout=image(exe))
            assert programs.setdefault(name,data)==data
            samples.append(dict(version=name,trial=rep,first=sample(w,exe),second=sample(w,exe)))
    report=dict(platform=platform.platform(),compilers=hashes,programs=programs,
                description='Zero rows, two runs per new path, empty open stdin during sampling',
                fields=['sinceCreateNs','workingKiB','peakKiB','faults','commitKiB','privateKiB'],
                statusSourceSHA256=sha256(status.encode()).hexdigest(),observations=samples)
    print(json.dumps(report,separators=(',',':')))

if __name__=='__main__': main()
