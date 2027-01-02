"""Replay all audited product types through the user-facing CLI and reject swapped or damaged bytes."""
import argparse, hashlib, json, os, subprocess, sys
from pathlib import Path
from tempfile import TemporaryDirectory
CC = 'gyeol.exe' if os.name=='nt' else 'gyeol-linux-x64'
HOST = 'windows-x64' if os.name=='nt' else 'linux-x64'
ROOT=Path(__file__).resolve().parents[1]
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def receipt(p):return p.with_name(p.name+'.gyeol.json')
def exercise(tool,target,d):
    src=d/'bill.gy'
    for name in ('bill.gy','gyeol.policy.json'):
        (d/name).write_bytes((ROOT/'examples'/'certified-bill'/name).read_bytes())
    roles=('executable','object','proof','header')
    results=[]
    def run(*args,reject=None):
        inputs={p.name:digest(p) for p in d.iterdir() if p.is_file()}
        cmd=[tool,*args,'--target',target]
        proc=subprocess.run(cmd, cwd=d, capture_output=True, timeout=180)
        result=json.loads(proc.stdout)
        assert not proc.stderr,(cmd,proc.stderr)
        if reject:
            cause=result.get('cause',result)
            reason=cause.get('reason',cause.get('code'))
            assert proc.returncode in (1,2) and not result['ok'] and not result['certified'] and reason==reject,(cmd,result)
        else:
            assert proc.returncode==0 and result['ok'] and result['certified'],(cmd,result)
        after={p.name:digest(p) for p in d.iterdir() if p.is_file()}
        assert all(after.get(k)==v for k,v in inputs.items()),(cmd,inputs,after)
        if reject or args[0]=='verify':assert inputs==after,(cmd,after)
        assert not list(d.glob('gyeol-stage-*'))
        results.append(dict(args=args,code=proc.returncode,reason=reject))
        return result
    products={}
    for i,role in enumerate(roles):
        p=d/('product-'+str(i)+'.dat')
        result=run('build' if i==0 else role,src.name,'-o',p.name)
        products[role]=p
        assert result['artifactKind']==role and result['artifactSha256']==digest(p)
        assert result['receiptSha256']==digest(receipt(p))
    hashes={k:digest(p) for k,p in products.items()}
    assert len(set(hashes.values()))==len(roles)
    assert len({digest(receipt(p)) for p in products.values()})==1
    for i,(role,p) in enumerate(products.items()):
        report=json.loads(receipt(p).read_bytes())
        assert report['sourceSha256']==digest(src) and report['artifactSha256ByKind']==hashes
        assert report['cases'][0]['loweredSha256']==digest(src)
        result=run('verify',src.name,'-o',p.name,'--artifact',role)
        assert result['artifactKind']==role and result['artifactSha256']==hashes[role]
        assert result['receiptSha256']==digest(receipt(p)) and result['imageSha256']==hashes['executable']
        if i==0:
            assert run('verify',src.name,'-o',p.name)['artifactSha256']==hashes[role]
            continue
        run('verify',src.name,'-o',p.name,'--artifact',roles[i%3+1],reject='artifact_mismatch')
        bad=d/('mutated-'+str(i))
        data=bytearray(p.read_bytes());data[len(data)//2]^=1
        bad.write_bytes(data);receipt(bad).write_bytes(receipt(p).read_bytes())
        run('verify',src.name,'-o',bad.name,'--artifact',role,reject='artifact_mismatch')
        corrupt=d/('wrong-receipt-'+str(i))
        corrupt.write_bytes(p.read_bytes());receipt(corrupt).write_bytes(receipt(p).read_bytes()+b' ')
        run('verify',src.name,'-o',corrupt.name,'--artifact',role,reject='receipt_mismatch')
    run('verify',src.name,'-o',p.name,'--artifact','unknown',reject='unsupported_artifact')
    run('verify',src.name,'-o',p.name,'--artifact',role,'--artifact',role,reject='unsupported_argument')
    run('build',src.name,'-o','other','--artifact',role,reject='unsupported_argument')
    run('build',src.name,'-o','./cache.gic','--incremental','cache.gic',reject='cache_path')
    if HOST=='windows-x64':
        run('build',src.name,'-o','.\\Cache.gic','--incremental','cache.gic',reject='cache_path')
    return dict(target=target,hashes=hashes,tests=results)
if __name__=='__main__':
    if not __debug__:raise RuntimeError('Assertions required')
    p=argparse.ArgumentParser()
    p.add_argument('--tools',type=Path,required=True)
    p.add_argument('--target',default=HOST,choices=('linux-x64','windows-x64'))
    args=p.parse_args()
    with TemporaryDirectory(prefix='role-') as tmp:
        print(json.dumps(exercise(args.tools.resolve()/CC,args.target,Path(tmp)),sort_keys=True))
