"""Synthetic fixtures exercise accounting rules only. They are not benchmark data."""
from pathlib import Path
from copy import deepcopy
import sys,json,subprocess
tool=Path(__file__).resolve().parents[1]/'bench/session_usage.py'
count=0
def check(ok,why):
    global count
    assert ok,why
    count+=1
def cli(op,data,code=0):
    raw=data if isinstance(data,bytes) else json.dumps(data).encode()
    p=subprocess.run([sys.executable,'-I','-B','-S',tool,op],input=raw,capture_output=True,timeout=10)
    check(p.returncode==code and b'PRIVATE' not in p.stdout and not p.stderr,p.stdout)
    return json.loads(p.stdout)

task=dict(id='one',tests=5,promptSHA256='1'*64,testsSHA256='2'*64)
base=dict(schema=1,model='test-model',budget=120,policySHA256='3'*64,
          arms=['gy','py','go'],tasks=[task],sessions=[])
def response(i,chat=False):
    if chat:
        return dict(object='chat.completion',model=base['model'],id=i,
                    usage=dict(prompt_tokens=15,completion_tokens=5,total_tokens=20),
                    choices=['PRIVATE'])
    return dict(object='response',model=base['model'],id=i,
                usage=dict(input_tokens=60,output_tokens=20,total_tokens=80,
                           input_tokens_details=dict(cached_tokens=55),
                           output_tokens_details=dict(reasoning_tokens=10)),output=['PRIVATE'])
def log(arm):
    start=dict(kind='start',arm=arm,task=task['id'],budget=base['budget'],policySHA256=base['policySHA256'],
               start='before_context',contextSHA256='4'*64,promptSHA256=task['promptSHA256'],notes='PRIVATE')
    gate=dict(kind='gate',seq=2,elapsedMs=7,run=5,failed=1,sourceSHA256='5'*64,testsSHA256='2'*64)
    return [start,dict(kind='response',seq=1,elapsedMs=3,response=response(arm+'1')),gate,
            dict(kind='response',seq=3,elapsedMs=10,response=response(arm+'2',True)),
            dict(gate,seq=4,elapsedMs=12,failed=0,sourceSHA256='6'*64),dict(kind='seal',requestCount=2)]
def lines(items): return b'\n'.join(json.dumps(x).encode() for x in items)
for arm in base['arms']:
    base['sessions'].append(cli('record',lines(log(arm))))
check(cli('receipt',dict(type='response.completed',response=response('x')))['usage']['total_tokens']==80,'cached')
first=cli('compare',base)
check(first['comparable'] and first['totals']==dict(gy=100,py=100,go=100),first)
check(all((r['inputTokens'],r['outputTokens'],r['calls'],r['gates'],r['timeToPassMs'])==(75,25,2,2,12)
          for r in first['rows']),first)
for mode in ('abort','missing','absent','budget','partial'):
    trial=deepcopy(base); session=trial['sessions'][0]; events=session['events']
    if mode=='abort': events[-1]=dict(kind='abort',seq=4,elapsedMs=12)
    if mode=='partial': events[-1]['run']=4
    if mode=='missing': events[0]['response']['usage']=None
    if mode=='absent': trial['sessions'].pop(0)
    if mode=='budget':
        events[0]['response']['usage'].update(input_tokens=81,total_tokens=101)
    result=cli('compare',trial,2)
    a=result['accounting']['gy']
    check(not result['comparable'] and result['totals'] is None and not result['rows'][0]['sessionTokens'],result)
    check(a['knownTokens']==dict(abort=100,missing=20,absent=0,budget=121,partial=100)[mode],a)
    check(a[dict(abort='failed',budget='overBudget').get(mode,'missing')]==1,a)
for mode in ('postpass','model','policy','prompt','budget','count','duplicate','start','elapsed','seq',
             'negative','bool','oracle','total','repeat','wrongarm'):
    trial=deepcopy(base); session=trial['sessions'][0]; events=session['events']
    r=events[0]['response']
    if mode=='postpass': events[1]['failed']=0
    if mode=='model': r['model']='different'
    if mode=='policy': session['policySHA256']='0'*64
    if mode=='prompt': session['promptSHA256']='0'*64
    if mode=='budget': session['budget']+=1
    if mode=='count': session['requestCount']=1
    if mode=='duplicate': r['id']='py1'
    if mode=='start': session['start']='after_spec'
    if mode=='elapsed': events[2]['elapsedMs']=6
    if mode=='seq': events[1]['seq']=3
    if mode=='negative': r['usage']['output_tokens']=-10
    if mode=='bool': r['usage']['output_tokens']=True
    if mode=='oracle': events[1]['testsSHA256']='4'*64
    if mode=='total': r['usage']['total_tokens']=150
    if mode=='repeat': trial['sessions'].append(session)
    if mode=='wrongarm': session['arm']='unknown'
    cli('compare',trial,1)
cli('compare',b'{"schema":1,"schema":1}',1)
cli('receipt',b'{"PRIVATE":false}',1)
cli('record',lines(log('gy')[:-1]),1)
cli('record',lines(log('gy')+[dict(kind='seal')]),1)
print(json.dumps(dict(passed=count)))
