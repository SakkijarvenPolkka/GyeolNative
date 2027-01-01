"""Compare identical source, contract-only edits and independent decoded-image replay.
Run with a candidate compiler and its separately built verifier in a fresh output directory.
"""
from pathlib import Path
from copy import deepcopy
from hashlib import sha256
import argparse,json,runpy,sys

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    for name in ['native','compiler','verifier','out']:
        cli.add_argument('--'+name,required=True,type=Path)
    cli.add_argument('--target',choices=['windows-x64','linux-x64','both'],default='both')
    a=cli.parse_args()
    q=runpy.run_path(str(a.native.resolve()/'tests/leaf_resources.py'))
    Probe,declared,trial,issue,write,require=[q[x] for x in ['Probe','declared','trial','issue','write_json','require']]
    a.out.mkdir()
    data=dict(complete=False,commands=[],compiler=sha256(a.compiler.read_bytes()).hexdigest(),
              verifier=sha256(a.verifier.read_bytes()).hexdigest())
    try:
        for target in (['windows-x64','linux-x64'] if a.target=='both' else [a.target]):
            d=a.out.resolve()/target
            d.mkdir()
            p=Probe(str(a.compiler.resolve()),str(a.verifier.resolve()),target,d,data['commands'])
            src=declared('max_literals: 1 max_rodata_bytes: 0 branchless: true')
            relax=src.replace('max_literals: 1','max_literals: 2')
            tight=src.replace('max_literals: 1','max_literals: 0')
            wrong=src.replace('result: max(x0,0)','result: x0')
            require(len({src,relax,tight,wrong})==4,'contract variants')
            path=d/'meter.gy'
            cache=d/'meter.gic'
            def snapshot():
                if not cache.exists():return None
                return (cache.stat().st_size,sha256(cache.read_bytes()).hexdigest(),cache.stat().st_mtime_ns)
            def build(label,text,state=None,deny=None):
                previous=snapshot()
                path.write_bytes(text.encode())
                dst=d/(label+'.bin')
                options=['--incremental','meter.gic'] if state else []
                result=p.run(label,[p.compiler,'build',path.name,'--target',target,'-o',dst.name,*options],
                             1 if deny else 0,code='S324' if deny else None)
                p.report[-1]['source']=text
                require(dst.is_file()==(not deny),(label,'publication'))
                now=snapshot()
                p.report[-1].update(cacheBefore=previous,cacheAfter=now)
                if deny or state in ('hit',None):
                    require(previous==now,(label,'unexpected cache write'))
                if state=='written':
                    require(now and now!=previous and (not previous or now[1]!=previous[1]),(label,'no new snapshot'))
                if deny:
                    require(result['contractFailure']['reason']==deny,result)
                    return result['contractFailure']
                if state:require(result['incremental']['cache']==state,result)
                p.report[-1]['sha256']=sha256(dst.read_bytes()).hexdigest()
                return dst
            for label,text,limit in [('base',src,1),('relax',relax,2),('restore',src,1)]:
                issue(p,label+'-entry',text,'check')
                ref=build(label+'-fresh',text)
                doc,obj,metrics=trial(p,label,text)
                require((metrics['maxLiterals'],metrics['immediateLoads'])==(limit,1),metrics)
                symbols=write(p,issue(p,label,text,'inspect'))
                proof=write(p,doc)
                for state in ['written','hit']:
                    exe=build(label+'-'+state,text,state)
                    require(exe.read_bytes()==ref.read_bytes(),(label,state))
                    verdict=p.run(label+'-'+state+'-independent',
                        [p.verifier,proof,'--object',obj,'--image',exe.name,'--reference',ref.name,'--symbols',symbols],0)
                    require(verdict['scope']=='scalar-image',verdict)
                    require(verdict['exports'][0]['resources']['maxLiterals']==limit,verdict)
                if label!='base':continue
                for tag,edit,why,reason in [('tight',tight,'max_literals','resource_limit'),
                                            ('wrong',wrong,'spec_mismatch','spec_mismatch')]:
                    rejected=build(tag+'-fresh',edit,deny=why)
                    for cmd in ('check','proof'):
                        failed=issue(p,tag+'-entry',edit,cmd,'S324',dict(reason=why))
                        want=dict(rejected)
                        if cmd=='proof' and 'objectOffset' in want:
                            # check/build report the internal ELF staging coordinate.
                            # proof reports the public target object coordinate.
                            stage=Probe(p.compiler,p.verifier,'linux-x64',d,data['commands'])
                            internal=issue(stage,tag+'-stage',src,'proof')['exports'][0]
                            internal_obj=issue(stage,tag+'-stage',src,'object')
                            external=doc['exports'][0]
                            require(internal['hex']==external['hex'],(tag,'staged instruction mismatch'))
                            code=bytes.fromhex(external['hex'])
                            relative=want['objectOffset']-internal['offset']
                            require(0<=relative<len(code),(tag,'internal offset',relative))
                            for row,file in [(internal,internal_obj),(external,obj)]:
                                buf=(d/file).read_bytes()
                                offset=row['offset']
                                require(buf[offset:offset+len(code)]==code,(tag,file,'body'))
                                at=offset+relative
                                require(buf[at]==want['opcodeByte'] and
                                        buf[at:at+len(want['byteWindow'])]==bytes(want['byteWindow']),
                                        (tag,file,'opcode or byte window',want))
                            want['objectOffset']=external['offset']+relative
                        require(failed['contractFailure']==want,(tag,cmd,failed,want))
                    cold=d/'cold.gic'
                    dest=d/(tag+'-cold.bin')
                    cold_result=p.run(tag+'-cold',[p.compiler,'build',path.name,'--target',target,
                        '-o',dest.name,'--incremental',cold.name],1,code='S324')
                    require(not cold.exists() and not dest.exists() and cold_result['contractFailure']==rejected,
                            (tag,'rejected cold publication',cold_result))
                    require(build(tag+'-cached',edit,'reject',why)==rejected,(tag,'diagnostic changed'))
                    altered=deepcopy(doc)
                    if tag=='tight':altered['exports'][0]['proof']['maxLiterals']=0
                    else:altered['exports'][0]['spec']['result']='x0'
                    independent=p.check(tag+'-independent',altered,1,reason,options=['--object',obj])
                    if tag=='wrong':
                        for key,value in dict(inputs=[-20],expected=-20,actual=0).items():
                            require(rejected[key]==value and independent[key]==value,(key,rejected,independent))
                    else:
                        require(rejected['actual']==independent['actual']==1 and
                                rejected['limit']==independent['limit']==0,(rejected,independent))
                    restored=build(tag+'-restore-hit',src,'hit')
                    require(restored.read_bytes()==ref.read_bytes(),(tag,'accepted cache damaged'))
        data['complete']=True
    finally:
        with (a.out/'cache-contract.json').open('x',encoding='utf8') as h:json.dump(data,h,indent=2)
    print(json.dumps(dict(complete=True,commands=len(data['commands']))))
if __name__=='__main__':main()
