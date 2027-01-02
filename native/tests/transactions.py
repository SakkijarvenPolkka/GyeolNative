"""Exercise optional project tooling only in throwaway, locally generated workspaces."""
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import run
from shutil import copyfile
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json,sys
root=Path(__file__).resolve().parents[1]
script=root/'project.py'
n=0
def command(op,*args,body=None,code=0):
    global n
    p=run([sys.executable,'-I','-B','-S',script,'--dev',op,project,*args],
          cwd=work,capture_output=True,input=(body or '').encode(),timeout=45)
    info=json.loads(p.stdout)
    assert not p.stderr and p.returncode==int(not info['ok']),(p,info)
    if code is not None:
        assert p.returncode==code,(op,args,p.returncode,info)
    n+=1
    return info
def save(obj): project.write_bytes(json.dumps(obj).encode())
def replace(rev,body,*args,code=0):
    return command('replace','--function','@prices.net','--stdin','--expect',rev,*args,body=body,code=code)

with TemporaryDirectory(prefix='transactions-',dir=root/'build') as folder:
    work=Path(folder)
    for part in ['checkout.gy','prices.gy','checkout.json']:
        copyfile(root/'examples'/part,work/part)
    project=work/'checkout.json'
    target=work/'prices.gy'
    original=b'\xef\xbb\xbf// '+ '원본'.encode()+b'\r\n'+target.read_bytes().replace(b'\n',b'\r\n')
    target.write_bytes(original)
    state=work/'.gyeol-state'/sha256(project.name.encode()).hexdigest()
    a=command('resume')
    assert a['verified'] is None and a['testCount']==4 and a['pending']
    rev=a['revision']
    assert command('check','--json')['diagnostics']==[]
    q=command('query','--function','@prices.net')
    assert [v['name'] for v in q['callers']]==['main']
    assert len(command('test')['tests'])==4
    assert not state.exists()
    good='{return amount + -discount;}'
    invalid=replace(rev,'= amount - discount;','--dry-run',code=1)
    assert 'function block' in invalid['reason'] and target.read_bytes()==original and not state.exists()
    trial=replace(rev,good,'--dry-run')
    assert not trial['applied'] and trial['baseline']['verified'] and trial['candidate']['verified']
    assert target.read_bytes()==original and not state.exists()
    command('verify','--record')
    assert command('resume')['compilerMatches']
    d=replace(rev,'{return true;}','--apply',code=1)
    assert d['candidate']['compiler']['code']=='S305' and not d['applied']
    d=replace(rev,'{return amount+discount;}','--apply',code=1)
    assert d['candidate']['tests'][0]['actual']=='58\n' and d['baseline']['verified']
    assert d['comparison']['bothBuilt'] and d['comparison']['regressed']
    assert d['comparison']['changed'] and d['comparison']['imageChanged']
    assert command('resume')['failures'][0]['status']=='rejected'
    d=replace(rev,'{return amount-discount;}fn intruder()->i64 { return 42; }','--apply',code=1)
    assert not d['candidate']['tests'] and 'interface' in d['candidate']['reason']
    assert target.read_bytes()==original
    changed=replace(rev,good,'--apply')
    now=changed['candidateRevision']
    r=q['symbol']['body']
    assert target.read_bytes()==original[:r['start']]+good.encode()+original[r['end']:]
    assert changed['applied'] and command('resume')['verified']['after']==now
    assert 'stale' in replace(rev,'{return 0;}','--apply',code=1)['reason']
    h=command('history','--function','@prices.net')['events']
    assert len(h)==4 and h[0]['status']=='committed'
    assert command('rollback','--dry-run')['candidateRevision']==rev
    edited=target.read_bytes()
    target.write_bytes(edited+b'\n// later\n')
    assert not command('rollback','--apply',code=1)['ok'] and target.read_bytes().endswith(b'// later\n')
    target.write_bytes(edited)
    assert command('rollback','--apply')['applied'] and target.read_bytes()==original
    # Racing cooperating writers must never install both candidates.
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(replace,rev,body,'--apply',code=None)
                 for body in [good,'{return amount - discount;}']]
        results=[f.result() for f in futures]
    assert sum(int(v.get('applied',False)) for v in results)==1
    command('rollback','--apply')
    assert target.read_bytes()==original
    # Simulate process interruption on either side of the atomic source install.
    logs=sorted(state.glob('event-*.json'))
    last=json.loads(logs[-1].read_bytes()); last['status']='pending'
    logs[-1].write_bytes(json.dumps(last).encode())
    assert command('resume')['interruptions'][0]['status']=='installed-before-interruption'
    assert target.read_bytes()==original
    project=work/'repair.json'
    state=work/'.gyeol-state'/sha256(project.name.encode()).hexdigest()
    source=work/'fix.gy'
    broken=b'fn main()->i64{let red=42;let ref=7;return ree;}'
    source.write_bytes(broken)
    cfg=dict(schema=1,sources=['fix.gy'],tests=[dict(name='want',stdout='42\n')])
    save(cfg)
    assert command('history')['events']==[]
    d=command('fix','--dry-run')
    assert [p['replacement'] for p in d['patches']]==['red','ref'] and not d['applied']
    assert all(p['ambiguous'] and not p['auto_fix'] for p in d['patches'])
    command('fix','--apply',code=1)
    command('fix','--choose','1','--apply',code=1)
    wrong=command('fix','--choose','2','--expect',d['revision'],'--apply',code=1)
    assert wrong['candidate']['tests'][0]['actual']=='7\n' and source.read_bytes()==broken
    fixed=command('fix','--choose','1','--expect',d['revision'],'--apply')
    assert fixed['candidate']['verified'] and source.read_bytes()==broken.replace(b'ree',b'red')
    assert (state/('blob-'+sha256(broken).hexdigest())).read_bytes()==broken
    field=b'struct Row { red:i64, ref:i64 }fn main()->i64{let v=Row(42,7);return v.ree;}'
    source.write_bytes(field)
    d=command('fix','--dry-run')
    assert [p['replacement'] for p in d['patches']]==['red','ref']
    command('fix','--choose','2','--expect',d['revision'],'--apply',code=1)
    assert source.read_bytes()==field
    command('fix','--choose','1','--expect',d['revision'],'--apply')
    assert source.read_bytes()==field.replace(b'.ree',b'.red')
    # Both missing names must be corrected together. Replacing the first
    # with a longer token must not invalidate the second UTF-8 byte range.
    broken=('\ufeff// 작업 🌱\r\nfn main()->i64{let amount=40;let fee=2;var x=0;x=amont;x=x+feee;return x;}').encode()
    source.write_bytes(broken)
    d=command('fix','--dry-run')
    assert [p['replacement'] for p in d['patches']]==['amount','fee'],d
    opts=['--expect',d['revision'],'--apply']
    command('fix','--choose','1',*opts,code=1)
    command('fix','--choose','1','--choose','1',*opts,code=1)
    command('fix','--choose','1','--choose','3',*opts,code=1)
    assert source.read_bytes()==broken
    d=command('fix','--choose','2','--choose','1',*opts)
    assert d['applied'] and d['candidate']['verified'] and len(d['selectedPatches'])==2,d
    assert d['comparison']==dict(bothBuilt=False)
    assert source.read_bytes()==broken.replace(b'amont',b'amount').replace(b'feee',b'fee')
    # No implicit multi-file transaction.
    extra=work/'other.gy'
    extra.write_bytes(b'fn side()->i64{let fee=2;return feee;}')
    source.write_bytes(b'fn main()->i64{let amount=40;return amont;}')
    cfg['sources'].append(extra.name); save(cfg)
    d=command('fix','--dry-run')
    assert len(d['patches'])==2,d
    d=command('fix','--choose','1','--choose','2','--expect',d['revision'],'--apply',code=1)
    assert 'one file' in d['reason'] and b'amont' in source.read_bytes() and b'feee' in extra.read_bytes()
    cfg['sources'].pop()
    source.write_bytes(field.replace(b'.ree',b'.red'))
    cfg['tests']=[]; save(cfg)
    for op in ('verify','test'):
        empty=command(op,code=1)
        assert empty['reason']=='noTests' and not empty['verified'] and empty['tests']==[]
    for op,bad in [('resume',['--apply']),('history',['--record']),('check',['--choose','1']),('test',['--stdin'])]:
        command(op,*bad,code=1)
    no_tests=command('replace','--function','main','--stdin','--apply',body='{42}',code=1)
    assert not no_tests['applied'] and not no_tests['candidate']['verified']
    cfg['tests']=[dict(name='loop',stdout='',timeoutMs=200)];save(cfg)
    source.write_bytes(b'fn main()->unit{while true {}}')
    d=command('test',code=1)
    assert d['tests'][0]['reason']==['timeout'],d
    source.write_bytes(b'fn main()->unit{print("ok");}')
    cfg['tests']=[dict(name='ok',stdout='ok\n')];save(cfg)
    assert command('verify')['verified']
    cfg['sources']=['../fix.gy'];save(cfg)
    assert command('check',code=1)['code']=='PROJECT'
    cfg['sources']=['fix.gy','fix.gy'];save(cfg)
    assert command('check',code=1)['code']=='PROJECT'
    assert not list(work.glob('.gy-check-*'))
    print(json.dumps(dict(passed=n,restoredBytes=len(original),successfulWriters=1,ambiguityRejected=True)))
