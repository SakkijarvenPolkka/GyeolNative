"""Exercise hosted partial slices through the public compiler and native images."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root
from exports import validate_elf
from coff import validate_coff

checks = 0

def check(ok, detail):
    global checks
    if not ok:
        raise AssertionError(detail)
    checks += 1

with TemporaryDirectory(dir=root/'build', prefix='partial-slices-') as tmp:
    work = Path(tmp)
    compile_one = ModuleBuilder(work, check)

    def run(src, expected):
        out = invoke([compile_one(src)], work).stdout.splitlines()
        check(out == [str(x).encode() for x in expected], (src, out))

    sample = (root/'examples/partial_slices.gy').read_text('utf8')
    verbs = ('check','build','object','header','proof')
    reference = None
    for target in ('linux-x64', 'windows-x64'):
        artifacts = {v: compile_one(sample, v, target=target) for v in verbs}
        proof, obj = artifacts['proof'], artifacts['object']
        header = artifacts['header'].decode('ascii')
        entry, = proof['exports']
        if target == 'linux-x64':
            validate_elf(obj, proof, results={'combine':1024})
            reference = proof
        else:
            validate_coff(obj, proof, header, reference)
        check(' combine(' in header and ' record(' not in header, header)
        leaf = bytes.fromhex(entry['hex'])
        image = artifacts['build']
        check(image.read_bytes().count(leaf) == 1, target)
        if target == host:
            check(invoke([image], work).stdout.strip() == b'42', target)
        for verb in verbs:
            invalid = sample.replace('var results=', 'let results=')
            bad = compile_one(invalid, verb, 'S305', target)
            check((bad['expected'],bad['actual']) == ('[]mut i64','[]i64'), bad)
            wrong = sample.replace('return a+b;', 'return a-b;')
            failure = compile_one(wrong, verb, 'S324', target)['contractFailure']
            check((failure['inputs'],failure['expected'],failure['actual']) == ([0,1],1,-1), failure)
            compile_one(sample.replace('max_bytes: 32','max_bytes: 1'), verb, 'S324', target)
    run(sample.replace('packet[1..][..3]', 'packet[..3]'), [0])

    # Independent oracle for every pair of endpoints in and around a 4-element parent.
    for init in ('var a=[7,11,13,17];', 'let a=bytes(4);a[0]=7;a[1]=11;a[2]=13;a[3]=17;'):
        src = ('// 결\nfn main(lo:i64,hi:i64)->unit{'+init+
               'let s=a[lo..hi];print(array_len(s));for i in 0..array_len(s){print(s[i]);}}')
        exe = compile_one(src)
        points = [-2**63, -1, 0, 1, 2, 3, 4, 5, 2**63-1]
        for lo in points:
            for hi in points:
                valid = 0 <= lo <= hi <= 4
                proc = invoke([exe,str(lo),str(hi)], work, 0 if valid else 2)
                if valid:
                    expected = [hi-lo]+[7,11,13,17][lo:hi]
                    check(list(map(int,proc.stdout.splitlines())) == expected, (src,lo,hi))
                else:
                    check(not proc.stdout and proc.stderr.startswith(b'R007 '), (src,lo,hi,proc))
        run('fn main()->unit{'+init+'''
            print(a[..1][0]);print(a[3..][0]);print(array_len(a[..]));
            print(array_len(a[..0]));print(array_len(a[4..]));
            let b=a[1..][..2];b[1]=31;print(a[2]);a[1]=27;print(b[0]);
        }''', [7,17,4,0,0,31,27])
        for line in ('let v=a[1..3][0..3];','let v=a[2..2];v[0]=8;',
                     'let v=a[1..2];v[1]=8;', 'print(a[1..3][-1]);','print(a[4..][0]);'):
            bad = 'fn main()->unit{'+init+line+'}'
            trap = invoke([compile_one(bad)], work, 2)
            check(trap.stderr.startswith(b'R007 ') and not trap.stdout, bad)
        # Exact original location for both the byte service and the fixed array guard.
        bad = '// 결\nfn main()->unit{'+init+'let s=a[2..1];}'
        off = bad.encode().index(b'[2..1]')
        mapped = f'//%gy1 1\n//% {off} {off+1} 12 33 42\n'+bad
        check(invoke([compile_one(mapped)],work,2).stderr.startswith(b'R007 1012:33:42 '), bad)
    run('fn main()->unit{print(array_len([][..]));print(array_len(bytes(0)[..]));}', [0,0])
    run('''fn edge(n:i64)->i64{print(n);return n;}
        fn main()->i64{var a=[10,20,30,40];return a[edge(1)..edge(3)][edge(1)];}''', [1,3,1,30])
    run('''fn touch(v:[]mut i64)->i64{v[1]=9;return 0;}
        fn first(a:[i64;2],k:i64)->i64{return a[1];}
        fn change(a:[i64;2],v:[]mut i64)->i64{v[1]=42;return a[1];}
        fn main()->unit{var a=[1,2];print(first(a,touch(a[..])));
            let v=a[..];print(change(a,v));print(a[1]);}''', [2,9,42])
    run('''fn set(v:[]mut str)->unit{v[0]=str_concat("ke","pt");}
        fn main()->unit{var a=["",""];for i in 0..8{let s=a[1..];set(s);}
            print(str_concat("ot","her"));print(a[1]);
            var b=[false,true];let flags=b[..];flags[0]=true;print(b[0]);
            var f=[0.0,1.5];let s=f[1..];s[0]=s[0]+1.5;print(trunc_i64(f[1]));}''',
        ['other','kept','true',3])
    for sub in ('a[..]', 'byte_slice(a,0,4)'):
        # The next expression may read a named root. It must never reclaim it.
        run('fn main()->i64{let a=bytes(4);a[0]=8;let v='+sub+
            ';print(a[0]);let b=bytes(4);b[0]=17;return v[0];}', [8,8])
    for bad, code in [
        ('let a=[1];let v=a[..];v[0]=2;', 'S304'),
        ('var a=[1];let v:[]i64=a[..];let w:[]mut i64=v[..];', 'S305'),
        ('let a:[]u8=bytes(4);let v=a[1..];v[0]=8;', 'S304'),
        ('let a:[]u8=bytes(4);let v:[]mut u8=a[..];', 'S305'),
        ('let v:[]i64=bytes(4)[..];', 'S305'),
        ('var a=[1];let v=a[false..1];', 'S305'),
        ('var a=[1];let v=a[0..true];', 'S305'),
        ('var a=[1];var v=a[..];v=a[..];', 'S304'),
        ('let a=[1];vec v:[]i64;', 'S334'),
    ]:
        compile_one('fn main()->unit{'+bad+'}', 'build', code)
    compile_one('fn bad(a:[i64;1])->[]i64{return a[..];}fn main()->unit{}', 'build', 'S334')
    compile_one('fn main()->unit{let a=[1];let v=a[..];}', 'build', 'S362','bare-x64')
    # Both array roots and their frame descriptors count towards the 4480-word limit.
    full = 'fn main()->i64{var a=[1;2048];let b=[2;2048];let c=[3;190];let v=a[1..2];return v[0];}'
    diag = compile_one(full,'build','S410')
    check(diag['offset']==full.index('[1..2]'),diag)
    run(full.replace('3;190','3;189'), [1])
    for value in ('-1','256'):
        trap = invoke([compile_one('fn main()->unit{let v=bytes(2)[1..];v[0]='+value+';}')], work, 2)
        check(trap.stderr.startswith(b'R007 '), trap)

    # A read of a length consumes the descriptor immediately. It must not
    # take a full value snapshot at every closing parenthesis.
    large = '''fn main()->i64{var a=[1;2048];let v=a[1..];
        return array_len(a)+array_len(a)+array_len(v);}'''
    run(large, [6143])
    stats = json.loads(invoke([cc,'inspect',work/'unit.gy','--symbols'],work).stdout)
    machine = stats['functions'][0]['machine']
    check(machine['reservedWords'] == 2049+2, machine)
    run('fn main()->i64{var a=[1;2];let v=((a))[1..];v[0]=42;return a[1];}', [42])
    compile_one('fn main()->unit{let a=[1;2];let v=((a))[..];v[0]=42;}', 'build', 'S304')
    compile_one('const A=[1,2];fn main()->unit{let v=(A)[..];v[0]=42;}', 'build', 'S304')
    compile_one('const B:[]u8=[1,2];fn main()->unit{let v=B[1..];v[0]=42;}', 'build', 'S304')
    compile_one('fn f(a:[i64;2])->unit{let v=(a)[..];v[1]=8;}fn main()->unit{}', 'build', 'S304')
    run('''fn change(v:[]mut i64)->i64{v[0]=0;return 1;}
        fn main()->unit{
            var a=[1,2];print(array_find((a),change(a[..])));
            a[0]=1;a=array_replace(a,1,change(a[..])+41);print(a[0]+a[1]);
        }''', [0,43])
    run('''fn main()->i64{let a=bytes(4);a[0]=42;
        for i in 0..100{let v=a[0..][..1];let b=bytes(5000);b[0]=17;assert(v[0]==42);}
        return a[0];}''', [42])
    # An independent inner bound must be checked even where the same
    # endpoint would fit in the original allocation.
    nested = 0
    for init in ('var a=[5,8,13,21];','let a=bytes(4);a[0]=5;a[1]=8;a[2]=13;a[3]=21;'):
        exe = compile_one('fn main(i:i64,j:i64,k:i64,l:i64)->unit{'+init+
                          'let v=a[i..j][k..l];for x in 0..array_len(v){print(v[x]);}}')
        for i in range(5):
            for j in range(i,5):
                parent = [5,8,13,21][i:j]
                for k,l in ((0,len(parent)),(len(parent),len(parent)),(0,len(parent)+1),
                            (1,0),(-1,0),(1,2)):
                    valid = 0 <= k <= l <= len(parent)
                    p = invoke([exe,*map(str,(i,j,k,l))], work, 0 if valid else 2)
                    if valid:
                        check(list(map(int,p.stdout.splitlines())) == parent[k:l], (i,j,k,l,p))
                    else:
                        check(not p.stdout and p.stderr.startswith(b'R007 '), (i,j,k,l,p))
                    nested += 1
print(json.dumps(dict(host=host, passed=checks, endpointPairs=162, nestedRanges=nested)))
