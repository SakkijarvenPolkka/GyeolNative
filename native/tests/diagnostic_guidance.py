"""Check actionable source errors through the native CLI and recheck a caller's repair."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix, win, dev_command, dev_success


def unique(pairs):
    obj = dict(pairs)
    assert len(obj) == len(pairs), pairs
    return obj


def main(work):
    calls = 0

    def cli(*args, status=1):
        nonlocal calls
        out = invoke(dev_command(cc, *args), work, status).stdout
        calls += 1
        return json.loads(out, object_pairs_hook=unique)

    def explained(info, code):
        assert not info['ok'] and info['code'] == code, info
        help_text = cli('explain', code, status=0)['message']
        assert info['message'] == help_text and help_text, info

    entry, lib = work/'entry.gy', work/'lib.gy'
    exe = work/('result'+suffix)
    entry.write_bytes(b'fn main(n:i64)->i64{return score(n);}')
    # The source map covers the function name only. Comments contain
    # multibyte scalars and decoy braces on either side of the real one.
    body = ('fn score(n:i64)->i64 {\r\n    if n>0 {return n;}\r\n'
            '    // 🌱 } 결\r\n} // }\r\n').encode()
    prefix = b'\xef\xbb\xbf//%gy1 1\r\n//% 3 8 7 101 109\r\n'
    raw = prefix+body
    lib.write_bytes(raw)
    info = cli('check-many', entry, lib, '--json')
    explained(info, 'S309')
    assert (info['fileIndex'], info['line'], info['column']) == (2, 3, 4), info
    assert info['origin'] == dict(file=7, start=101, end=109), info
    assert info['symbol'] == 'score' and info['expected'] == 'i64', info
    assert info['argIndex'] is None and 'actual' not in info, info
    at = raw.index(b'score')
    assert info['offset'] == at and info['span'] == dict(start=at, end=at+5), info
    insert = info['insertAt']
    assert insert == raw.index(b'} //') and 'return' in info['hint'], info
    assert cli('check-many', entry, lib, '--json', '--fix-suggestions')['diagnostics'] == [info]
    assert cli('build-many', '-o', exe, entry, lib) == info
    assert not exe.exists() and lib.read_bytes() == raw

    # Only the author can choose the value for the remaining path.
    lib.write_bytes(raw[:insert]+b'return -n;'+raw[insert:])
    assert cli('check-many', entry, lib, '--json', status=0) == dev_success()
    assert cli('build-many', '-o', exe, entry, lib, status=0) == dev_success()
    for n in (-7, 0, 9):
        assert int(invoke([exe, str(n)], work).stdout) == abs(n)

    # Export validation requires an exported function. A separate ordinary
    # function with a missing return must still reject all output formats.
    entry.write_bytes(b'fn main()->i64{}\n'
                      b'@spec {range0:0 1000000 proof:poly result:x0}\n'
                      b'fn ident(x:i64)->i64{return x;}')
    missing = cli('check', entry, '--json')
    assert missing['code'] == 'S309' and missing['symbol'] == 'main', missing
    unexpected = work/'unexpected'
    for target in ('windows-x64', 'linux-x64'):
        assert cli('check', '--export', entry, '--json', '--target', target) == missing
        for op in ('object', 'header', 'proof'):
            assert cli(op, entry, '-o', unexpected, '--target', target) == missing
            assert not unexpected.exists()

    for ty in ('bool', 'str', 'f64', 'Result', '[i64;2]', 'Pair', '[Pair;2]', '*u16'):
        prefix = '@unsafe ' if ty.startswith('*') else ''
        src = ('struct Pair{x:i64,y:i64}fn main()->unit{}'+prefix+'fn read()->'+ty+'{}').encode()
        entry.write_bytes(src)
        error = cli('check', entry, '--json')
        assert error['code'] == 'S309' and error['expected'] == ty, error
        assert error['symbol'] == 'read' and error['insertAt'] == len(src)-1, error

    # Independent failures must not inherit each other's typed details.
    src = (b'fn main()->i64{}fn bad()->i64{return false;}'
           b'fn next()->bool{}fn stop()->unit{break;}')
    entry.write_bytes(src)
    errors = cli('check', entry, '--json', '--fix-suggestions')['diagnostics']
    assert [e['code'] for e in errors] == ['S309', 'S305', 'S309', 'S314'], errors
    assert [e.get('expected') for e in errors] == ['i64', 'i64', 'bool', None], errors
    assert [e.get('actual') for e in errors] == [None, 'bool', None, None], errors
    assert [e.get('insertAt') for e in errors] == [src.index(b'}'), None, src.index(b'}fn stop'), None]
    assert cli('check', entry) == errors[0]
    if win:
        assert cli('run', entry) == errors[0]

    for body, code, token, advice in (
        ('let x=🌱;', 'S101', '🌱', 'ASCII'),
        ('let x:unknown=1;', 'S202', 'unknown', 'i64'),
        ('let x=1;x=2;', 'S304', 'x', 'var'),
        ('return;print(1);', 'S310', 'print', 'reachable'),
        ('var a=[1];a[0];', 'S312', ';', '='),
        ('break;', 'S314', 'break', 'loop'),
        ('continue;', 'S315', 'continue', 'while'),
        ('return 1;', 'S317', '1', 'unit'),
        ('let x=print(1);', 'S317', 'print', 'statement'),
        ('let x=write("x");', 'S317', 'write', 'statement'),
        ('byte_len("ok");', 'S317', 'byte_len', 'discard'),
        ('bytes(4);', 'S317', 'bytes', 'discard'),
        ('let b=bytes(2);let r:[]u8=b;r[0]=1;', 'S304', 'r', 'slice'),
        ('let x=1\nprint(x);', 'S201', 'print', 'semicolon'),
    ):
        raw = ('\ufefffn main()->unit{print("결 🌱");'+body+'}').encode()
        entry.write_bytes(raw)
        error = cli('check', entry, '--json')
        explained(error, code)
        start, end = error['span']['start'], error['span']['end']
        assert raw[start:end] == token.encode() and error['offset'] == start, error
        lines = raw[3:start].split(b'\n')  # Ignore only the initial BOM for the column.
        assert (error['line'], error['column']) == (len(lines), len(lines[-1])+1), error
        assert advice in error['hint'] and 'insertAt' not in error, error

    # Retain the distinct explanations for read-only declarations.
    for source, word in (
        ('const N=7;fn main()->unit{N=8;}', 'constant'),
        ('const T=['+'1,'*2048+'0];fn main()->unit{var v=T;}', 'table'),
    ):
        entry.write_bytes(source.encode())
        error = cli('check', entry, '--json')
        assert error['code'] == 'S304' and word in error['hint'], error

    # Unresolved calls never acquire statement/value diagnostics.
    entry.write_bytes(b'fn main()->unit{let x=not_a_function(1);}')
    unknown = cli('check', entry, '--json')
    explained(unknown, 'S306')
    assert unknown['symbol'] == 'not_a_function' and 'suggestions' in unknown, unknown

    entry.write_bytes(b'fn main()->i64{return;}')
    bare = cli('check', entry, '--json')
    explained(bare, 'S317')
    assert 'expression' in bare['hint'] and 'insertAt' not in bare, bare
    print(json.dumps(dict(host=host, passed=calls, repairedExecutions=3)))


if __name__ == '__main__':
    with TemporaryDirectory(dir=root/'build', prefix='diagnostic-guidance-') as temp:
        main(Path(temp))
