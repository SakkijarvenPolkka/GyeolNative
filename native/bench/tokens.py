"""Execute one canonical source per case. The optional tokenizer accepts ASCII source only."""
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import argparse,base64,json,re,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
from variants import root,cc,host,suffix,invoke,dev_success

# Exact ASCII restriction of the o200k_base split expression. These are
# ordinary code strings. Do not generalize these counts to a model session.
WORDS=re.compile(
    r"[^\r\nA-Za-z0-9]?[A-Z]*[a-z]+(?i:'s|'t|'re|'ve|'m|'ll|'d)?"
    r"|[^\r\nA-Za-z0-9]?[A-Z]+[a-z]*(?i:'s|'t|'re|'ve|'m|'ll|'d)?"
    r"|[0-9]{1,3}| ?[^\sA-Za-z0-9]+[\r\n/]*|\s*[\r\n]+|\s+(?!\S)|\s+",
    re.ASCII)
VOCAB_SHA256='446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d'

def vocabulary(path):
    data=path.read_bytes()
    if sha256(data).hexdigest()!=VOCAB_SHA256: raise ValueError('o200k_base vocabulary digest mismatch')
    return {base64.b64decode(k):int(v) for k,v in (row.split() for row in data.splitlines() if row)}

def encode(s,ranks):
    if not s.isascii(): raise ValueError('this benchmark tokenizer supports ASCII only')
    parts=WORDS.findall(s)
    assert ''.join(parts)==s
    result=[]
    for word in parts:
        bs=word.encode('ascii')
        if bs in ranks:
            result.append(ranks[bs])
            continue
        tokens=[bs[i:i+1] for i in range(len(bs))]
        while len(tokens)>1:
            options=[(ranks[left+right],i) for i,(left,right) in enumerate(zip(tokens,tokens[1:])) if left+right in ranks]
            if not options: break
            _,at=min(options)
            tokens[at:at+2]=[tokens[at]+tokens[at+1]]
        result.extend(ranks[t] for t in tokens)
    return result

def measure(cases,ranks,work,compiler,*,historical=False):
    command=[compiler] if historical else [compiler,'dev']
    expected={'ok':True} if historical else dev_success()
    rows=[]
    passed=0
    for index,case in enumerate(cases):
        source=case['source']
        src=work/'case.gy'
        src.write_bytes(source.encode('ascii'))
        exe=work/(str(index)+suffix)
        assert json.loads(invoke([*command,'build',src,'-o',exe],work).stdout)==expected
        passed+=1
        for args,want in case['tests']:
            run=invoke([exe,*map(str,args)],work)
            assert run.stdout.decode().replace('\r\n','\n')==want+'\n',(case['id'],args,run.stdout,want)
            passed+=1
        row=dict(id=case['id'],sourceBytes=src.stat().st_size,sourceSHA256=sha256(src.read_bytes()).hexdigest(),
                 checks=len(case['tests']),image=sha256(exe.read_bytes()).hexdigest())
        if ranks: row['tokens']=len(encode(source,ranks))
        rows.append(row)
    summary=dict(host=host,passed=passed,cases=len(rows),reasoningTokens=None)
    if ranks:
        summary.update(encoding='o200k_base',sourceTokens=sum(r['tokens'] for r in rows))
    return dict(summary=summary,rows=rows)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--vocab',type=Path,help='optional local o200k_base.tiktoken file')
    parser.add_argument('--peer',type=Path,help='also run these exact sources on the reference compiler')
    parser.add_argument('--peer-mode',choices=('legacy','dev'),help='legacy (default) or explicit dev for --peer')
    parser.add_argument('--save',type=Path)
    args=parser.parse_args()
    if args.peer_mode and not args.peer:
        parser.error('--peer-mode requires --peer')
    ranks=vocabulary(args.vocab) if args.vocab else None
    if ranks:
        assert len(ranks)==199998
        assert encode('hello world',ranks)==[24912,2375]
        assert encode('2 + 2 = 4',ranks)==[17,659,220,17,314,220,19]
    cases=json.loads((root/'bench/sources.json').read_bytes())
    assert cases and len(set(c['id'] for c in cases))==len(cases)
    with TemporaryDirectory(dir=root/'build',prefix='tokens-') as folder:
        result=measure(cases,ranks,Path(folder),cc)
    if args.peer:
        with TemporaryDirectory(dir=root/'build',prefix='control-') as folder:
            other=measure(cases,ranks,Path(folder),args.peer.resolve(),historical=args.peer_mode!='dev')
        assert other['summary']==result['summary']
        for a,b in zip(other['rows'],result['rows'],strict=True):
            assert a['sourceSHA256']==b['sourceSHA256']
        result['peer']=other
        result['summary']['peerChecks']=other['summary']['passed']
    if args.save:
        with args.save.open('x',encoding='utf8',newline='\n') as f: f.write(json.dumps(result,indent=2)+'\n')
    for row in result['rows']:
        print(row['id'],row.get('tokens','unmeasured'))
    print(json.dumps(result['summary']))

if __name__=='__main__': main()
