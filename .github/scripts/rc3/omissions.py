"""Remove one declaration at one node while preserving the other node, policy,
warm snapshot, executable and receipt. No compiler source or shell is used."""
from pathlib import Path
import sys,os,shutil,time,json,hashlib,subprocess as sp
if not __debug__:raise RuntimeError('enable assertions')
def h(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def j(p):return json.loads(p.read_bytes())
def dump(p,v):p.write_bytes((json.dumps(v,sort_keys=True,indent=2)+'\n').encode())
def snap(folder):return {p.name:h(p)if p.is_file()else'directory'for p in folder.iterdir()}
def main(tools,sample,out):
    win=os.name=='nt';host='windows-x64' if win else 'linux-x64'
    cc=tools/('gyeol.exe' if win else 'gyeol-linux-x64')
    plan=j(tools/'installation.json')
    assert plan['target']==host and all(h(tools/n)==v for n,v in plan['sha256'].items())
    assert h(sample/'gyeol.policy.json')==plan['policySha256']
    env={'PATH':''}
    if win:env.update({k:os.environ[k] for k in ['SystemRoot','WINDIR']})
    out.mkdir()
    leaf=out/'case';leaf.mkdir()
    src=sample/'bill.gy'
    lines=src.read_bytes().splitlines(keepends=True)
    policy=leaf/'gyeol.policy.json';shutil.copyfile(sample/policy.name,policy)
    f=leaf/src.name;shutil.copyfile(src,f)
    first='original'+('.exe'if win else'')
    cache='bill.gic'
    inputs=j(policy);slots=[item['name'] for item in inputs['functions']]
    assert slots[-1]=='main'and len(slots)>1
    events=[];result=dict(ok=False,host=host,tool=h(cc),policy=h(policy),events=events)
    def call(case,cmd,expect=None):
        before=snap(leaf)
        start=time.monotonic_ns()
        p=sp.run([cc,*cmd],cwd=leaf,env=env,input=b'',capture_output=True,timeout=110)
        row=dict(case=case,argv=cmd,exit=p.returncode,ns=time.monotonic_ns()-start,source=h(f),response=json.loads(p.stdout),stderr=p.stderr.decode())
        events.append(row)
        row['changed']=sorted(k for k in set(before)|set(snap(leaf))if before.get(k)!=snap(leaf).get(k))
        dump(out/'coverage.json',result)
        assert not p.stderr,row
        obj=row['response']
        if expect:
            assert p.returncode and obj.get('certified')is False and obj['ok']is False,row
            assert obj.get('cause',obj).get('reason')==expect,row
            assert before==snap(leaf),row
        else:
            assert not p.returncode and obj.get('certified')is True and obj['ok']is True and obj['scope']=='closed-scalar-v1',row
            assert obj['policySha256']==plan['policySha256']
        return obj
    assert not (leaf/cache).exists()
    cold=call('approved-cold',['build',f.name,'-o',first,'--incremental',cache])
    image=h(leaf/first);receipt=h(leaf/(first+'.gyeol.json'));snapshot=h(leaf/cache)
    assert cold['imageSha256']==image and cold['cacheSnapshotPresent']is True
    assert cold['developmentEngine']['incremental']['cache']=='written' and cold['developmentEngine']['certified']is False
    warm='warm'+('.exe' if win else'')
    hot=call('approved-warm',['build',f.name,'-o',warm,'--incremental',cache])
    assert hot['cacheSnapshotPresent']is True and h(leaf/warm)==image and h(leaf/(warm+'.gyeol.json'))==receipt
    assert hot['developmentEngine']['incremental']['cache']=='hit'and hot['developmentEngine']['certified']is False
    assert snapshot==h(leaf/cache)
    claims=[i for i,line in enumerate(lines)if line.startswith(b'@spec ')]
    limits=[i for i,line in enumerate(lines)if line.startswith(b'@machine_contract ')]
    assert len(limits)==len(claims)==len(slots)
    for owner,position,other in zip(slots,claims,limits):
        for marker,index,reason in [('spec',position,'declaration_missing'),('machine_contract',other,'declaration_missing'),('nmh',position,'nmh_required')]:
            delta=lines.copy()
            if marker=='nmh':
                assert delta[index].count(b'nmh:data ')==1
                delta[index]=delta[index].replace(b'nmh:data ',b'')
            else:delta[index]=b'\n'
            f.write_bytes(b''.join(delta))
            assert h(f)!=h(src)
            label=owner+'/'+marker
            for cmd in [['check',f.name,'--json'],['build',f.name,'-o','forbidden','--incremental',cache],['verify',f.name,'-o',first]]:
                call(label,cmd,reason)
                assert h(leaf/first)==image and h(leaf/cache)==snapshot and h(leaf/(first+'.gyeol.json'))==receipt
            shutil.copyfile(src,f)
    for cmd in [['check-many',f.name,f.name,'--json'],['build-many','-o','many',f.name,f.name]]:
        call('multi-unit',cmd,'unsupported_profile')
    call('restored',['verify',f.name,'-o',first])
    assert h(leaf/cache)==snapshot and h(policy)==plan['policySha256'] and h(f)==h(src)
    result.update(ok=True,owners=slots,individualOmissions=len(slots)*9,positive=3,unsupported=2,image=image,receipt=receipt,snapshot=snapshot)
    dump(out/'coverage.json',result)
    print('NODE COVERAGE',host,len(events),'individual omissions',len(slots)*9,flush=True)
if __name__=='__main__':main(*(Path(k).resolve()for k in sys.argv[1:]))
