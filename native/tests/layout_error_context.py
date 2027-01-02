"""Keep S330 byte-layout diagnostics separate from eight-byte value record slots."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix, dev_command, dev_success


def unique(pairs):
    obj = dict(pairs)
    assert len(obj) == len(pairs), pairs
    return obj


def test(work):
    path = work/'fields.gy'
    exe = work/('app'+suffix)
    calls = 0

    def cli(*args, status=1):
        nonlocal calls
        result = invoke(dev_command(cc, *args), work, status)
        calls += 1
        return json.loads(result.stdout, object_pairs_hook=unique)

    def reject(decl, cause, fix):
        left, token, right = ('// 결 🌱\r\nstruct '+decl+'\r\nfn main()->unit{}').split('`')
        a, b = len(left.encode()), len((left+token).encode())
        prefix = b'\xef\xbb\xbf'+f'//%gy1 1\r\n//% {a} {b} 5 70 81\r\n'.encode()
        raw = prefix+(left+token+right).encode()
        path.write_bytes(raw)
        error = cli('check', path, '--json')
        assert error['code'] == 'S330' and not error['ok'], error
        assert error['origin'] == dict(file=5, start=70, end=81), error
        assert error['offset'] == len(prefix)+a, error
        assert error['span'] == dict(start=len(prefix)+a, end=len(prefix)+b), error
        assert cause in error['message'] and fix in error['hint'], error
        if '@layout' in decl:
            for part in ('message', 'hint'):
                assert '120' not in error[part] and 'multiples of eight' not in error[part], error
        else:
            assert '@layout' not in error['message']+error['hint'], error
        assert cli('build', path, '-o', exe) == error
        assert not exe.exists() and path.read_bytes() == raw
        return error

    for kind, bad in [('u16', 129), ('u32', 130), ('i64', 132)]:
        reject(f'T @layout {{a:u8,b:{kind} @offset(`{bad}`)}}', 'aligned', 'multiple')
    reject('T @layout {a:i64,b:u32 @offset(`4`)}', 'overlap', 'previous field end')
    reject('T @layout {a:u8 @offset(8),b:u8 @offset(`1`)}', 'backwards', 'previous field end')
    for decl in ('T @layout {x:i64 @offset(`9223372036854775800`)}',
                 'T @layout {a:u8 @offset(9223372036854775806),`b`:u16}',
                 '`T` @layout {a:i64,b:u8 @offset(9223372036854775806)}'):
        reject(decl, 'signed i64', 'padding')
    reject('T @layout {x:u8 @offset(`-`1)}', 'annotation', '@offset(N)')
    for decl in ('T {a:i64 @offset(`3`)}', 'T {a:i64 @offset(`128`)}',
                 'T {a:i64 @offset(8),`b`:i64}'):
        reject(decl, 'value record', '0 to 120')

    # Each explicit byte offset exceeds the value record limit. Compare
    # the inspected metadata with what the generated program computes.
    path.write_bytes(b'struct T @layout {b:u8 @offset(129),w:u16 @offset(130),'
                     b'd:u32 @offset(132),q:i64 @offset(136)}\n'
                     b'fn main()->unit{print(offsetof(T,b));print(offsetof(T,w));'
                     b'print(offsetof(T,d));print(offsetof(T,q));print(sizeof(T));}')
    rec, = cli('inspect', path, '--json', status=0)['structs']
    offsets = [129, 130, 132, 136]
    assert [f['offsetBytes'] for f in rec['fields']] == offsets, rec
    assert rec['payloadBytes'] == 144 and rec['alignmentBytes'] == 8, rec
    assert cli('build', path, '-o', exe, status=0) == dev_success()
    assert list(map(int, invoke([exe], work).stdout.splitlines())) == offsets+[144]
    print(json.dumps(dict(passed=calls, host=host, executions=1)))


if __name__ == '__main__':
    with TemporaryDirectory(dir=root/'build', prefix='layout-context-') as directory:
        test(Path(directory))
