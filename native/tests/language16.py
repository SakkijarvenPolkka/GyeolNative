"""Regressions from independent reviews. Exercise the actual host CLI."""
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import run
import sys,json,os,random
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,win,host,suffix,invoke
count=0
def check(ok,why):
    global count
    assert ok,why
    count+=1
env={'PATH':''}
if win: env.update({k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ})
with TemporaryDirectory(dir=root/'build',prefix='language16-') as folder:
    w=Path(folder); src=w/'case.gy'
    def build(s,more=()):
        src.write_bytes(s.encode())
        out=w/(str(count)+suffix)
        args=[cc,'build',src,'-o',out] if not more else [cc,'build-many','-o',out,src,*more]
        invoke(args,w)
        index=json.loads(invoke([cc,'inspect',src,*more,'--symbols'],w).stdout)
        check(index['ok'],s)
        return out,index
    def case(s,want,args=(),raw=b'',err=None,more=()):
        out,index=build(s,more)
        r=run([out,*map(str,args)],cwd=w,input=raw,env=env,capture_output=True,timeout=40)
        check(r.returncode==(2 if err else 0),(s,r.stderr,r.returncode))
        check(r.stderr.startswith(err.encode()+b' ') if err else not r.stderr,(s,r.stderr))
        check(r.stdout.replace(b'\r\n',b'\n')==want.encode(),(s,want,r.stdout[:200]))
        return index
    def reject(s,code,span=None,hint='',one=False):
        src.write_bytes(s.encode())
        out=w/(str(count)+suffix)
        data=json.loads(invoke([cc,'check',src,'--json','--fix-suggestions'],w,1).stdout)
        if one: check(len(data['diagnostics'])==1,data)
        first=data['diagnostics'][0]
        check(first['code']==code,(s,first))
        if span is not None:
            sl=first['span']
            check(s.encode()[sl['start']:sl['end']]==span.encode(),(s,first))
        if hint: check(hint in first.get('hint',''),first)
        check(json.loads(invoke([cc,'build',src,'-o',out],w,1).stdout)['code']==code and not out.exists(),s)
    # Exercise both an allocation at the current scope and one hidden
    # behind an allocating call. The arithmetic counts decimal digits.
    total=sum(9*10**(i-1)*i for i in range(1,7))+1+2000000*7
    for call,helper in [('byte_len(int_text(i))',''),('digits(i)','fn digits(i:i64)=byte_len(int_text(i))')]:
        g=case(helper+'\nfn main(){var n=0;for i in 0..3000000{n+='+call+'}n}',str(total)+'\n')
        check(g['functions'][0]['machine']['lifetimes']['textLoops']==1,g)
    case('fn main(){var n=0;while byte_len(read_line())>0{n+=1}n}',
         '400000\n',raw=b'01234567890123456789012345678\n'*400000)
    case('fn size()->i64{let a=read_line();byte_len(a)} fn main(){var n=0;while size()>0{n+=1;continue}n}',
         '400000\n',raw=b'01234567890123456789012345678\n'*400000)
    case('fn main(){var n=0;while byte_len(int_text(n))<7{n+=1}n}','1000000\n')
    case('fn main(){var n=0;for i in 0..1000000{n+=byte_len(stdin_text());n+=byte_len(int_text(i))}n}',
         '8888890\n',raw='결'.encode())
    # Neither a returned record nor a first read of cached stdin may be
    # reclaimed at a function boundary or by a subsequent stream read.
    case('struct Row{t:str} fn keep(n:i64)->Row{Row(int_text(n))} fn main(){let old=keep(42);'
         'for i in 0..1000000{let fresh=keep(i);assert(byte_len(fresh.t)>0)}print(old.t)}','42\n')
    case('fn main(){var x=0;for i in 0..1000000{let t=int_text(i);if i%2==0{continue} x+=1} x}','500000\n')
    case('fn main(){let t=stdin_text();byte_len(t)}','',raw=b'x'*1048577,err='R012')
    for nl in ('\n','\r\n'):
        case(('fn f()->[i64;2]{\nlet b=5\n[b,2]\n}\nfn main()=array_sum(f())').replace('\n',nl),'7\n')
        case(('fn f(x:i64){let y=x\n(x+2)*3}\nfn main()=f(5)').replace('\n',nl),'21\n')
        case(('fn main(){let a=[5]\na\n[0]}').replace('\n',nl),'5\n')
        case(('fn main(){let a=1;\n-2}').replace('\n',nl),'-2\n')
        case(('fn main(){let a=1 -\n2\na}').replace('\n',nl),'-1\n')
        reject(('fn main(){let a=1\n-2}').replace('\n',nl),'S338','-','semicolon')
    reject('fn main()=true','S308','main','Return i64')
    reject('fn main(){let mut x=0; x=1; x}','S339','mut','var',True)
    case('fn main(){let mut=7;mut}','7\n')
    for x in range(1,5):
        case('fn main(x:i64){if x==1{return 10}else if x==2{return 20}else if x==3{return 30}else{return 40}}',
             str(x*10)+'\n',[x])
    reject('fn main(){'+('if true{return 0}else '*55)+'{return 5}}','S402')
    for c in ('A','결','🌱','ᄀ','\u10ff','\U0010ffff'):
        case("const C='"+c+"';fn main(){let a=['"+c+"',C];a[1]}",str(ord(c))+'\n')
    for c,v in [(r'\n',10),(r'\t',9),(r'\r',13),(r'\0',0),(r'\\',92),(r"\'",39),(r'\"',34)]:
        case("fn main()='"+c+"'",str(v)+'\n')
    for bad in ["''","'ab'","'결'","'결"]:
        reject('fn main()='+bad,'S109',bad,'scalar')
    reject(r"fn main()='\q'",'S107',r'\q')
    values=['','\0','a','a\0','a\0b','결','결','힣','🙂','a'*64,'a'*63+'b']
    rng=random.Random(16395)
    values+=[''.join(rng.choice(['a','b','Z','🍀','ᄀ','ᅧ','가','!']) for _ in range(1+rng.randrange(12)))
             for _ in range(6)]
    def gy(s): return '"'+s.replace('\0',r'\0')+'"'
    # Compare dynamic records. Values with common prefixes and embedded
    # zeroes use counted bytes rather than nul-terminated string functions.
    for i in range(0,len(values),4):
        left=values[i:i+4]
        inputs=[(s,t) for s in left for t in values]
        source='fn cmp(s,t:str){let a=str_concat("",s);let b=str_concat(t,"");print(a<b);print(a<=b);print(a>b);print(a>=b)}\nfn main(){'
        source+=''.join('cmp('+gy(s)+','+gy(t)+');' for s,t in inputs)+'}'
        expected=''.join(str(v).lower()+'\n' for s,t in inputs for v in (s<t,s<=t,s>t,s>=t))
        case(source,expected)
    reject('fn main(){if "x"<42{return 1} 0}','S305','42')
    # Direct, simultaneous, multi-argument, and guarded recursion.
    simple='fn f(n,x:i64)->i64{if n<=0{return x}return f(n-1,x+1)} fn main()=f(1000000,0)'
    g=case('@tailrec '+simple,'1000000\n')
    callee=next(f for f in g['functions'] if f['name']=='f')
    check(callee['machine']['tailTransfers']==1 and callee['calls'][0]['target']==callee['index'],g)
    case(simple,'',err='R004')
    case('@tailrec fn f(x,y,n:i64)->i64{if n==0{return x-y}return (f(y,x,n-1))} fn main()=f(1,3,999999)','2\n')
    case('@tailrec fn rotate(n,a,b,c,d,e,f,g:i64)->i64{if n==0{return a*100+f*10+g}'
         'return rotate(n-1,g,a,b,c,d,e,f)} fn main()=rotate(700001,1,2,3,4,5,6,7)','756\n')
    case('@tailrec fn odd(n:i64,yes:bool)->bool{if n<=0{return yes}return odd(n-1,!yes)} '
         'fn main(){if odd(1000001,false){return 42}0}','42\n')
    case('fn mark(n:i64){print(n);n} @tailrec fn f(n,x:i64)->i64{if n==0{return x}return f(mark(n-1),mark(x+10))}'
         'fn main()=f(2,0)','1\n10\n0\n20\n20\n')
    case('@tailrec fn count(n,i:i64)->i64{if n<=0{return i}return count(n-1,i+byte_len(int_text(n)))} '
         'fn main()=count(3000000,0)',str(total+6)+'\n')
    case('@tailrec fn count(n,i:i64)->i64{if n==0{return i}vec a;a+=n;return count(n-1,i+a[0])} '
         'fn main()=count(1000000,0)','500000500000\n')
    for expr in ('f(n-1)+1','1+f(n-1)','-f(n-1)','f(f(n-1))','(f(n-1))*2'):
        reject('@tailrec fn f(n:i64)->i64{if n==0{return 0}return '+expr+'}fn main()=f(10)','S340')
    for bad in ('@tailrec fn main()->i64{42}',
                '@tailrec fn f(n:i64)->i64{return f(n)}fn main()=0',
                '@tailrec fn f(n:i64)->i64{return 1}fn main()=0',
                '@tailrec fn f(n:str)->i64{return 1}fn main()=0',
                '@tailrec fn f(n:i64)->i64{let x=f(n);return x}fn main()=0'):
        reject(bad,'S340')
print(json.dumps(dict(passed=count,target=host,orderedPairs=len(values)**2)))
