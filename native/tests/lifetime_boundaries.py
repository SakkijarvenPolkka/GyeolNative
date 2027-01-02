"""Independent block limits, mapped spans and checked array regression cases."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix, dev_success


def check_cases(work, compiler):
    unit, entry = work/'scope.gy', work/'main.gy'
    out = work/('unexpected'+suffix)
    counts = dict(passed=0, noArtifact=0, values=0, traps=0)

    def cli(*args, status=1):
        return json.loads(invoke([compiler, 'dev', *args], work, status).stdout)

    def refused(first, *args):
        assert cli(*args) == first and not out.exists(), (first, args)
        counts['noArtifact'] += 1

    # The function's own block counts toward the documented 48. At the
    # first rejected opening brace the inner declaration has not run.
    for depth in (47, 48, 49):
        raw = (b'fn main()->i64{' + b'if true{'*(depth-1) + b'let inner=[42];'
               + b'}'*(depth-1) + b'return inner[0];}')
        unit.write_bytes(raw)
        first = cli('check', unit, '--json')
        if depth <= 48:
            pos = raw.rindex(b'inner')
            assert first['code'] == 'S303' and 'out of scope' in first['hint'], first
            assert first['span'] == dict(start=pos, end=pos+5), first
        else:
            pos = raw.rindex(b'{')
            assert first['code'] == 'S402' and first['span'] == dict(start=pos, end=pos+1), first
            assert 'out of scope' not in first.get('hint', ''), first
        refused(first, 'build', unit, '-o', out)
        counts['passed'] += 1

    # Alternate expired names with undeclared names across the recovery
    # limit. Compute offsets while assembling the input, independently of
    # the compiler's lexer. Each diagnostic must describe only this statement.
    for total in (15, 16, 17):
        raw = bytearray(b'fn main()->unit{if true{let values=[42];}')
        expected = []
        for i in range(total):
            token = b'absent' if i%2 else b'values'
            raw.extend(('\r\nlet a%d=' % i).encode())
            expected.append((len(raw), token))
            raw.extend(token+b'[0];')
        raw.extend(b'}')
        unit.write_bytes(raw)
        report = cli('check', unit, '--json', '--fix-suggestions')
        errors = report['diagnostics']
        assert len(errors) == min(total,16) and report['limitReached'] == (total >= 16), report
        for error, (pos, token) in zip(errors, expected):
            assert error['code'] == 'S303' and error['symbol'] == token.decode(), error
            assert error['span'] == dict(start=pos, end=pos+len(token)), error
            assert ('out of scope' in error.get('hint', '')) == (token == b'values'), error
        refused(errors[0], 'build', unit, '-o', out)
        counts['passed'] += 1

    # File 2 contains a BOM, CRLF, different UTF-8 scalar widths before the
    # erroneous use and a source map whose coordinates are unrelated.
    entry.write_bytes(b'fn main()->i64{return f(2);}')
    prefix = ('fn f(n:i64)->i64{\r\n if n>0{let values=[40,2];}\r\n'
              ' let decoy="결🌱";return ').encode()
    table = (f'\ufeff//%gy1 1\r\n//% {len(prefix)} {len(prefix)+6} 23 700 720\r\n').encode()
    raw = table+prefix+b'values[0];}'
    unit.write_bytes(raw)
    first = cli('check-many', entry, unit, '--json')
    pos = len(table)+len(prefix)
    assert first['code'] == 'S303' and 'out of scope' in first['hint'], first
    assert (first['fileIndex'], first['line'], first['column']) == (2,5,len(prefix.splitlines()[-1])+1)
    assert first['offset'] == pos and first['span'] == dict(start=pos, end=pos+6), first
    assert first['origin'] == dict(file=23, start=700, end=720), first
    refused(first, 'build-many', '-o', out, entry, unit)
    assert unit.read_bytes() == raw
    counts['passed'] += 1

    # Local scalar and record names expire on different loop exits. Field
    # names are separate. The final reference is the visible constant.
    raw = b'''const value=7;
struct Pair{value:i64}
fn main(i:i64)->i64{
    var data=[0,0];
    for j in 0..2{
        let row=[40,2];
        if j==0 {let value=row[j];data[j]=value;continue;}
        let value=Pair(row[j]);data[j]=value.value;break;
    }
    return data[i]+value;
}
'''
    unit.write_bytes(raw)
    live = work/('live'+suffix)
    assert cli('check', unit, '--json', status=0) == dev_success()
    assert cli('build', unit, '-o', live, status=0) == dev_success()
    for i in (-1, 0, 1, 2):
        if 0 <= i < 2:
            p = invoke([live, str(i)], work)
            assert p.stdout.splitlines() == [str((40, 2)[i]+7).encode()]
            counts['values'] += 1
        else:
            p = invoke([live, str(i)], work, 2)
            index = raw.rindex(b'[i]')
            line = raw[:index].count(b'\n')+1
            column = index-raw.rindex(b'\n', 0, index)
            assert not p.stdout and p.stderr.startswith(f'R007 {line}:{column} '.encode()), p
            counts['traps'] += 1
        counts['passed'] += 1

    # A well-scoped helper cannot hide a failed arithmetic or resource check.
    for wrong in (True, False):
        attr = '' if wrong else '@machine_contract {target:x86_64 max_bytes:1}'
        addend = 3 if wrong else 2
        unit.write_bytes(('@spec {range0:0 42 result:add(x0,2)}'+attr+
                          f'fn add_two(x:i64)->i64{{return x+{addend};}}'+
                          'fn main()->i64{if true{let a=[40];return add_two(a[0]);}return 0;}').encode())
        for target in ('linux-x64','windows-x64'):
            opts = ['--target', target]
            first = cli('check', unit, '--json', *opts)
            export = cli('check', '--export', unit, '--json', *opts)
            for error in (first, export):
                assert error['code'] == 'S324' and error['span'] == first['span'], error
                reason = error['contractFailure']
                if wrong:
                    assert reason['reason'] == 'spec_mismatch' and reason['inputs'] == [0], error
                    assert (reason['expected'], reason['actual']) == (2,3), error
                else:
                    assert reason['reason'] == 'max_bytes' and reason['limit'] == 1 < reason['actual'], error
            refused(first, 'build', unit, '-o', out, *opts)
            for verb in ('object','header','proof'):
                refused(export, verb, unit, '-o', out, *opts)
            counts['passed'] += 1
    return counts


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    args = parser.parse_args()
    with TemporaryDirectory(dir=root/'build', prefix='lifetime-edges-') as folder:
        print(json.dumps(dict(host=host, **check_cases(Path(folder), args.compiler.resolve()))))
