"""Exercise the pinned release binaries and both target objects using only distributed inputs."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from check_packages import contents, sha, LABEL, VERSION
from build_verifiers import SCORE


def smoke(root,products):
    if not __debug__:
        raise RuntimeError('Assertions required')
    win=sys.platform=='win32'
    host='win64' if win else 'linux-x64'
    suffix='.exe' if win else ''
    compiler='gyeol.exe' if win else 'gyeol-linux-x64'
    verifier='gyeol-verify'+suffix
    checker='gyeol-recheck'+suffix
    portable=contents(root/(LABEL+host+'.zip'))
    examples=contents(root/(LABEL+'verifiers.zip'))
    assert examples['samples/score.gy']==SCORE
    result=dict(host=host, tools={},targets={},ok=False)
    with TemporaryDirectory() as scratch:
        folder=Path(scratch)
        env={'PATH':''}
        if win:
            env.update({k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ})
        for tool in [compiler,verifier,checker]:
            raw=portable['native/build/'+tool] if tool==compiler else examples[host+'/'+tool]
            assert sha(raw)==products[tool]
            result['tools'][tool]=sha(raw)
            (folder/tool).write_bytes(raw)
            (folder/tool).chmod(0o755)
        def call(tool,*args,status=0):
            proc=subprocess.run([folder/tool,*args],cwd=folder,env=env,input=b'',capture_output=True,timeout=90)
            assert proc.returncode==status and not proc.stderr,(tool,args,proc.returncode,proc.stdout[:230],proc.stderr[:230])
            return proc.stdout
        def check(tool,*args,refuse=False):
            doc=json.loads(call(tool,*args,status=int(refuse)))
            assert doc['ok']==(not refuse)
            return doc
        assert call(compiler,'--version').decode().strip()==VERSION
        (folder/'score.gy').write_bytes(SCORE)
        (folder/'wrong.gy').write_bytes(SCORE.replace(b'add(x0,1)',b'add(x0,3)'))
        for label,target,ext in [('win64','windows-x64','.obj'),('linux-x64','linux-x64','.o')]:
            base='score-'+label
            app=base+('.exe' if label=='win64' else '')
            proof=base+'.json'
            obj=base+ext
            row=result['targets'][target]={'outputs':{},'rejected':{}}
            for mode,dest in [('check',''),('build',app),('object',obj),('proof',proof),('header',base+'.h')]:
                tail=['-o',dest] if dest else ['--json']
                good=check(compiler,'dev',mode,'score.gy','--target',target,*tail)
                assert good == dict(ok=True,certified=False,mode='development')
                if dest:
                    raw=(folder/dest).read_bytes()
                    assert raw
                    if dest in (proof,obj):
                        assert raw==examples['samples/'+dest]
                    row['outputs'][mode]=sha(raw)
                bad='bad-'+dest
                invalid=['-o',bad] if dest else ['--json']
                r=check(compiler,'dev',mode,'wrong.gy','--target',target,*invalid,refuse=True)
                assert r['code']=='S324' and r['contractFailure']['reason']=='spec_mismatch' and not (folder/bad).exists()
                row['rejected'][mode]=r['code']
            if label==host:
                assert call(app,status=0)==(b'7\r\n' if win else b'7\n')
                row['execution']=dict(stdout=7,exit=0)
            valid=check(verifier,proof,'--object',obj)
            assert valid['objectCompared'] and valid['proofSha256']==row['outputs']['proof']
            code=bytearray((folder/obj).read_bytes())
            code[json.loads((folder/proof).read_bytes())['exports'][0]['offset']]^=1
            (folder/'one-bit.obj').write_bytes(code)
            wrong=check(verifier,proof,'--object','one-bit.obj',refuse=True)
            assert wrong['reason']=='object_mismatch'
            row['rejected']['tamperedObject']=wrong['reason']
        rows=[json.loads(s) for s in examples['samples/gap.jsonl'].splitlines()]
        assert rows==[[a,b,abs(a-b)] for b in range(-5,6) for a in range(-7,8)]
        for key in ('gap.json','gap.jsonl'):
            (folder/key).write_bytes(examples['samples/'+key])
        table=check(checker,'gap.json','gap.jsonl')
        assert table['scope']=='scalar-io'
        rows[84][-1]+=7
        (folder/'bad.jsonl').write_bytes(''.join(json.dumps(r)+'\n' for r in rows).encode())
        bad=check(checker,'gap.json','bad.jsonl',refuse=True)
        assert bad['reason']=='spec_mismatch'
        result.update(ok=True,version=VERSION,rows=len(rows),wrongRow=bad['reason'])
    return result


if __name__=='__main__':
    ap=ArgumentParser(description=__doc__)
    ap.add_argument('directory',type=Path)
    root=ap.parse_args().directory
    print(json.dumps(smoke(root,json.loads((root/'verification.json').read_bytes())['products']),indent=2,sort_keys=True))
