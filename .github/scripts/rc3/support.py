"""Worker measurement helpers."""
from pathlib import Path
import sys,subprocess as sp,os,hashlib,json,time,ctypes
if not __debug__:raise RuntimeError('assertions required')
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here))
win=os.name=='nt'
host='windows-x64' if win else 'linux-x64'
def h(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def j(p):return json.loads(p.read_bytes())
def dump(p,d):p.write_bytes((json.dumps(d,sort_keys=True,indent=2)+'\n').encode())
def free():
    if win:
        x=(ctypes.c_uint64*8)();x[0]=64
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(x):raise OSError()
        return {'availableMiB':x[2]>>20,'commitMiB':x[4]>>20}
    m=Path('/proc/meminfo').read_text()
    return {k:int(m.split(k+':')[1].split()[0])>>10 for k in ['MemFree','MemAvailable','SwapFree','MemTotal']}
