"""Value, layout, evaluation order and failure tests for nominal arrays."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke
count=0
def check(ok,data):
    global count
    assert ok,data
    count+=1

row='struct Row{x:i64, name:str}\n'
with TemporaryDirectory(dir=root/'build',prefix='rows-') as folder:
    w=Path(folder)
    src=w/'rows.gy'
    def case(s,expected='',error=None,head=row):
        src.write_bytes((head+s).encode())
        out=w/(str(count)+suffix)
        if error and error.startswith('S'):
            for command in ([cc,'check',src,'--json'],[cc,'build',src,'-o',out]):
                data=json.loads(invoke(command,w,1).stdout)
                check(data['code']==error and not out.exists(),(s,data))
            return
        invoke([cc,'build',src,'-o',out],w)
        p=invoke([out],w,2 if error else 0)
        check(p.stdout.replace(b'\r\n',b'\n')==expected.encode(),(s,p.stdout))
        check(p.stderr.startswith(error.encode()+b' ') if error else not p.stderr,(s,p.stderr))
        return json.loads(invoke([cc,'inspect',src,'--symbols'],w).stdout)
    case('fn main()->i64{var r=Row(2,"old");let prev=r;r.x=r.x+40;r.name="new";print(prev.name);print(r.name);return r.x;}',
         'old\nnew\n42\n')
    case('fn main()->i64{var a=[Row(2,"A"),Row(7,"B")];let old=a;a[0].x=a[0].x+40;print(old[0].x);print(a[1].name);return a[0].x;}',
         '2\nB\n42\n')
    case('fn main()->i64{var a:[Row;3]=[Row(0,"A");3];let old=a;a[2]=Row(42,"Z");print(old[2].x);print(a[0].name);return a[2].x;}',
         '0\nA\n42\n')
    g=case('fn make(n:i64)->[Row;2]{if n==0{return [Row(n,"zero");2];}var rows=make(n-1);rows[0].x=rows[0].x+1;return rows;} fn main()->i64{let a=make(42);let b=make(9);print(b[0].x);return a[0].x;}','9\n42\n')
    check(next(f for f in g['functions'] if f['name']=='make')['result']=='[Row;2]',g)
    case('fn main()->i64{vec v:Row;vec_push(v,Row(12,"A"));let old=v[0];v[0].x=v[0].x+30;v[0].name="B";print(old.x);print(old.name);return v[0].x;}',
         '12\nA\n42\n')
    case('fn main()->i64{map m:str,Row;m["a"]=Row(1,"test");let saved=m["a"];let index = "a";m[index].x=m[index].x+41;print(saved.x);return m["a"].x;}',
         '1\n42\n')
    case('fn main()->i64{vec v:[Row;2];vec_push(v,[Row(42,"A");2]);var a=v[0];a[0].x=21;print(a[0].x);return v[0][0].x;}',
         '21\n42\n')
    case('fn main()->i64{let a=[Row(1,"A");2];let b=array_replace(a,1,Row(42,"B"));print(a[1].name);return b[1].x;}',
         'A\n42\n')
    case('fn f(xs:[Row;1])->[Row;1]{var ys=xs;ys[0].x=ys[0].x*2;return ys;} fn main()->i64{let a=[Row(21,"한글👍")];let b=f(a);print(a[0].x);print(b[0].name);return b[0].x;}',
         '21\n한글👍\n42\n',head='struct Row{x:i64 @offset(120), name:str @offset(0)}\n')
    case('fn marker(n:i64)->Row{print(n);return Row(n,"a");} fn main()->i64{let z=[marker(7);0];let t=[marker(10);98];print(array_len(z));print(array_len(t));return t[97].x;}','7\n10\n0\n98\n10\n')
    case('fn main()->i64{var a=[Row(2,"A");682];a[681].x=a[681].x*21;return a[681].x;}','42\n')
    case('fn main()->i64{var a=[Row(2,"A");683];a[682].x=a[682].x*21;return a[682].x;}','42\n')
    case('fn idx()->i64{print(1);return 0;} fn value()->i64{print(2);return 21;} fn main()->i64{var a=[Row(2,"A")];let index = idx();a[index].x=a[index].x*value();return a[0].x;}',
         '1\n2\n42\n')
    case('fn late()->Row{print(5);return Row(1,"b");} fn main()->i64{var a=[Row(0,"X")];a[1]=late();return 42;}','5\n','R007')
    case('fn late()->i64{print(5);return 3;} fn main()->i64{var a=[Row(0,"X")];a[1].x=late();return 42;}','','R007')
    for idx in ['-1','3','9223372036854775807','-9223372036854775808']:
        case('fn main()->i64{var a=[Row(0,"Y");3];a['+idx+'].name="No";return 42;}',error='R007')
    case('fn main()->i64{let a=[Row(2,"A");0];return a[0].x;}',error='R007')
    case('fn main()->i64{vec v:Row;vec_push(v,Row(1,"X"));v[0].x=v[0].x+vec_pop(v).x;return 0;}',error='R007')
    case('fn main()->i64{map m:str,Row;m["?"].x=123;return 0;}',error='R024')
    for bad,code in [
        ('fn f(xs:[Row;1])->i64 { return xs[0].x; }fn main()->i64 { return f([Row(1,"");3]); }','S305'),
        ('fn main()->i64{let row=Row(1,"");row.x=41;return 0;}','S304'),
        ('fn main()->i64{let rows=[Row(1,"")];rows[0].x=42;return 0;}','S304'),
        ('fn main()->i64{var rows=[Row(1,"");2049];return 0;}','S409'),
        ('fn main()->i64{var rows=[Row(1,"")];rows[0].nme="x";return 0;}','S329'),
        ('fn main()->i64{var rows=[Row(1,"")];rows[0].x=false;return 0;}','S305'),
        ('struct Alt{x:i64,name:str} fn main()->i64{let rows=[Row(1,""),Alt(2,"")];return 0;}','S305'),
        ('fn main()->i64{var rows=[Row(1,"")];rows[0]=99;return 0;}','S305'),
        ('fn main()->i64{var r=Row(2,"A");r.name=r.name+"bad";return 0;}','S305')]:
        case(bad,error=code)
print(json.dumps(dict(target=host,passed=count)))
