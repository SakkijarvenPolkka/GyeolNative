"""Check nested bounds, read-only reborrows and array value snapshots on host images."""
from collections import Counter
from itertools import product
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root

checks = 0
ranges = Counter()

def check(ok, detail):
    global checks
    if not ok:
        raise AssertionError(detail)
    checks += 1

def mapped(src):
    # Distinguish failure at the first dynamic range from a bad reborrow.
    first = src.encode().index(b'[i..j]')
    second = src.encode().index(b'[k..l]')
    return (f'//%gy1 2\n//% {first} {first+1} 51 20 21\n'
            f'//% {second} {second+1} 51 30 31\n'+src)

def token(src, info):
    span = info['span']
    return src.encode()[span['start']:span['end']].decode()

points = (-2**63, -1, 0, 1, 2, 3, 4, 2**63-1)
endpoints = tuple(product(points, repeat=2))
targets = ('linux-x64', 'windows-x64')
verbs = ('check', 'build', 'object', 'header', 'proof')
contract = (root/'examples/partial_slices.gy').read_text('utf8').split('fn record')[0]
cases = (
    ('i64', 'var a=[5,8,13,21,34];', ['5','8','13','21','34'], '42'),
    ('bool', 'var a=[false,true,false,true,false];', ['false','true','false','true','false'], 'true'),
    ('str', 'var a=["가","나","다","라","마"];', list('가나다라마'), '"결"'),
    ('f64', 'var a=[0.5,1.5,2.5,3.5,4.5];', ['1','3','5','7','9'], '21.0'),
    ('u8', 'let a=bytes(5);a[0]=0;a[1]=1;a[2]=128;a[3]=255;a[4]=7;',
     ['0','1','128','255','7'], '42'),
)

with TemporaryDirectory(dir=root/'build', prefix='slice-boundaries-') as tmp:
    work = Path(tmp)
    compile_one = ModuleBuilder(work, check)
    for ty, init, values, literal in cases:
        read = 'trunc_i64(2.0*w[t])' if ty=='f64' else 'w[t]'
        src = ('// 결\nfn main(i:i64,j:i64,k:i64,l:i64)->unit{'+init+
               f'let r:[]{ty}=a[1..4][i..j];let w=r[k..l][..];'
               'print(array_len(w));for t in 0..array_len(w){print('+read+');}}')
        exe = compile_one(mapped(src))
        for i,j in endpoints:
            outer = 0 <= i <= j <= 3
            for k,l in (endpoints if outer else ((0,0),)):
                # Python truncates out-of-range slices. Check validity first.
                valid = outer and 0 <= k <= l <= j-i
                args = ty,i,j,k,l
                proc = invoke([exe,*map(str,args[1:])], work, 0 if valid else 2)
                if valid:
                    expected = values[1:4][i:j][k:l]
                    check(proc.stdout.decode().splitlines() == [str(len(expected)),*expected], args)
                    ranges['nonempty' if expected else 'empty'] += 1
                else:
                    location = b'30:31' if outer else b'20:21'
                    check(not proc.stdout and proc.stderr.startswith(b'R007 1051:'+location+b' '),
                          (args,proc))
                    ranges['invalidInner' if outer else 'invalidOuter'] += 1

        # Rebinding the descriptor with var cannot restore write permission.
        touch = f'fn touch(v:[]mut {ty})->unit{{v[0]={literal};}}'
        prefix = contract+touch+'\n// 결\nfn main()->unit{'+init
        # The caller may pass a writable slice to a reader. Inside the reader
        # every nested view, including a zero-length suffix, is read-only.
        reader = f'fn length(r:[]{ty})->i64{{return array_len((r)[..][0..]);}}'
        valid = reader+'fn main()->unit{'+init+'print(length(a[5..]));print(length(a[2..4]));}'
        check(invoke([compile_one(valid)],work).stdout.splitlines()==[b'0',b'2'], valid)
        children = ['(r)[..][..0]']
        if ty=='u8':
            children.append('byte_slice(r[..],0,0)[..]')
        for child in children:
            bad = (touch+f'fn reader(r:[]{ty})->unit{{touch('+child+');}'
                   'fn main()->unit{'+init+'reader(a[5..]);}')
            info = compile_one(bad, 'build', 'S305')
            check((info['expected'],info['actual'],info['argIndex'],token(bad, info))==
                  ('[]mut '+ty,'[]'+ty,1,child), info)
        for bounds in ('2..2', '1..4'):
            head = prefix+f'let r:[]{ty}=a[{bounds}];var nested=(r)[..][0..];'
            store = head+'nested[0]='+literal+';}'
            info = compile_one(store, 'build', 'S304')
            check(token(store, info)=='nested', info)
            cast = head+f'let upgrade:[]mut {ty}=(nested)[..];}}'
            info = compile_one(cast, 'check', 'S305')
            check((info['expected'], info['actual'], token(cast, info)) ==
                  ('[]mut '+ty, '[]'+ty, '(nested)[..]'), info)
            passed = head+'touch((nested)[..]);}'
            for target,verb in product(targets,verbs):
                info = compile_one(passed, verb, 'S305', target)
                check((info['expected'], info['actual'], token(passed, info)) ==
                      ('[]mut '+ty, '[]'+ty, '(nested)[..]'), info)

        for annotation in ('', ':[]'+ty):
            bad = prefix+'let z'+annotation+'=a[..];let x=z[1..][..][0][0];}'
            info = compile_one(bad, 'check', 'S305')
            actual = 'i64' if ty=='u8' else ty
            check(info['actual']==actual and info['offset']==bad.encode().rindex(b'[')
                  and token(bad, info)=='[', info)
        for statement in ('w[0]='+literal+';', 'w[0]=w[0];', 'let x=w[0];'):
            src = prefix+'let w=a[5..][..0][..];'+statement+'}'
            trap = invoke([compile_one(src)], work, 2)
            check(not trap.stdout and trap.stderr.startswith(b'R007 '), (src,trap))

    # A skipped read cannot establish bounds for the store.
    for rhs in ('false&&v[0]', 'true||v[0]'):
        src = 'fn main()->unit{var a=[true;0];let v=a[..][..];v[0]='+rhs+';}'
        trap = invoke([compile_one(src)], work, 2)
        check(not trap.stdout and trap.stderr.startswith(b'R007 '), (src,trap))

    # A final false loop condition can publish text to the parent via a view.
    publish = '''fn set(v:[]mut str)->bool{v[0]=str_concat("유","지");return false;}
        fn main()->unit{
            var a=["가","나","다"];let r:[]str=a[1..2];
            while set(a[1..][..1]){}
            print(str_concat("다","음"));print(r[0]);print(a[1]);
        }'''
    check(invoke([compile_one(publish)],work).stdout.decode().splitlines()==['다음','유지','유지'],
          publish)

    # The first argument is read before flip. Reusing a instead of its
    # frozen value would return 50. Copying twice would exceed the budget.
    full = '''fn flip(dst:[]mut i64)->i64{dst[0]=9;return 41;}
        fn main()->i64{
            var a=[1;2048];
            let whole=a[..];
            let tail=whole[2048..];
            let extra=[0;188];
            a=array_replace(a,2047,flip(whole));
            return whole[2047]+a[0]+array_len(tail)+extra[0];
        }'''
    readonly = full.replace('let whole=', 'let whole:[]i64=').replace('flip(whole)', '41')
    for src in (full, readonly):
        check(invoke([compile_one(src)],work).stdout.strip()==b'42', src)
        symbols = json.loads(invoke([cc,'inspect',work/'unit.gy','--symbols'],work).stdout)
        main, = (f for f in symbols['functions'] if f['name']=='main')
        machine = main['machine']
        check(machine['reservedWords']==4480 and machine['frameLimit']>4480, machine)
        wide = src.replace('[0;188]', '[0;189]')
        check(invoke([compile_one(wide)],work).stdout.strip()==b'42', wide)
        for target,verb in product(targets,verbs):
            compile_one(contract+wide, verb, None, target)

print(json.dumps(dict(host=host, passed=checks, ranges=ranges)))
