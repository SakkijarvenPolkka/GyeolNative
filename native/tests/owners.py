"""Native owners, aggregate snapshots and deterministic failures on both hosts."""
from tempfile import TemporaryDirectory
from pathlib import Path
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,win,suffix,invoke,host,dev_success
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
        p=invoke([cc,'dev','build',path,'-o',out,*extra],work,1 if err else 0)
        d=json.loads(p.stdout)
        if err:
            check(d.get('code')==err and not out.exists(),(d,src))
            return d
        check(d==dev_success() and out.is_file(),(d,src))
        return out
    def run(src,out,*args,err=None):
        exe=build(src) if type(src)==str else src
        p=invoke([exe,*map(str,args)],work,2 if err else 0)
        check(p.stdout.decode().splitlines()==[str(v) for v in out],(src,p.stdout[:240],p.stderr))
        if err: check(p.stderr.startswith(err.encode()+b' '),(src,err,p.stderr))
    # The descriptor belongs to the caller. Reads can alias. A reborrow
    # has the same type and cannot add write permission or escape.
    run("""fn sum(a:vec[i64],b:vec[i64])->i64 { return a[0]+b[0]; }
    fn put(v:mut vec[i64],x:i64)->unit{vec_push(v,x);}
    fn main()->i64{vec v:i64;put(v,21);return sum(v,v);}""",[42])
    run("""fn put(a:i64,b:bool,c:str,d:i64,e:mut vec[str],f:mut map[str,i64],
                           g:mut builder,h:vec[str],i:i64,j:bool)->unit{
        assert(b && j);vec_push(e,c);f[h[0]]=a+d+i;append(g,h[0]);
    }
    fn main()->i64{vec v:str;vec h:str;vec_push(h,"k");map m:str,i64;builder b;
        put(10,true,"k",12,v,m,b,h,20,true);assert(finish(b)==v[0]);return m[v[0]];}""",[42])
    run("""struct Row { id:i64, text:str }
    fn write(rows:mut vec[Row],byName:mut map[str,Row],out:mut builder,i:i64)->unit{
        let key=int_text(i);let row=Row(i,str_concat("r",key));
        vec_push(rows,row);byName[key]=row;append_join(out,",",key);
    }
    fn pass(rows:mut vec[Row],m:mut map[str,Row],out:mut builder,n:i64)->unit {
        for i in 0..n {write(rows,m,out,i);}
    }
    fn read(rows:vec[Row],m:map[str,Row],out:builder,n:i64)->i64{
        assert(vec_len(rows)==n && map_len(m)==n);
        for i in 0..n {let expected=str_concat("r",int_text(i));
            assert(rows[i].text==expected && m[int_text(i)].text==expected);}
        return byte_len(finish(out));
    }
    fn main()->i64{
        vec v:Row;map m:str,Row;builder b;
        pass(v,m,b,24000);
        vec other:i64;builder noise;
        for i in 0..40000 {vec_push(other,i);append(noise,"garbage");}
        return read(v,m,b,24000);
    }""",[len(','.join(map(str,range(24000))))])
    run("""fn step(b:mut builder,x:mut vec[str])->bool{
        let n=vec_len(x);append(b,int_text(n));vec_push(x,int_text(n));
        return n<2000;
    }
    fn main()->i64{builder b;vec v:str;while step(b,v) {if vec_len(v)>20 {continue;}}
        builder temp;for j in 0..1000 {append(temp,"x");}
        assert(finish(temp)!="");
        print(v[2000]);return byte_len(finish(b));}""",[2000,len(''.join(map(str,range(2001))))])
    run("""fn recurse(v:mut vec[i64],b:mut builder,n:i64)->i64 {
        if n==0 {return vec_len(v);}
        vec_push(v,n);append(b,int_text(n));
        let r=recurse(v,b,n-1);vec_push(v,n);return r;
    }
    fn main()->i64{vec v:i64;builder b;let n=recurse(v,b,90);assert(vec_len(v)==180);
        assert(v[0]==90 && v[179]==90);print(finish(b));return n;}""",[''.join(map(str,range(90,0,-1))),90])
    # Saturate, clear, pop and reuse slots across several growth steps.
    # A saved element has independent value semantics for both owners.
    run("""struct Row { key:i64, value:i64 }
    fn cycle(v:mut vec[Row],t:mut map[i64,Row],m:i64)->i64 {
        vec_clear(v);map_clear(t);
        for i in 0..m {vec_push(v,Row(i,1));t[i]=Row(i,2);}
        let x=v[0];let y=t[0];let z=vec_pop(v);
        vec_push(v,Row(-1,-2));
        for i in 0..m {v[i]=Row(-i,3);t[i]=Row(-i,4);}
        return x.value+y.value+z.key+z.value+v[0].value+t[0].value;
    }
    fn main()->i64 {
        var n=0;
        for pass in 0..13 {
            vec v:Row;map t:i64,Row;
            for j in 1..13 {let m=1<<j;assert(cycle(v,t,m)==m+10);n=n+1;}
            let a=v[0];let b=t[0];
            for k in 0..9000 {v[0]=Row(k,k);t[0]=Row(k,0-k);}
            assert(a.value==3 && b.value==4);
        }
        return n;
    }""",[156])
    # Save descriptor and key once. The RHS can change the address,
    # replace the record or delete the slot before the final store.
    for table,owner in [(False,'vec[Row]'),(True,'map[i64,Row]')]:
        decl='map v:i64,Row;v[0]=Row(40);' if table else 'vec v:Row;vec_push(v,Row(40));'
        grow='v[i]=Row(i);' if table else 'vec_push(v,Row(i));'
        clear='map_clear(v);' if table else 'vec_clear(v);'
        code="""struct Row{x:i64}
        fn key()->i64{print(7);return 0;}
        fn change(v:mut OWNER)->i64{BODY return 2;}
        fn main()->i64{DECL let i=key(); v[i].x=v[i].x+change(v);return v[0].x;}"""
        code=code.replace('OWNER',owner).replace('DECL',decl)
        run(code.replace('BODY','for i in 0..2000 {'+grow+'}'),[7,42])
        run(code.replace('BODY',clear),[7],err='R024' if table else 'R007')
    run("""fn put(v:mut vec[i64],n:i64)->i64{vec_push(v,n);return vec_len(v);}
    fn main()->i64{vec v:i64;let len=put(v,put(v,42));assert(len==2);return v[0];}""",[42])
    # A read alone cannot extend the lifetime of unrelated allocations.
    run("""fn get(v:vec[str])->str {return str_slice(v[0],0,1);}
    fn main()->unit{vec v:str;vec_push(v,"🌱!");let a=get(v);vec_clear(v);print(a);}""",['🌱'])
    for ty,statement in [('builder','append(t,"bad");'),('builder','append_join(t,"","bad");'),
            ('vec[i64]','t[0]=42;'),('vec[i64]','_=vec_pop(t);'),
            ('vec[i64]','vec_clear(t);'),('vec[i64]','vec_push(t,0);'),('vec[i64]','t[0]=t[0]+1;'),
            ('map[str,i64]','t["x"]=0;'),('map[str,i64]','map_clear(t);')]:
        build(f'fn bad(t:{ty})->unit{{{statement}}} fn main()->unit{{}}',err='S304')
    for src,err in [
        ('fn use(t:mut builder)->unit{append(t,"x");}fn bad(t:builder)->unit{use(t);}fn main()->unit{}','S304'),
        ('fn use(t:mut vec[i64])->unit{vec_push(t,1);}fn bad(t:vec[i64])->unit{use(t);}fn main()->unit{}','S304'),
        ('fn f(t:map[str,i64])->i64 { return t; }fn main()->unit{}','S334'),
        ('fn f(t:builder)->i64 { return t; }fn main()->unit{}','S327'),
        ('fn f(t:vec[str])->unit{let x=t;}fn main()->unit{}','S334'),
        ('fn main(x:builder)->unit{}','S308'),
        ('fn f(t:vec[[]u8])->unit{}fn main()->unit{}','S334'),
        ('fn f(t:map[bool,str])->unit{}fn main()->unit{}','S336'),
        ('fn f(t:vec[bool])->unit{}fn main()->unit{vec x:i64;f(x);}','S334'),
        ('fn f(t:vec[i64])->unit{}fn main()->unit{vec x:i64;f((x));}','S334'),
        ('fn f(t:vec[i64])->unit{}fn main()->unit{map x:i64,i64;f(x);}','S334'),
        ('fn f(t:map[str,str])->unit{}fn main()->unit{map x:str,i64;f(x);}','S334'),
        ('fn f(t:map[i64,i64])->unit{}fn main()->unit{map x:str,i64;f(x);}','S334'),
        ('fn f(t:builder)->unit{}fn main()->unit{f("text");}','S334'),
        ('fn f(t:mut builder,u:mut builder)->unit{}fn main()->unit{builder b;f(b,b);}','S334'),
        ('fn f(t:mut vec[i64],u:vec[i64])->unit{}fn main()->unit{vec v:i64;f(v,v);}','S334'),
        ('fn f(t:vec[i64],u:mut vec[i64])->unit{}fn main()->unit{vec v:i64;f(v,v);}','S334'),
        ('fn f(t:vec[i64],n:i64,u:mut vec[i64])->unit{}fn main()->unit{vec v:i64;f(v,vec_len(v),v);}','S334')]:
        build(src,err=err)
    demo=(root/'examples/word_count.gy').read_text('utf8')
    run(demo,['결 2','a 1','🌱 2','결 1'],'결','a','결','🌱','결','🌱')
    run(demo,[])
    run('fn main()->i64{vec v:str;vec_push(v,"결");map m:str,i64;let index = v[0];m[index]=map_get_or(m,index,0)+42;return m["결"];}',[42])
    run('fn main()->i64{vec flags:bool;vec_push(flags,true);vec_push(flags,false);flags[1]=flags[0];if vec_pop(flags) {return 42;} return 0;}',[42])
    run('fn main()->i64{map counts:str,i64;counts["a"]=1;let index = str_concat("","a");counts[index]=map_get_or(counts,index,0)+41;return counts["a"];}',[42])
    run('struct Row{n:i64,word:str}\nfn main()->i64{map m:str,Row;m["a"]=Row(42,"life");let x=m["a"];m["a"]=Row(0,"death");print(x.word);return x.n;}',["life",42])
    run('fn main()->i64{vec arr:[i64;2];var a=[6,7];vec_push(arr,a);a[0]=a[0]+100;let old=arr[0];arr[0]=a;return old[0]*old[1];}',[42])
    run('fn main()->i64{vec v:Result;vec_push(v,Ok(42));vec_push(v,Err("bad"));print(error_or(vec_pop(v),"err"));return value_or(v[0],0);}',["bad",42])
    run('fn main()->unit{map m:i64,str;m[-1]="yes";print(map_get_or(m,-1,"fail"));print(m[-1]);}',["yes","yes"])
    run('fn main()->i64{map m:str,[i64;2];m["key"]=[1,42];return m["key"][1];}',[42])
    run('fn main()->i64{vec v:i64;vec_push(v,2);v[0]=v[0]*21;return v[0];}',[42])
    run('fn main()->i64{map m:str,i64;for i in 0..10000{let index = int_text(i);m[index]=map_get_or(m,index,0)+i;} return m["42"];}',[42])
    run('fn main()->i64{vec v:i64;for i in 0..10000 { vec_push(v,i); } return v[42];}',[42])
    run('fn main()->i64{map m:str,i64; m["a\\0x"]=42; m["a\\0y"]=11; return m["a\\0x"];}',[42])
    run('fn main()->i64{map t:str,bool;t[""]=true;t["a\\0"]=false;assert(t[""]&&!t["a\\0"]);return map_len(t);}',[2])
    run('fn main()->i64{vec v:[i64;0];vec_push(v,[]);return array_len(v[0]);}',[0])
    run('fn main()->i64{map m:str,Result;m["yes"]=Ok(42);m["no"]=Err("no");let y=m["yes"];map_clear(m);return value_or(y,-1);}',[42])
    row='struct Row{x:i64 @offset(16),label:str @offset(0)}\n'
    run(row+'''fn make(n:i64)->Row {
        vec rows:Row;
        vec_push(rows,Row(n,int_text(n)));
        if n==0 {return rows[0];}
        let smaller=make(n-1);
        assert(smaller.x==n-1);
        return rows[0];
    }
    fn main()->i64{let a=make(42);let b=make(12);print(a.label);return a.x+b.x;}''',['42',54])
    run(row+'''fn main()->i64{vec rows:Row; map by_id:str,Row;
        for i in 0..4096 {vec_push(rows,Row(i,int_text(i)));by_id[rows[i].label]=rows[i];}
        vec_clear(rows);
        var sum=0;
        for j in 0..4096 {let r=by_id[int_text(j)];assert(r.label==int_text(j));sum=sum+r.x;}
        return sum;}''',[4095*4096//2])
    run('fn mark(x:i64)->i64{print(x);return x;} fn main()->i64{vec v:i64;vec_push(v,1);let index = mark(0);v[index]=v[index]+mark(41);return v[0];}',[0,41,42])
    run('fn mark(x:i64)->i64{print(x);return x;} fn main()->i64{map m:i64,i64;let index = mark(0);m[index]=map_get_or(m,index,0)+mark(41);return map_get_or(m,0,mark(5));}',[0,41,5,41])
    run('fn main()->i64{vec v:i64;vec_push(v,40);vec_push(v,2);v[0]=v[0]+vec_pop(v);return v[0];}',[42])
    run('fn main()->i64{vec v:i64;vec_push(v,40);v[0]=v[0]+vec_pop(v);return 0;}',[],err='R007')
    for access in ['v[-1]','v[1]','v[9223372036854775807]','v[-9223372036854775808]']:
        run('fn main()->i64{vec v:i64;vec_push(v,0);return '+access+';}',[],err='R007')
    run('fn main()->i64{vec v:i64;return vec_pop(v);}',[],err='R007')
    run('fn main()->i64{map m:str,i64;return m["x"];}',[],err='R024')
    run('fn main()->i64{map m:i64,i64;m[7]=8;map_clear(m);return m[7];}',[],err='R024')
    mark='fn mark()->i64{print(42);return 1;} fn main()->i64{vec v:i64;v[0]'
    run(mark+'=mark();return 0;}',[42],err='R007')
    run(mark+'=v[0]+mark();return 0;}',[],err='R007')
    run('fn main()->i64{map m:i64,i64;m[0]=1;m[-9223372036854775808]=10;m[9223372036854775807]=31;return m[0]+m[-9223372036854775808]+m[9223372036854775807];}',[42])
    run('fn main()->i64{var sum=0;for j in 0..5000{map m:i64,i64;vec v:i64;for i in 0..128{m[i]=i;vec_push(v,i);}sum=sum+(m[0]+v[1]+map_len(m));} return sum;}',[5000*129])
    run('fn one()->i64{vec v:i64;for i in 0..65536{vec_push(v,i);}return v[1];} fn main()->i64{var t=0;for i in 0..125{t=t+one();}return t;}',[125])
    cap=build('fn main(n:i64)->i64{vec v:i64;for i in 0..n{vec_push(v,i);}return v[n-1];}')
    run(cap,[1048575],1048576)
    run(cap,[1048576],1048577)
    cap=build('fn main(n:i64)->i64{map m:i64,i64;for i in 0..n{m[i]=i;}m[5]=42;return m[5]+map_len(m);}')
    run(cap,[196608+42],196608)
    run(cap,[196609+42],196609)
    run('fn main()->i64{vec a:i64;vec b:i64;vec c:i64;for i in 0..1048576{vec_push(a,i);vec_push(b,i);}for j in 0..9{vec_push(c,j);}return c[3];}',[3])
    # Grow both structures across block boundaries while retaining an
    # unrelated byte view. Rehash must keep keys already in the old table.
    run("""fn main()->unit{
        let a=bytes(22000000);a[0]=19;
        vec v:i64;map t:i64,i64;
        for i in 0..2100000 {vec_push(v,i);if i%5==0 {t[i]=i;}}
        let b=bytes(22000000);
        print(v[2099999]);print(map_len(t));print(t[1500000]+t[10]+a[0]+b[0]);
    }""",[2099999,420000,1500029])
    algo='''fn main(seed:i64)->i64{
        var x=seed;
        vec v:str;
        map hist:str,i64;
        map sums:i64,i64;
        for i in 0..5000{
            x=x*48271%2147483647;
            let k=x%997;
            let s=str_concat("키",int_text(k));
            vec_push(v,s);
            hist[s]=map_get_or(hist,s,0)+1;
            sums[k]=map_get_or(sums,k,0)+(x%1000);
        }
        var total=0;
        for i in 0..5000 {total=total+hist[v[i]];}
        for k in 0..997 {total=total+map_get_or(sums,k,0);}
        print(map_len(hist));
        return total;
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
    for body,code in [
        ('vec v:i64;return v;', 'S334'),('vec v:i64;let copy=v;return 0;', 'S334'),
        ('map t:str,i64;t=0;return 0;', 'S334'),('map t:bool,i64;return 0;', 'S336'),
        ('vec v:str;vec_push(v,42);return 0;', 'S305'),('vec v:str;vec_push(v,true);return 0;', 'S305'),
        ('map t:str,i64;t[123]=1;return 0;', 'S305'),('map t:str,bool;t[""]=1;return 0;', 'S305'),
        ('map m:str,str;m["x"]=m["x"]+3;return 0;', 'S305'),('vec v:i64;v[""]=0;return 0;', 'S305'),
        ('vec v:i64;vec_push(v,"x");return 0;', 'S305'),('map t:str,i64;vec_push(t,4);return 0;', 'S305'),
        ('vec v:i64;return map_get_or(v,0,0);', 'S305'),('vec v:i64;return f(v);', 'S334'),
        ('vec v:i64;return vec_len(v,1);', 'S307'),('vec v:i64;vec_push(v,1,2);return 0;', 'S307')]:
        build('fn f(x:i64)->i64{return x;}fn main()->i64{'+body+'}',err=code)
    d=build('fn main()->i64{vec v:str;vec_push(v,1);return 0;}',err='S305')
    check((d['expected'],d['actual'],d['argIndex'])==('str','i64',2),d)
print(json.dumps(dict(passed=passed,host=host,randomInputs=25000)))
