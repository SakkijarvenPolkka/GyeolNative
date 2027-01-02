"""Public CLI checks for error ownership in reference formulas and contracts."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix, win, dev_success


def unique(items):
    data = dict(items)
    assert len(items) == len(data), items
    return data


def test(work):
    source = work/'contract.gy'
    output = work/'unexpected'
    other = work/'other.gy'
    other.write_bytes(b'fn preceding(x:i64)->i64{return x >>> 1;}\n')
    calls = 0

    def cli(*args, status=1):
        nonlocal calls
        result = invoke([cc, 'dev', *args], work, status)
        calls += 1
        return json.loads(result.stdout, object_pairs_hook=unique)

    def scalar(ref, body='x * 2', bounds='0 7', mode=''):
        return (f'@spec {{range0:{bounds} {mode}result:{ref}}}\r\n'
                f'fn twice(x:i64)->i64{{return {body};}}\r\n'
                'fn main(n:i64)->i64{return twice(n);}\r\n')

    def reject(marked, words, code='S357', *, mapped=False, all_outputs=False):
        # Mark the intended site directly, even if the token also occurs in
        # another argument, the preceding source or an unrelated comment.
        left, token, right = ('// 결 🌱 << >>> )\r\n'+marked).split('`')
        a, b = len(left.encode()), len((left+token).encode())
        prefix = b'\xef\xbb\xbf'
        if mapped:
            prefix += f'//%gy1 1\r\n//% {a} {b} 17 407 416\r\n'.encode()
        raw = prefix+(left+token+right).encode()
        source.write_bytes(raw)
        report = cli('check', source, '--json')
        assert report['ok'] is False and report['code'] == code, report
        assert report['offset'] == len(prefix)+a, report
        assert report['span'] == dict(start=len(prefix)+a, end=len(prefix)+b), report
        lines = raw[3:len(prefix)+a].split(b'\n')
        assert (report['line'], report['column']) == (len(lines), len(lines[-1])+1), report
        assert report['message'] and all(s in report['hint'] for s in words), report
        if mapped:
            assert report['origin'] == dict(file=17, start=407, end=416), report
            many = cli('check-many', other, source, '--json')
            assert many == dict(report, fileIndex=2), many
        if all_outputs:
            assert cli('check', '--export', source, '--json') == report
            batch = cli('check', source, '--json', '--fix-suggestions')
            assert not batch['complete'] and batch['diagnostics'] == [report], batch
            for command in ('build', 'object', 'header', 'proof'):
                target = output.with_suffix(suffix) if command == 'build' else output
                got = cli(command, source, '-o', target)
                assert got == report and not target.exists(), (command, got, report)
            if win:
                assert cli('run', source, '3') == report
            assert source.read_bytes() == raw
        return report

    # Do not scan past a malformed argument, call, field or integer.
    for ref in ('(add(x0 `1`,2) << 1)', '(add(x0`)` >> 1)', '(add(x0,`)` >>> 1)'):
        d = reject(scalar(ref), ('first,second',), mapped=True, all_outputs=True)
        assert 'shift' not in d['message'].lower(), d
    d = reject(scalar('(`unknown`(x0 << 1))'), ('x0',), mapped=True)
    assert 'shift' not in (d['hint']+d['message']).lower(), d
    for name, op in (('z', '+'), ('missing_input', '<<'), ('x3', '&'), ('x00', '*')):
        d = reject(scalar(f'add(`{name}`{op}x0,x0 << 1)'), ('x0',), mapped=True)
        assert 'shift' not in (d['message']+d['hint']).lower(), d
    # A recognized implicit lane operand is still invalid as a scalar input.
    reject(scalar('`x`'), ('x0',))
    reject(scalar('add(`x`,1)'), ('x0',))
    reject(scalar('x `<<` 1'), ('full range',))

    # Error spans use the entire integer token without a unary sign.
    for literal in ('9223372036854775808', '0x8000000000000000', '9'*53):
        d = reject(scalar(f'(`{literal}` << 1)'), ('i64',), 'S104', mapped=True)
        assert 'shift' not in d['hint'], d
        reject(scalar('x0', bounds=f'0 `{literal}` << 1'), ('i64',), 'S104')
    reject('fn main()->i64{return -`9223372036854775809`;}', ('i64',), 'S104', mapped=True)
    reject('fn main()->i64{return `0xffffffffffffffff`;}', ('i64',), 'S104', mapped=True)
    reject(scalar('x0 << 1', bounds='0 `(`1 + 2)'), ('integer literals',), 'S353')
    reject(scalar('x0', bounds='0 1 `+` 2'), ('integer literals',), 'S353')
    reject(scalar('`(`x0)'), ('grouping',))
    reject(scalar('add(x0,`(`mul(1,2)))'), ('grouping',))
    reject(scalar('add(1,((x0) `+` 2))'), ('add(',), mapped=True, all_outputs=True)
    reject(scalar('x0 `<=` 7'), ('Comparisons',))
    reject(scalar('x0', 'x `/` 2'), ('bodies', 'division', 'full range'), 'S350')
    reject(scalar('mod(x0,3)', 'x `%` 3'), ('remainder', '%', 'full range'), 'S350',
           mapped=True, all_outputs=True)
    reject(scalar('x0 `>>>` 1', mode='proof:poly '), ('poly', 'multiplication'))

    # Grouping never extends the grammar or consumes recursive formula depth.
    for count in (1, 3, 160):
        ref = '('*count+'add(x0,1)'+')'*count+' `<<` 1'
        reject(scalar(ref), ('mul(x0,2)', 'full range'), mapped=True)

    # The correction must be legal and still undergo the real proof.
    source.write_bytes(scalar('mul(x0,2)').encode())
    assert cli('check', source, '--json', status=0) == dev_success()
    proof = work/'valid.json'
    assert cli('proof', source, '-o', proof, status=0) == dev_success()
    export, = json.loads(proof.read_bytes())['exports']
    assert export['spec']['cases'] == 8 and export['spec']['evidence'] == 'decoded-x86-64'
    source.write_bytes(scalar('mul(x0,2)', 'x + 1').encode())
    wrong = cli('proof', source, '-o', output)
    assert wrong['code'] == 'S324' and wrong['contractFailure']['reason'] == 'spec_mismatch'
    assert not output.exists()
    print(json.dumps(dict(passed=calls, host=host)))


if __name__ == '__main__':
    with TemporaryDirectory(dir=root/'build', prefix='contract-sites-') as directory:
        test(Path(directory))
