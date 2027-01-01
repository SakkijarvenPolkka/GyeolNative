"""Linux x64: python3 -IBS tests/scalar_nested_loops.py /path/to/native"""
from pathlib import Path
from tempfile import TemporaryDirectory
import json, sys
root=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else Path.cwd()
sys.path.insert(0,str(root/'tests'))
from scalar_flow import Flow, unit, TARGETS, host, invoke

def nested_cases():
    # The same induction variable is exhausted by the deepest loop.
    for depth in (48, 97, 1025):
        body = 'var n=x;var z=0;'+'while n>0 {'*depth+'z=z+1;n=n-1;'+'}'*depth+'return z;'
        yield f'while{depth}', unit(body,hi=4), 'z=z+1;', 'z=z+2;', 4, 1
    # Every index occupies a different lexical slot. The outermost two
    # loops combine dynamic and fixed bounds and exercise repeated entry.
    for depth in (49, 130):
        start='var z=0;for a in 0..x {for b in 0..2 {'
        middle=''.join(f'for idx{i} in 0..1 {{' for i in range(depth))
        body=start+middle+'z=z+1;'+'}'*(depth+2)+'return z;'
        yield f'for{depth}', unit(body,'mul(x0,2)',hi=4), 'z=z+1;', 'z=z+2;', 4, 2
    # A nested helper must not consume the caller's loop cursor.
    helper='fn inner(x:i64)->i64 {var z=x;for i in 0..2 {z=z+1;}return z;}\n'
    body='var z=0;var n=x;while n>0 {z=inner(z);n=n-1;}return z;'
    yield 'helper', helper+unit(body,'mul(x0,2)',hi=4),'z=z+1;', 'z=z+2;', 4, 2
    # Guard evaluation can re-enter the loop driver before the first body.
    ident='fn identity(x:i64)->i64 {var y=x;for i in 0..2 {y=y+1;}return y-2;}\n'
    body='var z=0;var n=x;while identity(n)>0 {z=z+1;n=n-1;}return z;'
    yield 'condition', ident+unit(body,hi=4),'z=z+1;', 'z=z+2;', 4, 1
    body='var z=0;for n in identity(0)..identity(x) {z=z+1;}return z;'
    yield 'range', ident+unit(body,hi=4),'z=z+1;', 'z=z+2;', 4, 1

def check(s):
    for label,src,before,after,stop,scale in nested_cases():
        for target in TARGETS:
            files=s.compile(src,target,('proof','object','build'))
            s.replay(files)
            if target==host:
                for x in range(stop+1):
                    actual=int(invoke([files['build'],str(x)],s.work).stdout)
                    assert actual==scale*x,(label,x,actual)
                    s.counts['executed']+=1
            bad=s.compile(src.replace(before,after),target,('proof',),reason='spec_mismatch')['failure']
            assert bad['actual']!=bad['expected'], (label,bad)
    # A changing exit value must keep every exit interval. The two
    # remainders differ by one, including the zero-trip case.
    for first,second in [
        ('var n=x;while n>0 {n=n-2;}', 'while n<0 {z=z+1;n=n+1;}'),
        ('var n=0-x;while n<0 {n=n+2;}', 'while n>0 {z=z+1;n=n-1;}')]:
        body = 'var z=0;'+first+second+'return z;'
        src = unit(body,'band(x0,1)',hi=7)
        for target in TARGETS:
            files = s.compile(src,target,('proof','object','build'))
            s.replay(files)
            if target==host:
                for x in range(8):
                    actual = int(invoke([files['build'],str(x)],s.work).stdout)
                    assert actual==x%2,(body,x,actual)
                    s.counts['executed']+=1
            bad=s.compile(src.replace('z=z+1;', 'z=z+2;'),target,('proof',),reason='spec_mismatch')['failure']
            assert bad['inputs']==[1] and bad['expected']==1 and bad['actual']==2,bad
        # For the second loop, either remainder can diverge. No accepted
        # result may depend on discarding an earlier feasible exit.
        for guard in ['n==0','n!=0']:
            src = unit(first+'while '+guard+' {}return x;',hi=7)
            s.refused(src,'S359')
    # A nonempty body can assign constants outside the zero-trip range.
    src = unit('var n=x;var r=7;while n>0 {n=n-1;r=1;}while r==7 {}return x;', hi=4)
    s.refused(src,'S359')
    # Unreachable bodies retain syntax and type requirements at depth.
    deep='while x<0 {'*151
    for code,bad in [('S303','let tmp=missing;'), ('S350','return x;')]:
        s.refused(unit(deep+bad+'}'*151+'return x;'),code)
    return dict(ok=True,passed=sum(s.counts.values()),**s.counts)

if __name__=='__main__':
    with TemporaryDirectory(dir=root/'build') as tmp:
        print(json.dumps(check(Flow(Path(tmp)))))
