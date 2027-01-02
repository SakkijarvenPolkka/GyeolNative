"""Exercise actual slices, direct consumers and cache replacement with a Python oracle."""
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import run
import sys,json,random
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke,dev_success
n=0

def make(s,timed=False,err=None):
    global n
    src=tmp/'main.gy'; src.write_bytes(s.encode())
    out=tmp/(str(n)+suffix)
    info=json.loads(invoke([cc,'dev','build',src,'-o',out,*(['--timed'] if timed else [])],tmp,int(bool(err))).stdout)
    if err: assert info.get('code')==err and not out.exists(),(s,info)
    else: assert info==dev_success()
    n+=1
    return out

def test(exe,*args,want=b'',raw=b'',err=None,timed=False):
    global n
    p=run([exe,*args],input=raw,cwd=tmp,capture_output=True,timeout=20)
    assert p.returncode==(2 if err else 0),(exe.name,p.returncode,p.stdout[:120],p.stderr[:120])
    assert p.stderr.startswith(err.encode()+b' ') if err else not p.stderr,p.stderr
    out=p.stdout.replace(b'\r\n',b'\n')
    if timed:
        value,ticks,_=out.rsplit(b'\n',2)
        dt,freq=map(int,ticks.split()); assert dt>=0 and freq>0
        out=value+b'\n'
    assert out==want,(exe.name,len(out),len(want),out[:120],want[:120],p.stderr)
    n+=1

with TemporaryDirectory(prefix='text-index-',dir=root/'build') as d:
    tmp=Path(d)
    sample='a결ß𝄞결😁\u007f\u0080\u07ff\u0800\uFFFF\U00010000\U0010FFFF'
    # All scalar widths, composition, backwards jumps, and nested/materialized slices.
    probe='''fn main(s:str)->i64{
        let n=codepoint_count(s); var sum=0;
        for i in 0..n {
            let a=str_slice(s,i,i+1);
            assert(codepoint_at(a,0)==codepoint_at(s,i));
            assert(codepoint_count(str_slice(s,i,i+1))==1);
            assert(byte_len(str_slice(s,i,i+1))==byte_len(a));
            sum=sum+byte_len(a);
        }
        for j in 0..n {
            let k=n-j-1;
            assert(codepoint_at(str_slice(s,k,k+1),0)==codepoint_at(s,k));
        }
        assert(str_slice(s,0,n)==s);
        assert(str_slice(s,n,n)=="");
        assert(str_slice(s,0,0)=="");
        assert(byte_len(str_slice(s,n,n))==0);
        return sum;
    }'''
    for timed in [False,True]:
        exe=make(probe,timed)
        for s in ['', 'x', 'ASCII'*11, '결', '결', sample*18, '결'*8000]:
            test(exe,s,want=(str(len(s.encode()))+'\n').encode(),timed=timed)
    windows=make('''fn main(s:str)->i64{
        let n=codepoint_count(s);var total=0;
        for i in 0..n-1 {
            let pair=str_slice(s,i,i+2);
            assert(codepoint_at(pair,0)==codepoint_at(s,i));
            assert(codepoint_at(pair,1)==codepoint_at(s,i+1));
            total=total+byte_len(pair);
        }
        return total;
    }''')
    for txt in [sample*100, '결'*8000, 'a'*255, '', 'x']:
        test(windows,txt,want=(str(sum(len(txt[i:i+2].encode()) for i in range(len(txt)-1)))+'\n').encode())
    # Head/tail overlap, exact 2/4/8/16-byte cuts, unaligned scalar
    # lanes, NUL, empty endpoints, and the large-copy transition.
    boundary=make('''fn main()->unit{
        let s=stdin_text();let n=codepoint_count(s);
        for width in 0..20{
            for i in 0..n-width+1{
                let piece=str_slice(s,i,i+width);
                assert(codepoint_count(piece)==width);
                assert(byte_len(str_slice(s,i,i+width))==byte_len(piece));
                for j in 0..width{
                    assert(codepoint_at(piece,j)==codepoint_at(s,i+j));
                }
                write(piece);
            }
        }
    }''')
    for txt in ['a'*25,'é'*25,'결'*25,'🌱'*25,'a\0ß결🌱'*6,sample*3]:
        expected=''.join(txt[i:i+k] for k in range(20) for i in range(len(txt)-k+1))
        test(boundary,raw=txt.encode(),want=expected.encode())
    rng=random.Random(15)
    s=sample*77
    lines=[]; want=[]
    for k in range(70):
        i,j=sorted(rng.choices(range(len(s)+1),k=2))
        a=s[i:j]
        lines.append('print(byte_len(str_slice(s,%d,%d)));print(codepoint_count(str_slice(s,%d,%d)));'%(i,j,i,j))
        want.extend([str(len(a.encode())),str(len(a))])
    test(make('fn main(s:str)->unit{'+''.join(lines)+'}'),s,want=('\n'.join(want)+'\n').encode())
    # A materialized record can be allocated by a constructor, builder or read.
    body='''fn main(s:str)->unit{
        builder b; append(b,s); append(b,s);
        let t=finish(b); let w=str_concat(s,s);
        let u=read_file("line.txt");
        for i in 0..codepoint_count(t) {
            assert(str_slice(t,i,i+1)==str_slice(w,i,i+1));
            assert(str_slice(t,i,i+1)==str_slice(u,i,i+1));
        }
        print(byte_len(t));
    }'''
    (tmp/'line.txt').write_bytes((s+s).encode())
    test(make(body),s,want=(str(len((s+s).encode()))+'\n').encode())
    # More active records than cursor slots. Reused tables must lose high water.
    args=[(c+'a'*i+'🌱')*64 for i,c in enumerate('결😀ñβA漢ᄀ한글文ℤ∆')]
    exe=make('''fn main()->unit{
        for j in 0..3 {
            for i in 0..arg_count(){
                let s=arg_text(i);let n=codepoint_count(s);
                print(byte_len(str_slice(s,0,n-1)));
                print(str_slice(s,7,9));
            }
        }
    }''',True)
    vals=''.join(str(len(v[:-1].encode()))+'\n'+v[7:9]+'\n' for v in args)
    test(exe,*args,want=(vals*3).encode(),timed=True)
    # Keep 64 distinct streams resident. Exhaust the separate eight
    # checkpoint pages between short forward/backward movements. Every
    # prefix sum and printed substring has a Python UTF-8 oracle.
    alphabet='In결중ß🌱a\u007f\u0080\u07ff\u0800\U00010000\U0010ffff'
    deck=[(alphabet[i%len(alphabet):]+alphabet[:i%len(alphabet)])*4+chr(65+i%26) for i in range(64)]
    body='''fn main()->unit{
        for j in 0..6{
            for i in 0..arg_count(){
                let s=arg_text(i);
                print(byte_len(str_slice(s,0,j+1)));
                print(byte_len(str_slice(s,0,j+17)));
                print(byte_len(str_slice(s,0,j+1)));
                print(str_slice(s,j+1,j+3));
                print(str_slice(s,2,j+30));
                print(byte_len(str_slice(s,0,3)));
                print(str_slice(s,4,5));
            }
        }
    }'''
    exe=make(body,True)
    for width in (8,9,17,64):
        expected=[]
        for j in range(6):
            for s in deck[:width]:
                expected.extend([str(len(s[:i].encode())) for i in (j+1,j+17,j+1)])
                expected.extend([s[j+1:j+3],s[2:j+30],str(len(s[:3].encode())),s[4:5]])
        test(exe,*deck[:width],want=('\n'.join(expected)+'\n').encode(),timed=True)
    # A sequence longer than the cursor table must not use an evicted
    # pointer's byte offset. Timed entry reuses arena addresses.
    body='''fn main(s:str)->i64{
        var total=0;
        for i in 0..600 {
            let t=str_concat(int_text(i),s);
            total=total+byte_len(str_slice(t,0,23));
            total=total+byte_len(str_slice(t,0,17));
            print(str_slice(t,5,12));
        }
        return total;
    }'''
    sample=alphabet*4; records=[str(i)+sample for i in range(600)]
    total=sum(len(t[:k].encode()) for t in records for k in (23,17))
    want='\n'.join([t[5:12] for t in records]+[str(total)])+'\n'
    test(make(body,True),sample,want=want.encode(),timed=True)
    # Sparse non-ASCII beyond the old per-slot index, high and low checkpoints.
    exe=make('''fn main()->unit{
        let s=stdin_text();let n=codepoint_count(s);
        print(byte_len(str_slice(s,n-2,n)));
        print(byte_len(str_slice(s,1,n-1)));
        print(codepoint_count(str_slice(s,1,n-1)));
        print(str_slice(s,n-1,n));print(str_slice(s,1,2));
    }''')
    for s in ['a'*((2<<20)+3)+'🌱','a'*(1048576-2)+'ß','결'*349525+'a','🌱'*262144,'ß'*524288,'a\0b결a']:
        want='%d\n%d\n%d\n%s\n%s\n'%(len(s[-2:].encode()),len(s[1:-1].encode()),len(s)-2,s[-1],s[1])
        test(exe,want=want.encode(),raw=s.encode())
    for wrapper in ['byte_len({})','codepoint_count({})','byte_len(({}))']:
        expr=wrapper.format('str_slice("결🌱",i,j)')
        exe=make('fn main(i:i64,j:i64)->i64{return '+expr+';}')
        for i,j in [(-1,0),(0,-1),(2,1),(2,3),(-2**63,2),(0,2**63-1)]:
            test(exe,str(i),str(j),err='R015')
    for fn in ['byte_len','codepoint_count']:
        expr=fn+'(str_slice("결🌱",side(1),side(2)))'
        src='fn side(i:i64)->i64{print(i);return i;}fn main()->i64{return '+expr+';}'
        test(make(src),want=b'1\n2\n'+(b'4' if fn=='byte_len' else b'1')+b'\n')
        test(make('fn '+fn+'(s:str)->i64{return 77;}'+src),want=b'1\n2\n77\n')
        test(make('fn str_slice(s:str,i:i64,j:i64)->str{return "xyz";}'+src),want=b'1\n2\n3\n')
        make('fn main()->i64{return '+fn+'(str_slice("A",false,2));}',err='S305')
        make('fn main()->i64{return '+fn+'(str_slice("A",0));}',err='S307')
        make('fn main()->i64{return '+fn+'(str_slice("A",0,1),2);}',err='S307')
    # Repeatedly measuring a proper substring would otherwise exhaust 32 MiB.
    exe=make('fn main(s:str)->i64{var v=0;for i in 0..10000 {v=v+byte_len(str_slice(s,1,4001));}return v;}')
    test(exe,'결'*4002,want=b'120000000\n')
    print(json.dumps(dict(host=host,passed=n,maxInputBytes=(2<<20)+7,slotsExercised=len(args))))
