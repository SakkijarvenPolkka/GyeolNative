"""Compare unmodified bytes on the two real CLIs without Python interception."""
from pathlib import Path
from hashlib import sha256
import json,os,sys,time,subprocess as sp
if not __debug__:raise RuntimeError('assertions required')
win=os.name=='nt';host='windows-x64'if win else 'linux-x64'
D=Path(__file__).resolve().parent
def h(p):return sha256(p.read_bytes()).hexdigest()
def j(p):return json.loads(p.read_bytes())
def dump(p,v):p.write_bytes((json.dumps(v,sort_keys=True,indent=2)+'\n').encode())
def main(n,release,out):
    name='gyeol.exe' if win else 'gyeol-linux-x64'
    ref=release/name;cc=n/'build'/name
    assert h(ref)==j(D/'baseline.json')['hosts'][host]['serial']['compiler']
    assert h(cc)==j(D/'tools.json')[name]
    env={'PATH':''}
    if win:env.update({k:os.environ[k]for k in ['SystemRoot','WINDIR']})
    out.mkdir(exist_ok=False)
    forms=[];versions={}
    for label,binary in [('released',ref),('candidate',cc)]:
        d=out/label;d.mkdir()
        for file in ['sum.gy','pixel_offset.gy']:
            p=n/'examples'/file
            assert h(p)==j(D/'inputs.json')['native/examples/'+file]
            (d/file).write_bytes(p.read_bytes())
        (d/'invalid.gy').write_bytes(b'fn main(x:i64)->i64{return x + ;}\n')
        (d/'wrong.gy').write_bytes(b'@spec {range0:-5 7 result:add(x0,2)}\nfn shift(n:i64)->i64{return n+1;}\n')
        versions[label]=dict(sha256=h(binary),version=sp.check_output([binary,'--version'],cwd=d,env=env).decode().strip())
    def call(base,tool,cmd,output):
        process=sp.run([tool,*cmd],cwd=base,capture_output=True,input=b'',env=env,timeout=65)
        assert not process.stderr
        target=base/output if output else None
        return dict(argv=cmd,exit=process.returncode,raw=process.stdout.decode(),stdout=sha256(process.stdout).hexdigest(),
                    stderr=process.stderr.decode(),image=h(target)if target and target.is_file()else None)
    for target in ['windows-x64','linux-x64']:
        for verb,file,extra,exitcode in [('check','sum.gy',[],0),('build','sum.gy',[],0),
              ('check','pixel_offset.gy',['--export'],0),('object','pixel_offset.gy',[],0),
              ('header','pixel_offset.gy',[],0),('proof','pixel_offset.gy',[],0),
              ('check','invalid.gy',[],1),('build','invalid.gy',[],1),
              ('proof','wrong.gy',[],1),('object','wrong.gy',[],1)]:
            output=target+'-'+verb+'-'+file+'.bin' if verb!='check' else None
            opt=['-o',output]if output else ['--json']
            cmd=[verb,*extra,file,*opt,'--target',target]
            older=call(out/'released',ref,cmd,output)
            newer=call(out/'candidate',cc,['dev',*cmd],output)
            item=dict(target=target,verb=verb,file=file,released=older,development=newer)
            forms.append(item)
            dump(out/'wire.json',dict(host=host,versions=versions,forms=forms,ok=False))
            assert newer['exit']==older['exit']==exitcode,item
            assert newer['image']==older['image']
            assert (newer['image']is not None)==(exitcode==0 and output is not None)
            if not exitcode:
                assert older['raw'].rstrip('\r\n')=='{"ok":true}'
                assert newer['raw'].rstrip('\r\n')=='{"ok":true,"certified":false,"mode":"development"}'
                assert newer['raw'].replace(',"certified":false,"mode":"development"','')==older['raw']
                if output:
                    assert (out/'released'/output).read_bytes()==(out/'candidate'/output).read_bytes()
                if verb=='build'and host==target:
                    vals=[]
                    for f in ['released','candidate']:
                        exe=out/f/output
                        result=sp.run([exe,'99'],cwd=out/f,capture_output=True,env=env,timeout=10)
                        assert not result.returncode and not result.stderr and int(result.stdout)==4950
                        vals.append(int(result.stdout))
                    item['executions']=vals
            else:
                assert older['raw']==newer['raw'] and json.loads(older['raw'])['ok']is False,item
    dump(out/'wire.json',dict(host=host,versions=versions,forms=forms,ok=True))
    print('WIRE',host,len(forms),flush=True)
if __name__=='__main__':main(*(Path(k).resolve()for k in sys.argv[1:]))
