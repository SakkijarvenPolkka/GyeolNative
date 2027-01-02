"""Run fixed, matched programs through both public compilers.

The units are bytes and optional o200k_base tokens of *finished source*.
No generation trace is available. These counts cannot measure reasoning.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import argparse, json, sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from tokens import cc, root, host, suffix, invoke, vocabulary, encode

# Use the same names, algorithm, line breaks and statement delimiters.
# Gyeol uses counted loops when both bounds are evaluated once. Each input
# has an expected integer that is independent of either executable.
def examples():
    yield 'gcd', """fn main(a:i64,b:i64)->i64 {
    var x=a; var y=b;
    while y!=0 {
        let r=x%y;
        x=y; y=r;
    }
    return x;
}
""", """fn main(a,b) {
    var x=a; var y=b;
    while y!=0 {
        let r=x%y;
        x=y; y=r;
    }
    return x;
}
""", [((0,0),0),((60,0),60),((0,49),49),((99,78),3),((414,662),2),((48,18),6)]
    yield 'sieve', """fn main(n:i64)->i64 {
    let crossed=bytes(n+1);
    var count=0;
    for p in 2..n+1 {
        if crossed[p]==0 {
            count=count+1;
            var j=p*p;
            while j<=n { crossed[j]=1; j=j+p; }
        }
    }
    return count;
}
""", """fn main(n) {
    let crossed=bytes(n+1);
    var count=0;
    var p=2;
    while p<=n {
        if crossed[p]==0 {
            count=count+1;
            var j=p*p;
            while j<=n { crossed[j]=1; j=j+p; }
        }
        p=p+1;
    }
    return count;
}
""", [((n,),k) for n,k in [(0,0),(1,0),(2,1),(10,4),(97,25),(1000,168),(10000,1229)]]
    yield 'collatz', """fn main(n:i64)->i64 {
    var x=n; var steps=0;
    while x>1 {
        if x%2==0 { x=x/2; }
        else { x=3*x+1; }
        steps=steps+1;
    }
    return steps;
}
""", """fn main(n) {
    var x=n; var steps=0;
    while x>1 {
        if x%2==0 { x=x/2; }
        else { x=3*x+1; }
        steps=steps+1;
    }
    return steps;
}
""", [((n,),k) for n,k in [(1,0),(2,1),(3,7),(6,8),(27,111),(97,118)]]
    yield 'longest-run', """fn main(n:i64)->i64 {
    var x=n; var run=0; var best=0;
    while x>0 {
        if x%2==1 { run=run+1; }
        else { run=0; }
        if run>best { best=run; }
        x=x/2;
    }
    return best;
}
""", """fn main(n) {
    var x=n; var run=0; var best=0;
    while x>0 {
        if x%2==1 { run=run+1; }
        else { run=0; }
        if run>best { best=run; }
        x=x/2;
    }
    return best;
}
""", [((n,),k) for n,k in [(0,0),(1,1),(5,1),(15,4),(29,3),(127,7),(2**63-1,63)]]
    yield 'leap-year', """fn main(y:i64)->i64 {
    if y%400==0 || y%4==0 && y%100!=0 { return 1; }
    return 0;
}
""", """fn main(y) {
    if y%400==0 || y%4==0 && y%100!=0 { return 1; }
    return 0;
}
""", [((n,),k) for n,k in [(1600,1),(1900,0),(1999,0),(2000,1),(2024,1),(2100,0)]]
    # Omit only the explanatory comment block from the example. Include
    # all annotations and both implementations of the checked operation.
    upper=(root/'examples/contrast.txt').read_text('ascii')
    upper=upper[upper.index('fn distance'):]
    yield 'checked-distance', """@spec { range0: 0 255 range1: 0 255 result: sub(max(x0,x1),min(x0,x1)) }
fn distance(a:i64,b:i64)->i64 {
    let d = a - b;
    return max(d,-d);
}

fn main(word:i64)->i64 {
    if word < 0 { return -1; }
    var rest = word;
    var best = 0;
    while rest >= 256 && best < 255 {
        let next = rest / 256;
        let gap = distance(rest % 256, next % 256);
        if gap > best { best = gap; }
        rest = next;
    }
    return best;
}
""", upper, [((n,),k) for n,k in [(-1,-1),(0,0),(255,0),(256,1),(10752,42),(65280,255),(65535,0)]]

def main():
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--vocab',type=Path,help='local o200k_base.tiktoken, validated before use')
    cli.add_argument('--save',type=Path)
    args=cli.parse_args()
    ranks=vocabulary(args.vocab) if args.vocab else None
    checks=0
    rows=[]
    with TemporaryDirectory(prefix='pair-',dir=root/'build') as folder:
        work=Path(folder)
        translator=work/('translate'+suffix)
        invoke([cc,'dev','build',root/'examples/frontend.gy','-o',translator],work)
        for index,(name,direct,upper,tests) in enumerate(examples()):
            row={'id':name,'inputs':len(tests)}
            proof=None
            for mode,code in [('direct',direct),('translated',upper)]:
                prefix=f'p{index}-{mode}'
                src=work/(prefix+('.gy' if mode=='direct' else '.txt'))
                src.write_bytes(code.encode('ascii'))
                entry=src
                if mode=='translated':
                    entry=src.with_suffix('.gir')
                    invoke([translator,src.name,entry.name],work)
                exe=work/(prefix+suffix)
                invoke([cc,'dev','build',entry,'-o',exe],work)
                checks+=1
                for values,want in tests:
                    run=invoke([exe,*map(str,values)],work)
                    assert int(run.stdout)==want,(name,mode,values,run.stdout,want)
                    checks+=1
                stats={'sourceBytes':len(src.read_bytes()),'sourceSHA256':sha256(src.read_bytes()).hexdigest()}
                if ranks: stats['sourceTokens']=len(encode(code,ranks))
                row[mode]=stats
                if '@spec' in code:
                    path=work/(prefix+'.json')
                    invoke([cc,'dev','proof',entry,'-o',path],work)
                    symbol,=json.loads(path.read_bytes())['exports']
                    facts=(symbol['spec'],symbol['inputRanges'],symbol['hex'])
                    assert exe.read_bytes().count(bytes.fromhex(symbol['hex']))==1
                    if proof is not None: assert proof==facts,(proof,facts)
                    proof=facts
                    row['checkedCases']=symbol['spec']['cases']
                    checks+=1
            rows.append(row)
    summary=dict(passed=checks,host=host,pairs=len(rows),executions=2*sum(r['inputs'] for r in rows),
                 measurement='fixed sources',model=None,reasoningTokens=None,modelSuccessRate=None)
    if ranks:
        summary['encoding']='o200k_base'
        summary['sourceTokens']={k:sum(r[k]['sourceTokens'] for r in rows) for k in ('direct','translated')}
    if args.save:
        with args.save.open('x',encoding='utf8',newline='\n') as f:
            json.dump(dict(summary=summary,rows=rows),f,indent=2)
            f.write('\n')
    for row in rows:
        print(row['id'],*[row[k].get('sourceTokens','unmeasured') for k in ('direct','translated')])
    print(json.dumps(summary))

if __name__=='__main__': main()
