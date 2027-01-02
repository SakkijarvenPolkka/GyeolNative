"""Name resolution in ordinary code, scalar contracts and C export profiles."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json, sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix


def main(work):
    calls = 0

    def cli(*args, error=None):
        nonlocal calls
        calls += 1
        result = json.loads(invoke([cc, 'dev', *args], work, int(bool(error))).stdout)
        if error:
            assert not result['ok'] and result['code'] == error, (args, result)
        else:
            assert result['ok'], result
        return result

    def source(name, text):
        path = work/(name+'.gy')
        path.write_bytes(text.encode())
        return path

    def program(path, expected):
        cli('check', path, '--json')
        exe = path.with_suffix(suffix)
        cli('build', path, '-o', exe)
        assert invoke([exe], work).stdout.splitlines() == [str(expected).encode()], path
        return exe.read_bytes()

    def reject(path, name, code, target, *, app=False):
        # The first occurrence may be the declaration, a formula, or a comment.
        # The span belongs on the exact rejected token in the UTF-8 source.
        data = path.read_bytes()
        start = (data.index(b'fn '+name.encode()+b'(')+3 if code == 'S351'
                 else data.index(b'return '+name.encode()+b'(')+7)
        out = work/('should-not-exist.exe' if target == 'windows-x64' else 'should-not-exist.elf')
        commands = [['check', '--export', path, '--json']]
        commands.extend([verb, path, '-o', out] for verb in ('object', 'header', 'proof'))
        if app:
            commands += [['check', path, '--json'], ['build', path, '-o', out]]
        for args in commands:
            result = cli(*args, '--target', target, error=code)
            assert not out.exists(), args
            assert result['span'] == {'start': start, 'end': start+len(name)}, result
            yield result

    def exported(path, target, names, image):
        cli('check', '--export', path, '--json', '--target', target)
        paths = {}
        for verb in ('object', 'header', 'proof'):
            out = work/(path.stem+'-'+target+'-'+verb)
            cli(verb, path, '-o', out, '--target', target)
            paths[verb] = out.read_bytes()
        rows = json.loads(paths['proof'])['exports']
        assert [r['symbol'] for r in rows] == names, rows
        for row in rows:
            assert b' '+row['symbol'].encode()+b'(' in paths['header']
            instructions = bytes.fromhex(row['hex'])
            offset = row['offset']
            assert paths['object'][offset:offset+len(instructions)] == instructions
            assert instructions in image

    targets = ('windows-x64', 'linux-x64')
    # Variables and parameters are values. Calls still resolve in the call namespace.
    span = source('values', '''
@spec {range0:0 9 range1:0 9 result:sub(max(x0,x1),min(x0,x1))}
fn width(min:i64,max:i64)->i64 {return max(min,max)-min(min,max);}
fn main()->i64 {let min=9;let max=4;return width(min,max);}
''')
    image = program(span, 5)
    for target in targets:
        exported(span, target, ['width'], image)

    # A user function wins over an intrinsic, including a forward declaration.
    ordinary = source('ordinary', 'fn main()->i64{return min(4,9)+max(4,9);}'
                      'fn min(a:i64,b:i64)->i64{return a+b;}'
                      'fn max(a:i64,b:i64)->i64{return a*b;}')
    program(ordinary, 49)
    bad = source('arity', 'fn max(x:i64)->i64{return x;}fn main()->i64{return max(4,9);}')
    error = cli('check', bad, '--json', error='S307')
    assert (error['symbol'], error['expected'], error['actual']) == ('max', 1, 2), error

    # Qualified helpers belong to their module. The formula and unqualified
    # call in this unit still use the intrinsic.
    library = source('library', 'module math;fn min(a:i64,b:i64)->i64{return a*b;}')
    unit = source('unit', 'import math;@spec {range0:0 3 result:min(x0,2)}'
                  'fn clip(x:i64)->i64{return min(x,2);}'
                  'fn main()->i64{return math.min(2,3)+clip(3);}')
    cli('check-many', unit, library, '--json')
    app = work/('qualified'+suffix)
    cli('build-many', '-o', app, unit, library)
    assert invoke([app], work).stdout.splitlines() == [b'8']

    for name in ('min', 'max'):
        helper = f'fn {name}(a:i64,b:i64)->i64{{return a+b;}}'
        clip = (f'@spec {{range0:0 3 result:{name}(x0,2)}}'
                f'fn clip(x:i64)->i64{{return {name}(x,2);}}')
        mismatch = source('shadow-'+name, '// \uacb0\n'+(helper+clip if name == 'min' else clip+helper)
                          +'fn main()->i64{return clip(3);}')
        for target in targets:
            for info in reject(mismatch, name, 'S350', target, app=True):
                assert 'built-in' in info['hint'] and 'Rename' in info['hint'], info

        ctor = source('ctor-'+name, f'struct {name} {{a:i64,b:i64}}'+clip)
        err = cli('check', ctor, '--json', error='S350')
        assert 'constructor' in err['hint'], err
        unknown = source('unknown-'+name, clip.replace('return '+name, 'return not_declared'))
        err = cli('check', unknown, '--json', error='S350')
        assert 'hides' not in err['hint'], err

        # The SDK can replace calls with macros even if windows.h comes last.
        # A Windows application and a System V export keep the original name.
        contract = '@spec {range0:0 3 range1:0 3 result:add(x0,x1)}'
        public = source('public-'+name, '// \uacb0\n'+contract+helper+
                        f'fn main()->i64{{return {name}(2,3);}}')
        image = program(public, 5)
        exported(public, 'linux-x64', [name], image)
        for info in reject(public, name, 'S351', 'windows-x64'):
            assert 'Windows' in info['hint'] and 'macro' in info['hint'], info

    # Exact matches only, including names sharing a prefix with a standard type.
    def identity(name):
        return '@spec {range0:0 3 result:x0}fn '+name+'(x:i64)->i64{return x;}\n'

    names = ['mi', 'minimum', 'maximum', 'Max', 'max_value', 'uintptr_total', 'INT64_MINIMUM']
    similar = source('similar', ''.join(map(identity, names))+'fn main()->i64{return Max(2);}')
    image = program(similar, 2)
    for target in targets:
        exported(similar, target, names, image)
        for name in ('auto', 'uintptr_t', 'int_fast16_t', 'max_align_t', 'INT64_MIN', 'SIZE_MAX', 'UINT8_C', 'offsetof'):
            reserved = source(target+'-'+name, identity(name)+'fn main()->i64{return '+name+'(2);}')
            program(reserved, 2)
            assert all(info.get('hint') for info in reject(reserved, name, 'S351', target))
    print(json.dumps(dict(host=host, passed=calls)))


if __name__ == '__main__':
    with TemporaryDirectory(dir=root/'build', prefix='identifier-collisions-') as folder:
        main(Path(folder))
