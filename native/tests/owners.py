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
