"""Out-of-suite arithmetic families drawn after the local commit was frozen.

The input policy, independent oracle, tools and per-artifact checks stay fixed.
The generator has no access to compiler sources. Replays use the same salt.
"""
from pathlib import Path
import json,os,hashlib,subprocess as sp,sys,time
def digest(raw):return hashlib.sha256(raw).hexdigest()
def sha(p):return digest(p.read_bytes())
def record(p,doc):p.write_bytes((json.dumps(doc,ensure_ascii=False,sort_keys=True,indent=2)+'\n').encode())
def execute(plan,sample,tools,out):
    host='windows-x64' if os.name=='nt' else 'linux-x64'
    suffix='.exe' if os.name=='nt' else ''
    cc=tools/('gyeol.exe' if os.name=='nt' else 'gyeol-linux-x64')
    spec=json.loads(plan.read_bytes())
    assert sha(sample/'bill.gy')==spec['fixture'] and sha(sample/'gyeol.policy.json')==spec['policy']
    assert all(sha(tools/file)==v for file,v in spec['installations'][host]['sha256'].items())
    code=(sample/'bill.gy').read_text('utf-8')
    out.mkdir(exist_ok=False)
    report=dict(ok=False,host=host,commit=spec['commit'],planSha256=sha(plan),cases=[])
    rates=[500]
    for i in range(50):rates.append(rates[-1]+17)
    def invoke(work,argv):
        t=time.perf_counter_ns()
        proc=sp.run(argv,cwd=work,capture_output=True,input=b'',timeout=160)
        return proc,time.perf_counter_ns()-t
    for j in range(spec['caseCount']):
        path=out/('t'+str(j));path.mkdir()
        key=hashlib.sha256(bytes.fromhex(spec['salt'])+bytes.fromhex(spec['commit'])+bytes([j])).digest()
        units='quantity'+key[:2].hex()
        rebate='credit'+key[2:4].hex()
        left='subtotal'+key[4:6].hex()
        right='adjustment'+key[6:8].hex()
        if j%2==0:
            # Rate partitioning. Reorder the two products and distribute the credit.
            d=2+key[8]%13
            a,b=d,17-d
            first=f'{a}*{units} - {rebate}'
            final=f'{units}*(UNIT_PRICES[1]-{a})'
            folded=f'{units}*{b}',final
            answer=f'{right}+{left}' if key[9]&1 else f'{left}+{right}'
            family='partition'
        else:
            # Offset cancellation. Charge a higher unit rate, then undo it.
            d=2+key[8]%27
            a,b=17+d,d
            first=f'{units}*(UNIT_PRICES[1]+{d})'
            folded=f'{units}*{a}',first
            final=f'{rebate}+{b}*{units}'
            answer=f'{left}-{right}'
            family='offset'
        body=f'let {left}={first};\n    let {right}={final};\n    return {answer};'
        before='let energy = units * UNIT_PRICES[1];\n    return energy - rebate;'
        assert code.count(before)==1
        src=code.replace(before,body).replace('units:i64, rebate:i64',f'{units}:i64,{rebate}:i64',1)
        if key[10]&1:src=src.replace('usage_charge(units, rebate) + BASE_FEE','BASE_FEE + usage_charge(units, rebate)')
        (path/'gyeol.policy.json').write_bytes((sample/'gyeol.policy.json').read_bytes())
        file=path/'app.gy';file.write_bytes(src.encode())
        name='program'+suffix
        cmd=[cc,'build','app.gy','-o',name]
        p,ns=invoke(path,cmd)
        row=dict(index=j,family=family,a=a,b=b,sourceSha256=sha(file),buildNs=ns,exit=p.returncode,decision=json.loads(p.stdout))
        report['cases'].append(row)
        record(out/'result.json',report)
        assert not p.returncode and not p.stderr and row['decision']['certified'],(j,p.stdout[:560],p.stderr[:124])
        raw=json.loads((path/(name+'.gyeol.json')).read_bytes())
        assert len(raw['cases'])==5
        for c in raw['cases']:
            assert len(c['replay']['exports'])==2 and all(item['cases']==408 for item in c['replay']['exports'])
        row['staticCost']=[c['staticCost'] for c in raw['cases']]
        row['samples']=[]
        for x,y in [(0,0),(0,7),(50,7),(27,4),(1,1)]+[(key[k]%51,key[k+1]%8) for k in range(11,30,2)]:
            p,_=invoke(path,[path/name,str(x),str(y)])
            assert p.returncode==0 and not p.stderr and int(p.stdout)==rates[x]-y,(j,x,y,p)
            row['samples'].append([x,y,int(p.stdout)])
        p,_=invoke(path,[cc,'verify','app.gy','-o',name])
        assert not p.returncode and json.loads(p.stdout)['imageSha256']==sha(path/name)
        # Retain the earlier number-only form as a distinct negative
        # control. It still returns the same fee but discards the table.
        previous=src.replace(folded[1],folded[0],1)
        assert previous!=src and 'UNIT_PRICES[1]' not in previous
        (path/'unbound.gy').write_bytes(previous.encode())
        p,_=invoke(path,[cc,'check','unbound.gy','--json'])
        unbound=json.loads(p.stdout)
        assert p.returncode and not unbound['certified'] and unbound['cause']['reason']=='inactive_constant'
        row['missingData']=unbound['cause']
        wrong=src.replace(first,first.replace(str(a)+'*',str(a+1)+'*',1) if family=='partition'
                          else first.replace('+'+str(d)+')','+'+str(d+1)+')',1),1)
        assert wrong!=src
        (path/'wrong.gy').write_bytes(wrong.encode())
        p,_=invoke(path,[cc,'build','wrong.gy','-o','wrong'+suffix])
        bad=json.loads(p.stdout);cause=bad['cause']
        assert p.returncode and not bad['certified'] and cause['reason']=='spec_mismatch'
        assert cause['expected']!=cause['actual'] and not (path/('wrong'+suffix)).exists()
        assert not (path/('wrong'+suffix+'.gyeol.json')).exists()
        row['wrong']=cause
        print('CHALLENGE',host,j,family,'ok',flush=True)
    report['ok']=True
    record(out/'result.json',report)
    return report
if __name__=='__main__':
    if not __debug__:raise RuntimeError('assertions required')
    result=execute(*[Path(x).resolve() for x in sys.argv[1:]])
    print('completed',len(result['cases']),sum(len(c['samples']) for c in result['cases']))
