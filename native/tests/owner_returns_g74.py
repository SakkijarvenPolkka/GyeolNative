"""Black-box tests for transfers, member loans, and lifetime boundaries."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = sys.platform == 'win32'
HOST = 'windows-x64' if WINDOWS else 'linux-x64'
DEFAULT = ROOT / 'build' / ('gyeol.exe' if WINDOWS else 'gyeol-linux-x64')
ENV = {'PATH': ''}
if WINDOWS:
    ENV.update({k: os.environ[k] for k in ('SystemRoot', 'windir') if k in os.environ})


def check(ok, details):
    if not ok:
        raise AssertionError(details)


def invoke(args, cwd, code=0):
    p = subprocess.run(args, cwd=cwd, input=b'', capture_output=True, env=ENV, timeout=45)
    check(p.returncode == code, (args, code, p.returncode, p.stdout[:400], p.stderr[:200]))
    if code != 2:
        check(not p.stderr, (args, p.stderr[:200]))
    return p


def digest(data):
    return sha256(data).hexdigest()


def program(body):
    return 'fn main()->i64{' + body + '}'


def suite(compiler, work):
    cases = []
    names = set()

    def trial(name, source, output='42', *, error=None, trap=None, span=None,
              inspect=False, cross=False, runs=None):
        check(name not in names, name)
        names.add(name)
        directory = work / name
        directory.mkdir()
        units = [source] if isinstance(source, str) else source
        paths = []
        for i, unit in enumerate(units):
            path = directory / ('unit%d.gy' % i)
            path.write_bytes(unit.encode())
            paths.append(path)
        out = directory / ('app.exe' if WINDOWS else 'app')
        row = dict(name=name, sources=[digest(p.read_bytes()) for p in paths])
        if len(paths) == 1:
            commands = [['check', *paths, '--json'], ['build', *paths, '-o', out]]
        else:
            commands = [['check-many', *paths, '--json'], ['build-many', '-o', out, *paths]]
        for cmd in commands:
            data = json.loads(invoke([compiler, 'dev', *cmd], directory, int(bool(error))).stdout)
            if error:
                check(data.get('ok') is False and data.get('code') == error and not out.exists(),
                      (name, cmd[0], data))
                site = data['span']
                unit_index = data.get('fileIndex', 1) - 1
                check(0 <= unit_index < len(paths), (name, data))
                raw = paths[unit_index].read_bytes()
                check(0 <= site['start'] <= site['end'] <= len(raw), (name, data))
                if span is not None:
                    check((site['start'], site['end']) == span, (name, data, span))
                row[cmd[0]] = dict(code=error, span=site, fileIndex=unit_index+1)
                row['noArtifact'] = True
            else:
                check(data.get('ok') is True, (name, data))
                row[cmd[0]] = 'pass'
        if not error:
            check(out.is_file(), name)
            row['imageSha256'] = digest(out.read_bytes())
            row['runs'] = []
            for argv, expected in (runs if runs is not None else [([], output)]):
                p = invoke([out, *map(str, argv)], directory, 2 if trap else 0)
                wanted = (expected + '\n').encode() if expected else b''
                check(p.stdout.replace(b'\r\n', b'\n') == wanted, (name, argv, p.stdout[:256], wanted[:256]))
                if trap:
                    check(p.stderr.startswith(trap.encode() + b' '), (name, p.stderr))
                row['runs'].append(dict(args=argv, stdout=expected, trap=trap))
            if cross:
                target = 'linux-x64' if WINDOWS else 'windows-x64'
                peer = directory / ('other' if WINDOWS else 'other.exe')
                data = json.loads(invoke([compiler, 'dev', 'build', *paths, '-o', peer, '--target', target], directory).stdout)
                check(data == {'ok': True, 'certified': False, 'mode': 'development'} and peer.read_bytes().startswith(b'\x7fELF' if WINDOWS else b'MZ'), name)
                row['crossBuildOnly'] = dict(target=target, imageSha256=digest(peer.read_bytes()))
        cases.append(row)
        if inspect:
            return json.loads(invoke([compiler, 'inspect', *paths, '--symbols'], directory).stdout)

    example = (ROOT / 'examples/owner_returns_g74.gy').read_text('utf8')
    info = trial('example', example, inspect=True, cross=True)
    index = next(r for r in info['structs'] if r['name'] == 'Index')
    check(index['payloadBytes'] == 88, index)
    check([(r['name'], r['type'], r['offsetBytes']) for r in index['fields']] ==
          [('rows', 'vec', 0), ('by_name', 'map', 40), ('revision', 'i64', 80)], index)

    vec = 'fn make(n:i64)->vec[i64]{vec v:i64;vec_push(v,n);return v;}'
    table = 'fn tab(n:i64)->map[str,i64]{map m:str,i64;m[int_text(n)]=n;return m;}'
    pair = 'struct Pair{a:vec[i64],b:vec[i64]}'
    loan = 'fn add(a:mut vec[i64],b:vec[i64])->unit{vec_push(a,b[0]);}'
    use = 'fn count(a:vec[i64],b:vec[i64])->i64{return a[0]+b[0];}'
    box = 'struct Bag{v:vec[Row],m:map[str,Row]}struct Row{x:i64,s:str}'
    bag = box + 'fn bag()->Bag{vec a:Row;map b:str,Row;return Bag(a,b);}'
    bind = 'var p=Pair(make(21),make(42));'
    trial('siblings', vec + table + program('''
        let v:vec[i64]=make(40);let m:map[str,i64]=tab(2);
        let other=make(111);let another=tab(999);
        assert(other[0]==111&&another["999"]==999);
        vec_push(v,19);m["new"]=3;return v[0]+m["2"];'''))
    trial('forward', vec + '''
        fn forward(n:i64)->vec[i64]{return (make(n));}
        fn grow(n:i64)->vec[i64]{
            if n==0{return forward(0);}
            let v=grow(n-1);vec_push(v,n);return v;
        }''' + program('let x=grow(72);let y=grow(30);return x[20]+y[22];'))
    trial('empty_growth', '''
        fn flags()->vec[bool]{vec f:bool;return f;}
        fn values()->map[i64,f64]{map x:i64,f64;return x;}
        fn main()->i64{
            let a=flags();var m=values();
            for i in 0..130 {vec_push(a,i%2==0);m[i]=to_f64(i);}
            assert(a[24]&&!a[25]);assert(m[42]==42.0);
            vec_clear(a);map_clear(m);vec_push(a,true);m[-1]=42.0;
            assert(vec_pop(a));return trunc_i64(m[-1]);
        }''')
    trial('keys', r'''
        fn make()->map[str,str]{
            map m:str,str;m["결\0x"]=str_concat("a","b");m["결\0y"]="c";m[""]="z";return m;
        }
        fn main()->i64{
            let m=make();let n=make();
            for i in 0..10000 {n[int_text(i)]=int_text(i);}
            assert(m["결\0x"]=="ab"&&m["결\0y"]=="c"&&m[""]=="z");
            assert(map_len(m)==3&&map_has(n,"9999"));return 42;
        }''')
    trial('snapshot', '''
        struct Store{v:vec[[i64;2]],m:map[i64,Result]}
        fn make()->Store{
            vec v:[i64;2];map m:i64,Result;vec_push(v,[20,22]);m[0]=Err(int_text(42));
            return Store(v,m);
        }
        fn main()->i64{
            var s=make();let a=s.v[0];let b=s.m[0];s.v[0]=[3,4];s.m[0]=Ok(0);
            assert(error_or(b,"bad")=="42");return a[0]+a[1];
        }''')
    trial('forward_record', bag + '''
        fn fill(n:i64)->Bag{
            var b=bag();
            for i in 0..n {
                let text=str_concat("결",int_text(i));let r=Row(i,text);
                vec_push(b.v,r);b.m[text]=r;
            }
            return b;
        }
        fn main()->i64{
            var x=fill(4097);let y=fill(9);let old=x.v[20];let prev=x.m["결22"];
            x.v[20].x=10;x.m["결22"].s="changed";
            assert(old.x==20&&prev.s=="결22"&&vec_len(y.v)==9);
            assert(map_len(x.m)==4097&&x.v[4096].s=="결4096");
            return old.x+prev.x;
        }''')
    trial('branch_return', pair + vec + '''
        fn choose(n:i64)->Pair{
            let v=make(21);
            if n==0{return Pair(v,make(1));}
            vec_push(v,2);return Pair(make(21),v);
        }
        fn take(n:i64)->vec[i64]{
            let p=choose(n);if n==0{return p.a;}return p.b;
        }
        fn main()->i64{let a=take(0);let b=take(1);assert(vec_len(b)==2);return a[0]+b[0];}''')
    trial('member_map_return', table + '''
        struct T{m:map[str,i64]}
        fn acquire()->map[str,i64]{let box=T(tab(42));return box.m;}
        fn main()->i64{let m=acquire();let n=tab(8);return m["42"];}''')
    trial('borrow_distinct', pair + vec + loan + program(bind + 'add(p.a,p.b);return p.a[1];'))
    trial('borrow_readers', pair + vec + use + program(bind + 'return count(p.a,p.a);'))
    trial('borrow_other_root', pair + vec + loan +
          program(bind + 'let q=Pair(make(42),make(2));add(p.a,q.a);return p.a[1];'))
    trial('two_writers', pair + vec + '''
        fn write(a:mut vec[i64],b:mut vec[i64])->unit{
            vec_push(a,12);vec_push(b,30);
        }''' + program(bind+'write(p.a,p.b);return p.a[1]+p.b[1];'))
    trial('reverse_alias', pair + vec + '''
        fn bad(a:vec[i64],k:i64,b:mut vec[i64])->unit{}
        ''' + program(bind+'bad(p.a,vec_len(p.b),p.a);return 0;'), error='S334')
    trial('same_writer', pair + vec + '''
        fn bad(a:mut vec[i64],b:mut vec[i64])->unit{}
        ''' + program(bind+'bad(p.a,p.a);return 0;'), error='S334')
    trial('reuse_after_scope', pair + vec + program('''
        var sum=0;
        for i in 0..7{
            let x=make(3);let y=make(3);let p=Pair(x,y);sum=sum+p.a[0]+p.b[0];
        }
        let z=make(17);assert(z[0]==17);return sum;'''))
    trial('max_fields', 'struct Wide{'+','.join('v%d:vec[i64]'%i for i in range(16))+'}'+vec+
          'fn wide()->Wide{return Wide('+','.join('make(%d)'%i for i in range(16))+');}'+
          program('var w=wide();let q=wide();w.v15[0]=41;assert(q.v15[0]==15);return w.v15[0]+q.v1[0];'))
    trial('wide_locals', vec + program(''.join('let x%d=make(%d);'%(i,i) for i in range(50))+
          'assert(x49[0]==49);return x1[0]+x41[0];'))
    trial('outer_member_writes', bag + '''
        fn add(v:mut vec[Row],m:mut map[str,Row],i:i64)->unit{
            let key=str_concat("a",int_text(i));let r=Row(i,key);vec_push(v,r);m[key]=r;
        }
        fn main()->i64{
            var a=bag();
            for i in 0..2049{add(a.v,a.m,i);}
            var noise=bag();for j in 0..2049{add(noise.v,noise.m,j+1);}
            assert(a.v[2048].s=="a2048"&&a.m["a2048"].x==2048);return a.v[21].x+a.m["a21"].x;
        }''')
    trial('condition_growth', bag + '''
        fn step(v:mut vec[Row])->bool{
            let n=vec_len(v);vec_push(v,Row(n,int_text(n)));return n<64;
        }
        fn main()->i64{
            var a=bag();while step(a.v){if vec_len(a.v)>3{continue;}}
            var b=bag();while step(b.v){}
            assert(a.v[64].s=="64");return a.v[42].x;
        }''')
    trial('loop_return', '''
        fn make(n:i64)->vec[str]{
            for i in 0..n {vec v:str;vec_push(v,str_concat("r",int_text(i)));if i==42{return v;}}
            vec empty:str;return empty;
        }
        fn main()->i64{
            let x=make(100);let y=make(9);assert(vec_len(y)==0&&x[0]=="r42");return 42;
        }''')
    trial('argument_order', pair + '''
        fn marked(n:i64)->vec[i64]{print(n);vec x:i64;vec_push(x,n);return x;}
        fn main()->i64{
            let p=Pair(marked(40),marked(2));return p.a[0]+p.b[0];
        }''', '40\n2\n42')
    trial('member_key_order', '''
        struct A{m:map[i64,i64]}
        fn key()->i64{print(1);return 7;}
        fn value()->i64{print(2);return 42;}
        fn main()->i64{map m:i64,i64;var x=A(m);x.m[key()]=value();return x.m[7];}
        ''', '1\n2\n42')
    trial('map_default_eager', '''
        struct A{m:map[str,i64]}
        fn miss()->i64{print(7);return 5;}
        fn main()->i64{
            map m:str,i64;m["key"]=42;let x=A(m);return map_get_or(x.m,"key",miss());
        }''', '7\n42')
    trial('record_array_payload', '''
        struct Entry{x:i64,tag:str}
        struct P{v:vec[[Entry;2]],m:map[str,[Entry;2]]}
        fn produce()->P{
            vec v:[Entry;2];map m:str,[Entry;2];let a=[Entry(20,"x"),Entry(22,"y")];
            vec_push(v,a);m["a"]=a;return P(v,m);
        }
        fn main()->i64{
            var a=produce();let old=a.m["a"];let b=produce();
            map_clear(a.m);vec_clear(a.v);assert(old[1].tag=="y");
            return b.v[0][0].x+old[1].x;
        }''')
    trial('member_bounds', pair+vec+program(bind+'return p.a[-1];'), '', trap='R007')
    trial('member_missing', bag+program('let x=bag();return x.m["absent"].x;'), '', trap='R024')
    loops = trial('temporary_return_reclaim', vec + program('''
        var sum=0;
        for i in 0..20000 {
            let a=make(i);if i%2==0{continue;}if i==19999{break;}sum=sum+a[0];
        }
        return sum;'''), str(sum(range(1, 19999, 2))), inspect=True)
    main = next(f for f in loops['functions'] if f['name'] == 'main')
    check(main['machine']['lifetimes']['ownerLoops'] >= 1, main['machine']['lifetimes'])

    # The same receiver can be cleared or grown while evaluating a field RHS.
    for key, decl, member, body, init, trap in [
        ('vector', 'vec[Row]', 'v[0]', 'vec_push(t,Row(i,"v"));', 'vec_push(x.v,Row(40,"old"));', 'R007'),
        ('table', 'map[str,Row]', 'm["0"]', 't[int_text(i)]=Row(i,"m");', 'x.m["0"]=Row(40,"old");', 'R024')]:
        template = bag + 'fn change(t:mut '+decl+')->i64{BODY return 2;}' + program(
            'var x=bag();'+init+'x.'+member+'.x=x.'+member+'.x+change(x.'+member[0]+');return x.'+member+'.x;')
        trial('resize_'+key, template.replace('BODY', 'for i in 1..5000{'+body+'}'))
        trial('removed_'+key, template.replace('BODY', decl[:3]+'_clear(t);'), '', trap=trap)
    # A deliberately wrong source chooses the other owner. The assertion
    # must trap even though the declared collection shapes agree.
    witness = '''fn choose()->vec[i64]{
        vec left:i64;vec right:i64;vec_push(left,42);vec_push(right,13);return SELECT;}
        fn main()->i64{let x=choose();assert(x[0]==42);return x[0];}'''
    trial('right_owner', witness.replace('SELECT', 'left'))
    trial('wrong_owner', witness.replace('SELECT', 'right'), '', trap='R008')

    lib = 'module data;' + vec + table
    client = 'import data;' + program('let x=data.make(40);let y=data.tab(2);return x[0]+y["2"];')
    trial('module_first', [lib, client])
    trial('module_last', [client, lib])
    trial('multi_shape', [lib, 'import data;' + program('let x:vec[bool]=data.make(3);return 0;')], error='S334')

    # A deterministic Python model checks capacity boundaries, independent
    # sibling returns, map collisions in the key domain and returned text.
    model = '''
        struct ResultSet{xs:vec[str],hist:map[str,i64]}
        fn make(seed:i64,n:i64)->ResultSet{
            vec xs:str;map m:str,i64;var x=seed;
            for i in 0..n{
                x=x*48271%2147483647;
                let k=str_concat("키",int_text(x%997));vec_push(xs,k);m[k]=map_get_or(m,k,0)+1;
            }
            return ResultSet(xs,m);
        }
        fn main(seed:i64,n:i64)->i64{
            let a=make(seed,n);let b=make(seed+1,n+1);var sum=0;
            for i in 0..vec_len(a.xs){sum=sum+a.hist[a.xs[i]];}
            assert(vec_len(b.xs)==n+1);print(map_len(a.hist));return sum;
        }'''
    runs = []
    for seed, n in [(1,0), (17,1), (5,7), (6,8), (7,9), (77,15), (88,16), (99,17),
                    (9001,257), (20010,4097), (174279,10000), (42,12000)]:
        counts = {}
        x = seed
        for _ in range(n):
            x = x * 48271 % 2147483647
            k = x % 997
            counts[k] = counts.get(k, 0) + 1
        runs.append(([seed, n], '%d\n%d' % (len(counts), sum(i*i for i in counts.values()))))
    trial('oracle', model, runs=runs)

    empty = program('return 0;')
    single = 'struct T{v:vec[i64]}'
    for key, src in [
        ('return_borrow', 'fn f(v:vec[i64])->vec[i64]{return v;}'),
        ('return_mut_borrow', 'fn f(v:mut vec[i64])->vec[i64]{return v;}'),
        ('return_map_borrow', 'fn f(m:mut map[str,str])->map[str,str]{return m;}'),
        ('field_borrow', single+'fn f(v:vec[i64])->T{return T(v);}'),
        ('field_mut_borrow', single+'fn f(v:mut vec[i64])->T{return T(v);}'),
        ('member_alias', pair + vec + loan + program(bind+'add(p.a,p.a);return 0;')),
        ('missing_element_shape', vec + 'fn f()->vec[bool]{return make(1);}'),
        ('wrong_kind', 'fn f()->vec[i64]{map m:i64,i64;return m;}'),
        ('wrong_key', 'fn f()->map[str,str]{map m:i64,str;return m;}'),
        ('wrong_element', 'fn f()->vec[i64]{vec v:bool;return v;}'),
        ('nominal_identity', 'struct X{n:i64}struct Y{n:i64}fn f()->vec[X]{vec v:Y;return v;}'),
        ('annotation', vec+program('let a:vec[bool]=make(1);return 0;')),
        ('map_annotation', table+program('let m:map[i64,i64]=tab(1);return 0;')),
        ('nested_vec', 'fn f()->vec[vec[i64]]{return 1;}'),
        ('view_element', 'fn f()->vec[[]u8]{return 1;}'),
        ('array_member_element', single+program('vec v:[T;2];return 0;')),
        ('recursive_owner', 'struct R{a:vec[R]}'),
        ('nested_record', 'struct Outer{v:vec[Inner]}struct Inner{m:map[str,i64]}'),
        ('array_of_owners', bag+program('let a=[bag();2];return 0;')),
        ('collection_of_owners', bag+program('map m:i64,Bag;return 0;')),
        ('owner_record_parameter', single+'fn f(s:T)->unit{}'),
        ('owner_record_copy', bag+program('let a=bag();let b=a;return 0;')),
        ('owner_record_rebind', bag+program('var a=bag();a=bag();return 0;')),
        ('member_rebind', single+vec+program('var x=T(make(1));x.v=make(2);return 0;')),
        ('member_copy', pair + vec + program(bind+'let v=p.a;return 0;')),
        ('bad_projection_result', bag+'fn f()->vec[i64]{let a=bag();return a.v;}'),
        ('copy_result', vec+program('let a=make(2);let b=a;return 0;')),
        ('rebind_result', vec+program('var a=make(2);a=make(1);return 0;')),
        ('move_twice', pair+program('vec v:i64;let x=Pair(v,v);return 0;')),
        ('after_move_in_constructor', 'struct H{v:vec[i64],n:i64}'+program('vec v:i64;let h=H(v,vec_len(v));return 0;')),
        ('outer_nonterminal_move', single+program('vec v:i64;if true{let box=T(v);}return 0;')),
        ('outer_loop_move', single+program('vec v:i64;for i in 0..3{let box=T(v);}return 0;')),
        ('offset', 'struct T{v:vec[i64] @offset(0)}'),
        ('offset_scalar', 'struct T{x:i64 @offset(8),v:vec[i64] @offset(0)}'),
        ('temporary_borrow', vec+program('return vec_len(make(1));')),
        ('borrow_mismatch', pair + vec + 'fn bad(v:vec[bool])->unit{}'+program(bind+'bad(p.a);return 0;')),
        ('loan_after_move', single+use+program('vec v:i64;let b=T(v);return count(v,v);')),
    ]:
        trial(key, src if 'fn main(' in src else src + empty, error='S334')
    for key, usage in [('len','_=vec_len(x);'), ('push','vec_push(x,1);'), ('read','_=x[0];'),
                       ('write','x[0]=1;'), ('clear','vec_clear(x);'), ('pop','_=vec_pop(x);')]:
        src = '// 결\n' + single + program('vec x:i64;let a=T(x);' + usage + 'return 0;')
        at = src.encode().rindex(b'x')
        trial('moved_'+key, src, error='S334', span=(at, at+1))
    for key, usage in [('len','_=map_len(x);'), ('lookup','_=map_get_or(x,1,0);'),
                       ('has','_=map_has(x,1);'), ('read','_=x[0];'), ('write','x[0]=1;')]:
        src = 'struct M{m:map[i64,i64]}' + program('map x:i64,i64;let a=M(x);' + usage + 'return 0;')
        trial('moved_map_'+key, src, error='S334')
    for key, usage in [('mutate','vec_push(p.a,1);'), ('index','p.a[0]=1;'), ('lend','add(p.a,p.b);')]:
        trial('immutable_'+key, pair+vec+loan+program('let p=Pair(make(1),make(2));'+usage+'return 0;'), error='S304')
    trial('bad_index', pair+vec+program(bind+'p.a[true]=1;return 0;'), error='S305')
    trial('bad_member', pair+vec+program(bind+'return p.bad[0];'), error='S329')
    trial('bad_key_type', 'struct T{m:map[bool,i64]}'+empty, error='S336')
    trial('bad_entry_result', 'fn main()->vec[i64]{vec x:i64;return x;}', error='S308')
    trial('incomplete_paths', 'fn f(x:bool)->vec[i64]{vec v:i64;if x{return v;}}'+empty, error='S309')
    trial('frame_budget', vec+program(''.join('let x%d=make(1);'%i for i in range(800))+'return vec_len(x0)+vec_len(x799);'), output='2')
    return cases


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=DEFAULT)
    parser.add_argument('--report', type=Path)
    opts = parser.parse_args()
    compiler = opts.compiler.resolve()
    with TemporaryDirectory(dir=ROOT / 'build', prefix='owner-returns-') as tmp:
        cases = suite(compiler, Path(tmp))
    report = dict(host=HOST, compiler=digest(compiler.read_bytes()), passed=len(cases),
                  negative=sum('noArtifact' in x for x in cases),
                  trap=sum(bool(run['trap']) for x in cases for run in x.get('runs', [])),
                  executions=sum(len(x.get('runs', [])) for x in cases))
    if opts.report:
        with opts.report.open('x', encoding='utf8') as f:
            json.dump(dict(report, cases=cases), f, indent=2)
            f.write('\n')
    print(json.dumps(report))


if __name__ == '__main__':
    main()
