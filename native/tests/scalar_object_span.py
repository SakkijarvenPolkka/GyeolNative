"""Exercise actual emitted leaves across the earlier 128 KiB boundary.
Run from native/ in an unpacked release on Linux x64.
"""
from pathlib import Path
import json, subprocess, sys, tempfile
NATIVE=Path.cwd()
cc=NATIVE/'build/gyeol-linux-x64'
verify=NATIVE/'build/gyeol-verify'

def run(*args, ok=True):
    p=subprocess.run(args,cwd=work,capture_output=True,timeout=120)
    assert not p.stderr and (p.returncode==0)==ok,(args,p.returncode,p.stderr,p.stdout[:280])
    data=json.loads(p.stdout)
    assert data['ok']==ok,data
    return data

out=[]
with tempfile.TemporaryDirectory() as folder:
    work=Path(folder)
    for target,count in [('linux-x64',50000),('windows-x64',52781)]:
        claim=f'@spec {{range0:0 1 work:64 proof:poly result:mul(x0,{count})}}'
        body=f'fn scale(x:i64)->i64{{var y=0;for i in 0..{count} {{y=y+x;}} return y;}}'
        def write(decl):
            (work/'scale.gy').write_text(decl+'\n'+body)
        write(claim)
        for mode,filename in [('proof','proof.json'),('object','app.o'),('header','app.h')]:
            run(cc,mode,'scale.gy','--target',target,'--force','-o',filename)
        row=json.loads((work/'proof.json').read_bytes())['exports'][0]
        size=len(row['hex'])//2
        assert size>131072 and row['proof']['bytes']==size
        # Hosted compilation must embed the same verified leaf, even
        # when the call wrapper is placed by concurrent code generation.
        (work/'hosted.gy').write_text((work/'scale.gy').read_text()+
                                     '\nfn main(x:i64)->i64{return scale(x);}')
        for jobs in (1, 2):
            run(cc,'build','--jobs',str(jobs),'hosted.gy','--target',target,
                '--force','-o','hosted'+str(jobs))
        machine=(work/'hosted1').read_bytes()
        assert machine==(work/'hosted2').read_bytes() and bytes.fromhex(row['hex']) in machine
        if target=='linux-x64':
            for x in (0,1):
                assert subprocess.check_output([work/'hosted1',str(x)],timeout=15).strip()==str(x*count).encode()
        ok=run(verify,'proof.json','--object','app.o','--work','64')
        assert ok['objectCompared'] and ok['exports'][0]['cases']==2
        mutated=bytearray((work/'app.o').read_bytes())
        mutated[row['offset']+size-2]^=1
        (work/'changed.o').write_bytes(mutated)
        refused=run(verify,'proof.json','--object','changed.o','--work','64',ok=False)
        assert refused['reason']=='object_mismatch'
        cli=[sys.executable,'-IBS',NATIVE/'bootstrap/scalar.py','source','scale.gy','--target',target]
        assert run(*cli,'--max-bytes',str((work/'proof.json').stat().st_size))['exports'][0]['cases']==2
        assert run(*cli,'--max-bytes','100',ok=False)['reason']=='spec_budget'
        assert run(*cli,'--max-bytes','0',ok=False)['reason']=='usage'
        write(claim.replace(f'x0,{count}',f'x0,{count+1}'))
        bad=run(cc,'proof','scale.gy','--target',target,'-o','wrong.json',ok=False)
        assert bad['contractFailure']['reason']=='spec_mismatch'
        def contract(n):
            write(claim+f'\n@machine_contract {{target:x86_64 max_bytes:{n} max_stack:0 allow_calls:false}}')
            return run(cc,'object','scale.gy','--target',target,'-o','contract.o','--force',ok=(n==size))
        assert contract(size)['ok']
        short=contract(size-1)
        failure=short['contractFailure']
        assert failure['actual']==size and failure['limit']==size-1,short
        out.append(dict(target=target,leafBytes=size,objectCompared=True,mutant=refused['reason'],
                        wrongFormula=bad['contractFailure']['reason'],shortLimit=failure['reason']))
print(json.dumps(dict(ok=True,checks=out),indent=2))
