"""Native owners, aggregate snapshots and deterministic failures on both hosts."""
from tempfile import TemporaryDirectory
from pathlib import Path
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,win,suffix,invoke,host
passed=0
def check(ok,why):
    global passed
    assert ok,why
    passed+=1
with TemporaryDirectory(dir=root/'build') as folder:
    work=Path(folder)
    path=work/'owners.gy'
    def build(src,*extra,err=None):
        path.write_bytes(src.encode())
        out=work/(str(passed)+suffix)
        p=invoke([cc,'build',path,'-o',out,*extra],work,1 if err else 0)
        d=json.loads(p.stdout)
        if err:
            check(d.get('code')==err and not out.exists(),(d,src))
            return d
        check(d=={'ok':True} and out.is_file(),(d,src))
        return out
    def run(src,out,*args,err=None):
        exe=build(src) if type(src)==str else src
        p=invoke([exe,*map(str,args)],work,2 if err else 0)
        check(p.stdout.decode().splitlines()==[str(v) for v in out],(src,p.stdout[:240],p.stderr))
        if err: check(p.stderr.startswith(err.encode()+b' '),(src,err,p.stderr))
    # The descriptor belongs to the caller. Reads can alias. A reborrow
    # has the same type and cannot add write permission or escape.
    run("""fn sum(a,b:vec[i64])=a[0]+b[0];
    fn put(v:mut vec[i64],x:i64){v+=x;}
    fn main(){vec v;put(v,21);sum(v,v)}""",[42])
    run("""fn put(a:i64,b:bool,c:str,d:i64,e:mut vec[str],f:mut map[str,i64],
                           g:mut builder,h:vec[str],i:i64,j:bool){
        assert(b && j);e+=c;f[h[0]]=a+d+i;append(g,h[0]);
    }
    fn main(){vec v:str;vec h:str;h+="k";map m:str;builder b;
        put(10,true,"k",12,v,m,b,h,20,true);assert(finish(b)==v[0]);m[v[0]]}""",[42])
    run("""struct Row { id:i64, text:str }
    fn write(rows:mut vec[Row],byName:mut map[str,Row],out:mut builder,i:i64){
        let key=int_text(i);let row=Row(i,str_concat("r",key));
        rows+=row;byName[key]=row;append_join(out,",",key);
    }
    fn pass(rows:mut vec[Row],m:mut map[str,Row],out:mut builder,n:i64) {
        for i in 0..n {write(rows,m,out,i);}
    }
    fn read(rows:vec[Row],m:map[str,Row],out:builder,n:i64)->i64{
        assert(vec_len(rows)==n && map_len(m)==n);
        for i in 0..n {let expected=str_concat("r",int_text(i));
            assert(rows[i].text==expected && m[int_text(i)].text==expected);}
        return byte_len(finish(out));
    }
    fn main(){
        vec v:Row;map m:str,Row;builder b;
        pass(v,m,b,24000);
        vec other;builder noise;
        for i in 0..40000 {other+=i;append(noise,"garbage");}
        read(v,m,b,24000)
    }""",[len(','.join(map(str,range(24000))))])
    run("""fn step(b:mut builder,x:mut vec[str])->bool{
        let n=vec_len(x);append(b,int_text(n));x+=int_text(n);
        return n<2000;
    }
    fn main(){builder b;vec v:str;while step(b,v) {if vec_len(v)>20 {continue;}}
        builder temp;for j in 0..1000 {append(temp,"x");}
        assert(finish(temp)!="");
        print(v[2000]);byte_len(finish(b))}""",[2000,len(''.join(map(str,range(2001))))])
    run("""fn recurse(v:mut vec[i64],b:mut builder,n:i64)->i64 {
        if n==0 {return vec_len(v);}
        v+=n;append(b,int_text(n));
        let r=recurse(v,b,n-1);v+=n;return r;
    }
    fn main(){vec v;builder b;let n=recurse(v,b,90);assert(vec_len(v)==180);
        assert(v[0]==90 && v[179]==90);print(finish(b));n}""",[''.join(map(str,range(90,0,-1))),90])
    # Save descriptor and key once. The RHS can change the address,
    # replace the record or delete the slot before the final store.
    for table,owner in [(False,'vec[Row]'),(True,'map[i64,Row]')]:
        decl='map v:i64,Row;v[0]=Row(40);' if table else 'vec v:Row;v+=Row(40);'
        grow='v[i]=Row(i);' if table else 'v+=Row(i);'
        clear='map_clear(v);' if table else 'vec_clear(v);'
        code="""struct Row{x:i64}
        fn key()->i64{print(7);return 0;}
        fn change(v:mut OWNER)->i64{BODY return 2;}
        fn main(){DECL v[key()].x+=change(v);return v[0].x;}"""
        code=code.replace('OWNER',owner).replace('DECL',decl)
        run(code.replace('BODY','for i in 0..2000 {'+grow+'}'),[7,42])
        run(code.replace('BODY',clear),[7],err='R024' if table else 'R007')
    run("""fn put(v:mut vec[i64],n:i64)->i64{v+=n;return vec_len(v);}
    fn main(){vec v;let len=put(v,put(v,42));assert(len==2);return v[0];}""",[42])
    # A read alone cannot extend the lifetime of unrelated allocations.
    run("""fn get(v:vec[str])->str {return str_slice(v[0],0,1);}
    fn main(){vec v:str;v+="🌱!";let a=get(v);vec_clear(v);print(a);}""",['🌱'])
    for ty,statement in [('builder','append(t,"bad");'),('builder','append_join(t,"","bad");'),
            ('vec[i64]','t+=42;'),('vec[i64]','t[0]=42;'),('vec[i64]','_=vec_pop(t);'),
            ('vec[i64]','vec_clear(t);'),('vec[i64]','vec_push(t,0);'),('vec[i64]','vec_set(t,0,0);'),
            ('map[str,i64]','t["x"]+=1;'),('map[str,i64]','map_put(t,"x",0);'),('map[str,i64]','map_clear(t);')]:
        build(f'fn bad(t:{ty}){{{statement}}} fn main(){{}}',err='S304')
    for src,err in [
        ('fn use(t:mut builder){append(t,"x");}fn bad(t:builder){use(t);}fn main(){}','S304'),
        ('fn use(t:mut vec[i64]){t+=1;}fn bad(t:vec[i64]){use(t);}fn main(){}','S304'),
        ('fn f(t:map[str,i64])=t;fn main(){}','S334'),
        ('fn f(t:builder)=t;fn main(){}','S327'),
        ('fn f(t:vec[str]){let x=t;}fn main(){}','S334'),
        ('fn main(x:builder){}','S308'),
        ('fn f(t:vec[[]u8]){}fn main(){}','S334'),
        ('fn f(t:map[bool,str]){}fn main(){}','S336'),
        ('fn f(t:vec[bool]){}fn main(){vec x;f(x);}','S334'),
        ('fn f(t:vec[i64]){}fn main(){vec x;f((x));}','S334'),
        ('fn f(t:vec[i64]){}fn main(){map x;f(x);}','S334'),
        ('fn f(t:map[str,str]){}fn main(){map x:str;f(x);}','S334'),
        ('fn f(t:map[i64,i64]){}fn main(){map x:str;f(x);}','S334'),
        ('fn f(t:builder){}fn main(){f("text");}','S334'),
        ('fn f(t,u:mut builder){}fn main(){builder b;f(b,b);}','S334'),
        ('fn f(t:mut vec[i64],u:vec[i64]){}fn main(){vec v;f(v,v);}','S334'),
        ('fn f(t:vec[i64],u:mut vec[i64]){}fn main(){vec v;f(v,v);}','S334'),
        ('fn f(t:vec[i64],n:i64,u:mut vec[i64]){}fn main(){vec v;f(v,vec_len(v),v);}','S334')]:
        build(src,err=err)
    demo=(root/'examples/word_count.gy').read_text('utf8')
    run(demo,['결 2','a 1','🌱 2','결 1'],'결','a','결','🌱','결','🌱')
    run(demo,[])
    run("fn main(){vec v:str;v+=\"결\";map m:str;m[v[0]]+=42;m[\"결\"]}",[42])
    run("fn main(){vec flags:bool;flags+=true;flags+=false;flags[1]=flags[0];if vec_pop(flags) {return 42} 0}",[42])
    run("fn main(){map counts:str;counts[\"a\"]+=1;counts[str_concat(\"\",\"a\")]+=41;counts[\"a\"]}",[42])
    run("struct Row{n:i64,word:str}\nfn main(){map m:str,Row;m[\"a\"]=Row(42,\"life\");let x=m[\"a\"];m[\"a\"]=Row(0,\"death\");print(x.word);x.n}",["life",42])
    run("fn main(){vec arr:[i64;2];var a=[6,7];arr+=a;a[0]+=100;let old=arr[0];arr[0]=a;old[0]*old[1]}",[42])
    run("fn main(){vec v:Result;v+=Ok(42);v+=Err(\"bad\");print(error_or(vec_pop(v),\"err\"));value_or(v[0],0)}",["bad",42])
    run("fn main(){map m:i64,str;map_put(m,-1,\"yes\");print(map_get_or(m,-1,\"fail\"));print(m[-1])}",["yes","yes"])
    run("fn main(){map m:str,[i64;2];m[\"key\"]=[1,42];m[\"key\"][1]}",[42])
    run("fn main(){vec v;v+=2;v[0]*=21;v[0]}",[42])
    run("fn main(){map m:str;for i in 0..10000{m[int_text(i)]+=i} m[\"42\"]}",[42])
    run("fn main(){vec v;for i in 0..10000 { vec_push(v,i) } vec_get(v,42)}",[42])
    run("fn main(){map m:str; m[\"a\\0x\"]=42; m[\"a\\0y\"]=11; m[\"a\\0x\"]}",[42])
    run('fn main(){map t:str,bool;t[""]=true;t["a\\0"]=false;assert(t[""]&&!t["a\\0"]);map_len(t)}',[2])
    run('fn main(){vec v:[i64;0];v+=[];array_len(v[0])}',[0])
    run('fn main(){map m:str,Result;m["yes"]=Ok(42);m["no"]=Err("no");let y=m["yes"];map_clear(m);value_or(y,-1)}',[42])
    row='struct Row{x:i64 @offset(16),label:str @offset(0)}\n'
    run(row+'''fn make(n:i64)->Row {
        vec rows:Row
        rows+=Row(n,int_text(n))
        if n==0 {return rows[0]}
        let smaller=make(n-1)
        assert(smaller.x==n-1)
        rows[0]
    }
    fn main(){let a=make(42);let b=make(12);print(a.label);a.x+b.x}''',['42',54])
    run(row+'''fn main(){vec rows:Row; map by_id:str,Row
        for i in 0..4096 {rows+=Row(i,int_text(i));by_id[rows[i].label]=rows[i]}
        vec_clear(rows)
        var sum=0
        for j in 0..4096 {let r=by_id[int_text(j)];assert(r.label==int_text(j));sum+=r.x}
        sum}''',[4095*4096//2])
    run('fn mark(x:i64)->i64{print(x);x} fn main(){vec v;v+=1;v[mark(0)]+=mark(41);v[0]}',[0,41,42])
    run('fn mark(x:i64)->i64{print(x);x} fn main(){map m;m[mark(0)]+=mark(41);map_get_or(m,0,mark(5))}',[0,41,5,41])
    run('fn main(){vec v;v+=40;v+=2;v[0]+=vec_pop(v);v[0]}',[42])
    run('fn main(){vec v;v+=40;v[0]+=vec_pop(v);0}',[],err='R007')
    for access in ['v[-1]','v[1]','v[9223372036854775807]','vec_get(v,1)','vec_get(v,-9223372036854775808)']:
        run('fn main(){vec v;v+=0;'+access+'}',[],err='R007')
    run('fn main(){vec v;vec_pop(v)}',[],err='R007')
    run('fn main(){map m:str;m["x"]}',[],err='R024')
    run('fn main(){map m;m[7]=8;map_clear(m);map_get(m,7)}',[],err='R024')
    mark='fn mark()->i64{print(42);1} fn main(){vec v;v[0]'
    run(mark+'=mark();0}',[42],err='R007')
    run(mark+'+=mark();0}',[],err='R007')
    run('fn main(){map m;m[0]=1;m[-9223372036854775808]=10;m[9223372036854775807]=31;m[0]+m[-9223372036854775808]+m[9223372036854775807]}',[42])
    run('fn main(){var sum=0;for j in 0..5000{map m;vec v;for i in 0..128{m[i]=i;v+=i}sum+=m[0]+v[1]+map_len(m)} sum}',[5000*129])
    run('fn one()->i64{vec v;for i in 0..65536{v+=i}v[1]} fn main(){var t=0;for i in 0..125{t+=one()}t}',[125])
    cap=build('fn main(n:i64){vec v;for i in 0..n{v+=i}v[n-1]}')
    run(cap,[1048575],1048576)
    run(cap,[1048576],1048577)
    cap=build('fn main(n:i64){map m;for i in 0..n{m[i]=i}m[5]=42;m[5]+map_len(m)}')
    run(cap,[196608+42],196608)
    run(cap,[196609+42],196609)
    run('fn main(){vec a;vec b;vec c;for i in 0..1048576{a+=i;b+=i}for j in 0..9{c+=j}c[3]}',[3])
    # Grow both structures across block boundaries while retaining an
    # unrelated byte view. Rehash must keep keys already in the old table.
    run("""fn main(){
        let a=bytes(22000000);a[0]=19;
        vec v;map t;
        for i in 0..2100000 {v+=i;if i%5==0 {t[i]=i;}}
        let b=bytes(22000000);
        print(v[2099999]);print(map_len(t));print(t[1500000]+t[10]+a[0]+b[0]);
    }""",[2099999,420000,1500029])
    algo='''fn main(seed:i64){
        var x=seed
        vec v:str
        map hist:str
        map sums
        for i in 0..5000{
            x=x*48271%2147483647
            let k=x%997
            let s=str_concat("키",int_text(k))
            v+=s
            hist[s]+=1
            sums[k]+=x%1000
        }
        var total=0
        for i in 0..5000 {total+=hist[v[i]]}
        for k in 0..997 {total+=map_get_or(sums,k,0)}
        print(map_len(hist))
        total
    }'''
    normal=build(algo)
    timed=build(algo,'--timed')
    for seed in [42,20010,17,174279,9001]:
        x=seed; table={}; total=0
        for i in range(5000):
            x=x*48271%2147483647
            k=x%997
            table[k]=table.get(k,0)+1
            total+=x%1000
        out=[len(table),total+sum(v*v for v in table.values())]
        run(normal,out,seed)
        s=invoke([timed,str(seed)],work).stdout.decode().splitlines()
        check(s[:-1]==list(map(str,out)) and int(s[-1].split()[1])>0,s)
    image=build(algo,'--target','linux-x64' if win else 'windows-x64')
    check(image.read_bytes().startswith(b'\x7fELF' if win else b'MZ'),'wrong image')
    for body,code in [('vec v;v','S334'),('vec v;let copy=v;0','S334'),
                      ('map t; t=0;0','S334'),('map t:bool;0','S336'),
                      ('vec v:str;v+=42;0','S305'),('vec v:str;v+=true;0','S305'),
                      ('map t:str;t[123]=1;0','S305'),('map t:str,bool;t[""]=1;0','S305'),
                      ('map m:str,str;m["x"]+=3;0','S305'),('vec v;v[""]=0;0','S305'),
                      ('vec v;vec_push(v,"x");0','S305'),('map t;vec_push(t,4);0','S305'),
                      ('vec v;map_get(v,0)','S305'),('vec v;f(v)','S334'),
                      ('vec v;vec_get(v)','S307'),('vec v;vec_push(v,1,2);0','S307')]:
        build('fn f(x:i64)=x;fn main(){'+body+'}',err=code)
    d=build('fn main(){vec v:str;vec_push(v,1);0}',err='S305')
    check((d['expected'],d['actual'],d['argIndex'])==('str','i64',2),d)
print(json.dumps(dict(passed=passed,host=host,randomInputs=25000)))
