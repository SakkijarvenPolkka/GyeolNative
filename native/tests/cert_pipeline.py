"""Public CLI acceptance across six ordinary verbs. Only trusted copies are executed."""
from pathlib import Path
import os,sys,json,hashlib,shutil,subprocess as sp,re,time,collections
if not __debug__:raise RuntimeError('assertions required')
sys.path.insert(0,str(Path(__file__).resolve().parent))
def h(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def dump(path,v):path.write_bytes((json.dumps(v,sort_keys=True,indent=2)+'\n').encode())
def raw(path):return json.loads(path.read_bytes())
def snap(path):
    return {f.name:(h(f)if f.is_file()else 'directory')for f in path.iterdir()}
win=os.name=='nt'
platform='windows-x64' if win else 'linux-x64'
ext='.exe' if win else ''
cc='gyeol.exe' if win else 'gyeol-linux-x64'
gate='gyeol-cert'+ext
check='gyeol-verify'+ext
env={'PATH':''}
if win:env.update((k,os.environ[k])for k in ['SystemRoot','WINDIR','TEMP','TMP']if k in os.environ)
def observe(cmd,folder,report):
    replay=cmd[1]=='verify'
    phases=[]
    for family in range(5):
        phases.extend(['evidence','header'])
        if family or not replay:phases.append('build')
        phases.append('build')
    if win:
        from cert_job_windows import observed
        proc,rows=observed(cmd,folder,env)
        assert all(v['sibling'] and v['exit']==0 and v['begin']<v['end']for v in rows)
        assert len({r['pid'] for r in rows})==len(rows)
        broker=rows[1]
        assert all(broker['begin']<=r['begin'] and r['end']<=broker['end'] for r in rows[2:])
    else:
        rawtrace=report/'executions.txt'
        proc=sp.run(['/usr/bin/strace','-qq','-f','-s','2048','-e','trace=execve','-o',rawtrace,*cmd],env=env,cwd=folder,capture_output=True,timeout=90)
        rows=[];success=[]
        for line in rawtrace.read_text().splitlines():
            child=re.fullmatch(r'(\d+)\s+--- SIGCHLD \{si_signo=SIGCHLD, si_code=CLD_EXITED, si_pid=(\d+), si_uid=\d+, si_status=0, .+\} ---',line)
            if child:
                success.append(tuple(map(int,child.groups())))
                continue
            m=re.match(r'(\d+)\s+execve\("([^"]+)", (\[.*?\]), .*?\)\s+=\s+0$',line)
            assert m,line
            binary=Path(m[2]);argv=json.loads(m[3])
            assert binary.parent==cmd[0].parent
            rows.append(dict(pid=int(m[1]),image=binary.name,argv=argv[1:]))
        assert rows[0]['pid']==rows[1]['pid'] and len(set(p['pid']for p in rows))==3+len(phases)
        assert success==[(rows[1]['pid'],r['pid'])for r in rows[2:]],success
        verbs=[r['argv'][1] for r in rows if r['image']==cc and r['argv'][:1]==['dev']]
        assert verbs==phases, verbs
        assert rows[2]['argv'][1:]==rows[-1]['argv'][1:]
        stage=rows[2]['argv'][1]
        assert re.fullmatch(r'gyeol-stage-[0-9]+',stage)
        expected=[]
        for family in range(5):
            unit=f'{stage}/u{family}'
            reference=f'{stage}/r{family}'
            outputs=[('evidence',unit+'.gev'),('header',reference+'.h')]
            if family or not replay:outputs.append(('build',unit+'.bin'))
            outputs.append(('build',reference+'.bin'))
            for operation,dst in outputs:
                expected.append(['dev',operation,unit+'.gy','--target',platform,'-o',dst])
        assert [r['argv'] for r in rows[3:-1]]==expected
        assert [r['argv'][0]for r in rows if r['image']==check]==['--project-plan','--project-audit']
    dump(report/'executions.json',rows)
    assert not proc.returncode and not proc.stderr,(proc.returncode,proc.stderr,proc.stdout[:430])
    assert [t['image']for t in rows]==[cc,gate,check]+[cc]*len(phases)+[check],len(rows)
    return proc
def main(tools,sample,dest):
    install=raw(tools/'installation.json')
    assert install['target']==platform and all(h(tools/k)==v for k,v in install['sha256'].items())
    assert h(sample/'gyeol.policy.json')==install['policySha256']
    dest.mkdir(parents=True,exist_ok=False)
    src=(sample/'bill.gy').read_bytes()
    mutations=[
      ('no-spec',b'\n'.join(t if not t.startswith(b'@spec')else b'' for t in src.split(b'\n')),'declaration_missing'),
      ('no-contract',b'\n'.join(t if not t.startswith(b'@machine_contract')else b'' for t in src.split(b'\n')),'declaration_missing'),
      ('no-nmh',src.replace(b'nmh:data ',b''),'nmh_required'),
      ('no-verifier',src,'tool_identity'),
      ('no-policy',src,'policy_missing'),
      ('no-broker',src,'certifier_unavailable')]
    baseline=dest/'ordinary';baseline.mkdir()
    shutil.copyfile(sample/'gyeol.policy.json',baseline/'gyeol.policy.json')
    (baseline/'bill.gy').write_bytes(src)
    results=[]
    def call(root,folder,case,cmd,reason=None):
        before=snap(folder)
        t=time.monotonic_ns()
        if case=='ordinary':
            trace=dest/('trace-'+cmd[0]);trace.mkdir()
            proc=observe([root/cc,*cmd],folder,trace)
        else:proc=sp.run([root/cc,*cmd],cwd=folder,env=env,stdin=sp.DEVNULL,capture_output=True,timeout=120)
        detail=(case,cmd,proc.returncode,proc.stdout[:500],proc.stderr[:280])
        assert not proc.stderr,detail
        row=json.loads(proc.stdout)
        decision=row.get('cause',row).get('reason')
        if reason:
            assert proc.returncode in [1,2] and not row['ok'] and row['certified']is False and decision==reason,detail
            assert before==snap(folder),('output changed',case,cmd)
        elif case=='explicit-development':
            assert not proc.returncode and row=={'ok':True,'certified':False,'mode':'development'}
            assert not (folder/(cmd[-1]+'.gyeol.json')).exists()
        else:
            assert not proc.returncode and row['ok'] and row['certified'] is True,detail
        results.append(dict(case=case,argv=cmd,ns=time.monotonic_ns()-t,status=proc.returncode,response=row,
                            changed=sorted(k for k,v in snap(folder).items() if before.get(k)!=v)))
        dump(dest/'rows.json',results)
    name='verified'+ext
    commands=[['build','bill.gy','-o',name],['check','bill.gy'],
              ['proof','bill.gy','-o','arith.json'],['header','bill.gy','-o','api.h'],
              ['object','bill.gy','-o','code.obj'],['verify','bill.gy','-o',name]]
    for cmd in commands:call(tools,baseline,'ordinary',cmd)
    image=h(baseline/name)
    receipt=raw(baseline/(name+'.gyeol.json'))
    assert receipt['imageSha256']==image and receipt['sourceSha256']==h(baseline/'bill.gy')
    assert receipt['policySha256']==install['policySha256'] and receipt['requiresTrustedReplay'] is True
    expected={'executable':name,'header':'api.h','object':'code.obj','proof':'arith.json'}
    assert receipt['artifactSha256ByKind']=={key:h(baseline/output) for key,output in expected.items()}
    for key,output in expected.items():
        assert raw(baseline/(output+'.gyeol.json'))==receipt
    assert len(set(item['response']['imageSha256'] for item in results))==1
    assert all(item['response']['imageSha256']==image for item in results)
    for key,code,reason in mutations:
        folder=dest/key;folder.mkdir()
        local=tools
        if key in ['no-verifier','no-broker']:
            local=dest/(key+'-tools');local.mkdir()
            for k,v in install['sha256'].items():
                if k!=(check if key=='no-verifier'else gate):
                    shutil.copy2(tools/k,local/k)
                    assert h(local/k)==v
        (folder/'bill.gy').write_bytes(code)
        if key!='no-policy':shutil.copyfile(sample/'gyeol.policy.json',folder/'gyeol.policy.json')
        for cmd in commands:
            if cmd[0]=='verify':
                for tail in ('','.gyeol.json'):shutil.copyfile(baseline/(name+tail),folder/(name+tail))
            call(local,folder,key,cmd,reason)
    dev=dest/'development';dev.mkdir()
    (dev/'hello.gy').write_bytes(b'fn main(n:i64)->i64{return n*2+1;}\n')
    call(dest/'no-broker-tools',dev,'explicit-development',['dev','build','hello.gy','-o','demo'+ext])
    v=sp.run([dev/('demo'+ext),'9'],cwd=dev,capture_output=True,timeout=5)
    assert v.returncode==0 and not v.stderr and int(v.stdout)==19
    assert len(results)==43
    final=dict(ok=True,host=platform,trust=install,ordinary=6,refused=36,explicitDevelopment=1,
               image=image,devResult=19,emptyPath=not env['PATH'],noArtifactsOnRefusal=True,
               observed={cmd[0]:dict(collections.Counter(r['image'] for r in raw(dest/('trace-'+cmd[0])/'executions.json'))) for cmd in commands},
               compilerCalls={cmd[0]:len(raw(dest/('trace-'+cmd[0])/'executions.json'))-4 for cmd in commands})
    dump(dest/'result.json',final)
    print('PUBLIC CLI',platform,len(results),final['compilerCalls'],image,flush=True)
if __name__=='__main__':main(*(Path(x).resolve() for x in sys.argv[1:]))
