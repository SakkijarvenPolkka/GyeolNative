"""Replay a fixed sequence of authored source submissions on two native compilers.

No API calls or token estimates. These are known examples and public oracles.
Source and compiler reply tokens exclude the cost of authoring a solution.
"""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
import argparse,json,os,subprocess,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from tokens import vocabulary,encode
from variants import root,cc,host,win,suffix

def replay(compiler,cases,ranks,work,current):
    env={'PATH':''}
    if win: env.update({k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ})
    def run(cmd):
        begin=perf_counter_ns()
        p=subprocess.run(cmd,cwd=work,input=b'',capture_output=True,env=env,timeout=15)
        duration=perf_counter_ns()-begin
        assert p.returncode in (0,1) and not p.stderr,(p.returncode,p.stderr[:128])
        return p.returncode,p.stdout.decode('utf8').replace('\r\n','\n'),duration
    status,version,_=run([compiler,'--version'])
    assert status==0 and version.strip()==('0.2.0-preview.26-dev' if current else '0.2.0-preview.15')
    def count(text): return len(encode(text,ranks)) if ranks else None
    started=perf_counter_ns()
    rows=[]
    for i,c in enumerate(cases):
        row={'id':c['id'],'attempts':[]}
        rows.append(row)
        src=work/'case.gy'
        for key in ('short','retry'):
            if key not in c: break
            source=c[key]
            src.write_bytes(source.encode())
            out=work/(str(i)+key+suffix)
            assert not out.exists()
            status,text,ns=run([compiler,'build',src,'-o',out])
            reply=json.loads(text)
            assert reply['ok']==(status==0) and out.is_file()==reply['ok']
            trial=dict(buildNs=ns,exeNs=0,sourceTokens=count(source),diagnosticTokens=count(text) if status else 0,
                       sourceSHA256=sha256(src.read_bytes()).hexdigest(),code=reply.get('code'),span=reply.get('span'),
                       compiled=reply['ok'],checks=0,passed=False)
            row['attempts'].append(trial)
            if status: continue
            for inputs,want in c['tests']:
                ret,result,elapsed=run([out,*map(str,inputs)])
                trial['exeNs']+=elapsed
                if ret!=0 or result!=want+'\n': break
                trial['checks']+=1
            if trial['checks']==len(c['tests']):
                trial['passed']=True
                break
    wall=perf_counter_ns()-started
    attempts=[a for r in rows for a in r['attempts']]
    summary=dict(cases=len(rows),attempts=len(attempts),retries=len(attempts)-len(rows),
                 compiledFirst=sum(r['attempts'][0]['compiled'] for r in rows),
                 passedFirst=sum(r['attempts'][0]['passed'] for r in rows),
                 passedFinal=sum(r['attempts'][-1]['passed'] for r in rows),
                 outputChecks=sum(a['checks'] for a in attempts),
                 buildNs=sum(a['buildNs'] for a in attempts),exeNs=sum(a['exeNs'] for a in attempts),
                 harnessWallNs=wall,modelWallNs=None,modelTokens=None)
    if ranks:
        summary.update(encoding='o200k_base',submittedSourceTokens=sum(a['sourceTokens'] for a in attempts),
                       diagnosticTokens=sum(a['diagnosticTokens'] for a in attempts))
    return dict(compilerSHA256=sha256(compiler.read_bytes()).hexdigest(),summary=summary,rows=rows)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--peer',type=Path,required=True,help='compiled d94f2d6 preview 15 peer')
    parser.add_argument('--vocab',type=Path)
    parser.add_argument('--save',type=Path)
    args=parser.parse_args()
    cases=json.loads((root/'bench/compact.json').read_bytes())
    ranks=vocabulary(args.vocab) if args.vocab else None
    result=dict(host=host,blind=False,modelInvocations=0,scope='fixed submission replay',peerRevision='d94f2d6')
    for key,compiler in [('peer',args.peer.resolve()),('current',cc)]:
        with TemporaryDirectory(dir=root/'build',prefix='replay-') as folder:
            result[key]=replay(compiler,cases,ranks,Path(folder),key=='current')
    peer=result['peer']; current=result['current']
    failed=[(r['id'],a['code'],a['span']) for r in peer['rows'] for a in r['attempts'] if not a['compiled']]
    assert failed==[('coordinates','S201',{'start':16,'end':17})],failed
    for name,expected in [('peer',9),('current',10)]:
        s=result[name]['summary']
        assert s['cases']==10 and s['compiledFirst']==s['passedFirst']==expected,s
        assert s['passedFinal']==10 and s['outputChecks']==29 and s['retries']==10-expected,s
    assert all(a['attempts'][0]['sourceSHA256']==b['attempts'][0]['sourceSHA256']
               for a,b in zip(peer['rows'],current['rows'],strict=True))
    if args.save:
        with args.save.open('x',encoding='utf8',newline='\n') as f:
            f.write(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(blind=False,peer=peer['summary'],current=current['summary'])))

if __name__=='__main__': main()
