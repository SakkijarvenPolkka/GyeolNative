"""Homogeneous arrays, values in owners and retained vs temporary text."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,suffix,invoke,host
count=0
def check(ok,detail=''):
    global count
    assert ok,detail
    count+=1

with TemporaryDirectory(dir=root/'build',prefix='scalar-') as tmp:
    work=Path(tmp)
    source=work/'test.gy'
    serial=0
    def build(text):
        global serial
        serial+=1
        source.write_bytes(text.encode())
        out=work/(str(serial)+suffix)
        invoke([cc,'dev','build',source,'-o',out],work)
        return out
    def properties():
        obj=json.loads(invoke([cc,'inspect',source,'--symbols'],work).stdout)
        return {f['name']:f for f in obj['functions']}
    def run(text,expected,err=''):
        exe=build(text)
        p=invoke([exe],work,2 if err else 0)
        got=p.stdout.decode('utf8').replace('\r\n','\n')
        check(got==''.join(str(v)+'\n' for v in expected),(text,got,expected))
        if err: check(p.stderr.startswith(err.encode()+b' '),p.stderr)
    def bad(text,code):
        source.write_bytes(text.encode())
        diag=json.loads(invoke([cc,'dev','check',source,'--json'],work,1).stdout)
        check(diag['code']==code,(text,diag))
        return diag

    for ty,a,b in [('bool','true','false'),('f64','-4.5','9.25'),('str','"결🙂"','"old"')]:
        prefix=f'''fn f(xs:[{ty};3],n:i64)->[{ty};3]{{
            if n==0 {{return array_replace(xs,2,{b});}}
            var v=xs; v[0]={b};
            return f(v,n-1);
        }}
        fn empty()->[{ty};0]{{return [{a};0];}}
        '''
        run(prefix+f'''fn main()->i64{{
            var x=[{a};3];
            let y=f(x,7);
            var z=y;
            z[0]={a};
            z=array_replace(z,1,{b});
            assert(y[0]=={b}&&y[1]=={a}&&y[2]=={b});
            assert(z[0]=={a}&&z[1]=={b}&&x[2]=={a});
            assert(array_len(empty())==0);
            assert(array_find(empty(),{a})==-1);
            assert(array_contains(z,{a})&&!array_contains(x,{b}));
            vec v:[{ty};3];
            vec_push(v,z);
            z[0]={b};
            map m:str,[{ty};3];
            m["k"]=v[0];
            let saved=m["k"];
            assert(saved[0]=={a});
            return array_find(saved,{b});
        }}''',[1])
        desc=properties()
        check(desc['empty']['result']==f'[{ty};0]' and desc['f']['result']==f'[{ty};3]',desc)
        check(desc['f']['parameters'][0]['type']==f'[{ty};3]',desc)
        d=bad(f'fn main()->i64{{let x:[i64;3]=[{b};3];return 0;}}','S305')
        check(d['expected']=='[i64;3]' and d['actual']==f'[{ty};3]',d)
        for expr in [f'[{b},0]',f'array_replace([{a}],0,1)',f'array_find([{a}],0)']:
            bad('fn main()->i64{let x='+expr+';return 0;}','S305')
        for expr in [f'[{a}][1]',f'[{a}][-1]',f'array_replace([{b};0],0,{a})']:
            run('fn main()->i64{let x='+expr+';return 0;}',[],'R007')
        run(f'fn main()->i64{{var x=[{a};0];x[0]={a};return 0;}}',[],'R007')
        run(f'fn main()->i64{{var x=[{a};2048];x[2047]={b};return array_find(x,{b});}}',[2047])
        bad(f'fn main()->i64{{let a=[{a};2049];return 0;}}','S409')

    run('''fn main()->unit{
        let nan=0.0/0.0;
        let v=[nan,-0.0,0.0,1.0];
        print(array_find(v,nan));print(array_find(v,0.0));
        print(array_contains(v,-0.0));print(array_contains(v,nan));
        let order=[1e30,1.0,-1e30,7.0];
        print(trunc_i64(array_sum(order)));
        var xs=[1.0,2.0];
        xs[0]=xs[0]+5.0;xs[1]=xs[1]*xs[0];xs[0]=xs[0]/2.0;xs[1]=xs[1]-1.0;
        print(trunc_i64(array_sum(xs)));print(f64_bits(array_sum([-0.0;0])));
    }''',[-1,1,'true','false',7,14,0])
    run(r'''fn main()->unit{
        let a=str_concat("A\0","결");
        let x=["a","a\0","A\0",a,"A\0결"];
        print(array_find(x,"A\0결"));print(array_find(x,"a\0"));print(array_find(x,""));
        print(array_contains(x,str_concat("A\0","결")));
        print(array_contains(["","xx"],""));
    }''',[3,1,-1,'true','true'])
    for src in ['array_sum(["not numeric"])','array_sum([true])','[true,false,1]']:
        bad('fn main()->i64{let x='+src+';return 0;}','S305')
    for val in ['true','"x"','1.0']:
        bad(f'fn main()->i64{{var x=[{val}];x[0]=x[0]%{val};return 0;}}','S305')
    # Returned string arrays, escaping first/last writes and saved copies.
    run('''fn pair(x:i64)->[str;2]{return [int_text(x),str_concat("v",int_text(x))];}
        fn main()->unit{
            var a=["";2];
            var rows=["";2];
            for i in 0..20{
                let t=pair(i);
                if i==0 {a=t;}
                rows[i%2]=t[1];
            }
            print(a[0]);print(a[1]);print(rows[0]);print(rows[1]);
        }''',[0,'v0','v18','v19'])
    # A numeric record never pins text. A map key owns a separate copy.
    run('''struct P{x:f64,y:f64}
        fn main()->unit{
            var state=[P(0.0,0.0);2];
            map tally:str,P;
            for i in 0..1100000{
                let tmp=int_text(i);
                state[1].x=state[1].x+to_f64(byte_len(tmp));
                if i<4{tally[tmp]=state[1];}
            }
            let start=tally["0"];
            print(trunc_i64(start.x));print(trunc_i64(state[1].x));
        }''',[1,6588890])
print(json.dumps(dict(host=host,passed=count)))
