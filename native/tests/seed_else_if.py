"""Exercise else if in compiler inputs through the native bootstrap subset."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, copy_compiler, host, invoke, root, suffix, dev_success

passed = 0


def check(ok, detail):
    global passed
    if not ok:
        raise AssertionError(detail)
    passed += 1


def rebuild(tool, name, verb='rebuild-seed', reject=None):
    out = work/(name+suffix)
    row = json.loads(invoke([tool, verb, '-o', out], work, int(bool(reject)), timeout=120).stdout)
    if reject:
        check(row['code'] == reject and not out.exists(), row)
        return row
    check(row == {'ok': True} and out.is_file(), (name, row))
    return out


with TemporaryDirectory(dir=root/'build', prefix='seed-else-if-') as tmp:
    work = Path(tmp)
    copy_compiler(work)
    manifest = 'seed/sources.txt'
    for name in [manifest, *(root/manifest).read_text('ascii').splitlines()]:
        path = work/name
        if not path.exists():
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes((root/name).read_bytes())
    first = rebuild(cc, 'first')
    seed = rebuild(first, 'small')

    # Both scanners call digit. Use overlapping, ordered ASCII ranges so a
    # later test running after a match would reclassify digits as non-digits.
    # The same name in each arm also requires block-local bindings.
    shared = work/'src/source.gy'
    original = shared.read_bytes()
    begin = original.index(b'fn digit(')
    end = original.index(b'\n}', begin)+2
    arms = []
    for i in range(128):
        value = 'true' if chr(i).isdigit() else 'false'
        arms.append(f'if c <= {i} {{let v:bool={value}; yes=v;}}')
    # The outer conditional must return on every path. The inner chain
    # has no final else and must fall through to the return below it.
    body = ('fn digit(c:i64)->bool{\n'
            'if c<0{return false;} else if c>=128{return false;} else {\n'
            'var yes:bool=false;\n'+' else // ASCII\n'.join(arms)+'\nreturn yes;}}')
    shared.write_bytes(original[:begin]+body.encode()+original[end:])
    changed = rebuild(seed, 'changed')
    check(changed.read_bytes() != seed.read_bytes(), 'changed scanner ignored')
    repeat = rebuild(changed, 'repeat')
    check(changed.read_bytes() == repeat.read_bytes(), 'changed seed drift')
    stack = rebuild(changed, 'stack', 'rebuild')
    optimized = rebuild(stack, 'optimized', 'rebuild')
    reference = rebuild(cc, 'reference', 'rebuild')
    check(optimized.read_bytes() == reference.read_bytes(), 'compiler drift')

    app = work/'caller.gy'
    app.write_bytes(b'fn main(n:i64)->i64{if n<0{return 12345;}else if n==0{return 67890;}else{return n;}}')
    out = work/('caller'+suffix)
    for args in (['check', app, '--json'], ['build', app, '-o', out]):
        row = json.loads(invoke([changed, 'dev', *args], work, 1).stdout)
        check(row['code'] == 'S507' and not out.exists(), row)
        check(json.loads(invoke([stack, 'dev', *args], work).stdout) == dev_success(), args)
    for n, want in [(-1, 12345), (0, 67890), (19, 19)]:
        check(invoke([out, str(n)], work).stdout.splitlines() == [str(want).encode()], n)

    # The seed limits actual nesting, not the number of alternatives.
    # Include the function's own block. The innermost operand has depth 89.
    at_limit = 'fn probe()->i64{'+'if true{'*47+'return '+'('*89+'0'+')'*89+';'+'}'*47+'return 1;}'
    shared.write_bytes(original+b'\n'+at_limit.encode()+b'\n')
    rebuild(seed, 'nesting-limit')

    # A marker selects the exact bad token even when a name is repeated.
    for code, marked in [
        ('S305', 'fn probe()->i64{if true{return 1;}else if |3+4|{return 2;}else{return 3;}}'),
        ('S303', 'fn probe()->i64{if false{let x:i64=2;}else if true{return |x|;}return 0;}'),
        ('S309', 'fn |probe|()->i64{if true{}else if true{return 2;}else{return 3;}}'),
        ('S309', 'fn |probe|()->i64{if true{return 1;}else if true{return 2;}}'),
        ('S201', 'fn probe()->i64{if true{return 1;}else |return| 2;}'),
        ('S404', 'fn probe()->i64{return '+'('*90+'|0|'+')'*90+';}'),
        ('S404', 'fn probe()->i64{if true{}else if false{'+'if true{'*46+'if true|{|'+'}'*48+'return 0;}'),
    ]:
        before, token, after = marked.split('|')
        prefix = original + ('\n'+before).encode()
        shared.write_bytes(prefix+token.encode()+after.encode()+b'\n')
        row = rebuild(seed, 'bad', reject=code)
        if code == 'S404':
            check('nesting' in row['message'].lower() and 'parameter' not in row['message'].lower(), row)
        check(row['span'] == {'start': len(prefix), 'end': len(prefix)+len(token.encode())}, row)

print(json.dumps(dict(host=host, passed=passed)))
