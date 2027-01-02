"""Observe only processes in this test's own job. No global tracing."""
from contextlib import ExitStack
from pathlib import Path
import _winapi,ctypes as c,subprocess as sp,sys,time,os
def observed(args,folder,env):
    k=c.WinDLL('kernel32',use_last_error=True)
    P,W,T=c.c_void_p,c.c_uint32,c.c_uint64
    def api(name,ret,*a):
        f=getattr(k,name);f.restype=ret;f.argtypes=a;return f
    def require(x):
        if not x:raise c.WinError(c.get_last_error())
        return x
    create=api('CreateJobObjectW',P,P,P)
    newport=api('CreateIoCompletionPort',P,P,P,P,W)
    configure=api('SetInformationJobObject',W,P,W,P,W)
    attach=api('AssignProcessToJobObject',W,P,P)
    dequeue=api('GetQueuedCompletionStatus',W,P,P,P,P,W)
    open_child=api('OpenProcess',P,W,W,W)
    belongs=api('IsProcessInJob',W,P,P,P)
    image=api('QueryFullProcessImageNameW',W,P,W,P,P)
    times=api('GetProcessTimes',W,P,P,P,P,P)
    status=api('GetExitCodeProcess',W,P,P)
    mem=api('K32GetProcessMemoryInfo',W,P,P,W)
    start=("import subprocess,sys\n"
           "if sys.stdin.buffer.read(1)!=b'1':sys.exit(9)\n"
           "sys.exit(subprocess.run(sys.argv[1:],stdin=subprocess.DEVNULL,timeout=90).returncode)")
    with ExitStack()as guards:
        def keep(h):
            guards.callback(_winapi.CloseHandle,require(h));return h
        group=keep(create(None,None));port=keep(newport(-1,None,None,1))
        binding=(P*2)(1,port);require(configure(group,7,binding,c.sizeof(binding)))
        runner=guards.enter_context(sp.Popen([sys.executable,'-IBS','-c',start,*args],cwd=folder,env=env,
                                    stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.PIPE))
        require(attach(group,int(runner._handle)))
        runner.stdin.write(b'1');runner.stdin.flush()
        born=[];exited=[];deadline=time.monotonic()+120
        while time.monotonic()<deadline:
            code,key,pid=W(),P(),P()
            if not dequeue(port,c.byref(code),c.byref(key),c.byref(pid),300):
                if c.get_last_error()==258:continue
                raise c.WinError(c.get_last_error())
            assert key.value==1
            if code.value==4:break
            if code.value==6:
                handle=keep(open_child(0x1000,False,pid.value))
                ok=W();require(belongs(handle,group,c.byref(ok)));assert ok.value==1
                name=c.create_unicode_buffer(32768);size=W(len(name))
                require(image(handle,0,name,c.byref(size)))
                born.append((pid.value,handle,Path(name.value)))
            if code.value in (7,8):exited.append(pid.value)
        else:raise TimeoutError('incomplete job')
        out,err=runner.communicate(timeout=20)
        assert born[0][0]==runner.pid and sorted(t[0] for t in born)==sorted(exited)
        rows=[]
        for pid,handle,path in born[1:]:
            begin,end,kt,ut,rc=T(),T(),T(),T(),W()
            require(times(handle,c.byref(begin),c.byref(end),c.byref(kt),c.byref(ut)))
            require(status(handle,c.byref(rc)))
            vec=(T*10)();vec[0]=80
            ok=mem(handle,c.byref(vec),80)
            rows.append(dict(pid=pid,image=path.name,begin=begin.value,end=end.value,exit=rc.value,
                        sibling=path.parent.resolve()==Path(args[0]).parent.resolve(),
                        peakWorkingSetBytes=vec[1] if ok else None,peakCommitBytes=vec[8] if ok else None))
        return sp.CompletedProcess(args,runner.returncode,out,err),rows
