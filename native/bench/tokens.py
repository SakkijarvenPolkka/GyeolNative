"""Fixed source-pair comparison. The optional tokenizer accepts ASCII source only."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from hashlib import sha256
import argparse,base64,json,re,sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'tests'))
from variants import root,cc,host,suffix,invoke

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

def measure(cases,ranks,work):
    rows=[]; count=0
    for i,item in enumerate(cases):
        row={'id':item['id']}
        for variant in ('explicit','compact','short'):
            s=item[variant]
            src=work/'case.gy'; src.write_bytes(s.encode())
            exe=work/(str(i)+variant+suffix)
            start=perf_counter_ns()
            result=invoke([cc,'build',src,'-o',exe],work)
            built=perf_counter_ns()
            assert json.loads(result.stdout)=={'ok':True}
            count+=1
            for args,want in item['tests']:
                output=invoke([exe,*map(str,args)],work)
                actual=output.stdout.decode().replace('\r\n','\n')
                assert actual==want+'\n',(item['id'],variant,args,actual,want)
                count+=1
            finish=perf_counter_ns()
            row[variant]={'sourceBytes':len(src.read_bytes()),'checks':len(item['tests']),
                          'buildNs':built-start,'allRunsNs':finish-built,
                          'image':sha256(exe.read_bytes()).hexdigest()}
            if ranks: row[variant]['tokens']=len(encode(s,ranks))
        rows.append(row)
    summary={'host':host,'passed':count,'pairs':len(rows),'firstBuildOfFixedSources':len(rows)*3,
             'sameImages':sum(r['explicit']['image']==r['compact']['image'] for r in rows)}
    if ranks:
        x,y,z=[sum(r[k]['tokens'] for r in rows) for k in ('explicit','compact','short')]
        summary.update(encoding='o200k_base',explicit=x,compact=y,short=z,compactSavedPercent=round(100*(1-y/x),3),savedPercent=round(100*(1-z/x),3))
    return dict(summary=summary,rows=rows)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--vocab',type=Path,help='optional local o200k_base.tiktoken file')
    parser.add_argument('--save',type=Path)
    args=parser.parse_args()
    ranks=vocabulary(args.vocab) if args.vocab else None
    if ranks:
        assert len(ranks)==199998
        assert encode('hello world',ranks)==[24912,2375]
        assert encode('2 + 2 = 4',ranks)==[17,659,220,17,314,220,19]
    cases=json.loads((root/'bench/compact.json').read_bytes())
    with TemporaryDirectory(dir=root/'build',prefix='tokens-') as folder:
        result=measure(cases,ranks,Path(folder))
    if args.save:
        with args.save.open('x',encoding='utf8',newline='\n') as f: f.write(json.dumps(result,indent=2)+'\n')
    for r in result['rows']:
        print(r['id'],*[r[k].get('tokens','unmeasured') for k in ('explicit','compact','short')])
    print(json.dumps(result['summary']))

if __name__=='__main__': main()
