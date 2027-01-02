"""File-scope static_assert through the native CLI and artifact writers."""
import argparse
from functools import partial
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root, suffix, dev_command


FRAME = ('const DEST_RIP=offsetof(SavedFrame,rip);\n'
         'struct SavedFrame @layout {rip:i64 @offset(120),cs:i64,flags:i64,rsp:i64,ss:i64}\n')
CHECKS = ('static_assert(sizeof(SavedFrame) == 160);\n'
          'static_assert(offsetof(SavedFrame,rip) == 120);\n'
          'static_assert(alignof(SavedFrame)*5 == sizeof(SavedFrame)-DEST_RIP);\n')
EXPORT = ('@spec {range0:-2 2 result:add(x0,120)}\n'
          'fn savedRip(x:i64)->i64{return x+offsetof(SavedFrame,rip);}\n')
ENTRY = 'fn main()->i64{return savedRip(1);}\n'


def test(work, compiler):
    totals = dict(passed=0, accepted=0, rejected=0, executions=0, equalImages=0)

    def require(ok, detail):
        if not ok:
            raise AssertionError(detail)

    build = partial(ModuleBuilder(work, require), compiler=compiler)

    def record(code):
        totals['rejected' if code else 'accepted'] += 1
        totals['passed'] += 1

    def unit(text, verb='check', code='', target=host):
        result = build(text, verb, code, target)
        if code:
            assert result['ok'] is False and result['code'] == code, result
        record(code)
        return result

    def cli(*args, code=''):
        result = json.loads(invoke(dev_command(compiler, *args), work, int(bool(code))).stdout)
        assert result['ok'] == (not code) and (not code or result['code'] == code), result
        record(code)
        return result

    def run(exe, expected):
        assert invoke([exe], work).stdout.splitlines() == [str(expected).encode()]
        totals['executions'] += 1

    # Arithmetic expectations are independent of the compiler's folder.
    # Negate every example to catch a parser that silently skips assertions.
    truths = [
        '1 + 2 * 3 == 7', '20-3-2 == 15', '(-7/3 == -2) && (-7%3 == -1)',
        '1 << 2+1 == 8', '(-1 >>> -1) == 1', '(-8 >> 65) == -4',
        '0xff & ~3 ^ 4 | 1 == 249', "'A' + 1 == 66", '2 < 3 == (4 >= 4)',
        '2 <= 2 && 3 > -1', '!(1 != 1) && false || true', 'true != false',
        '9223372036854775807 + 1 == -9223372036854775808',
        '-9223372036854775808 / -1 == -9223372036854775808',
        '-9223372036854775808 % -1 == 0', '-(-9223372036854775808) < 0',
        'true || 1 / 0 == 0', '!(false && 1 % 0 == 0)', 'false || true && !false',
    ]
    empty = 'fn main()->unit{}'
    for expr in truths:
        unit(f'static_assert({expr});'+empty)
        unit(f'static_assert(!({expr}));'+empty, code='S380')
    unit('static_assert('+'('*64+'true'+')'*64+');'+empty)
    # The spelling is contextual. An ordinary call still resolves in a body.
    run(unit('fn static_assert(x:i64)->i64{return x+1;}static_assert(true);'
             'fn main()->i64{return static_assert(41);}', 'build'), 42)

    prefix = '\ufeff// 결 🌱\r\n'+FRAME+'const F=1.25; const A=[1,2];\n'
    main = 'fn main(x:i64)->i64{return x;}'
    for code, expr, token in [
        ('S380', 'offsetof(SavedFrame,rip) == 128', 'offsetof(SavedFrame,rip) == 128'),
        ('S381', 'main(1) == 1', 'main'), ('S381', 'true || main(1) == 1', 'main'),
        ('S381', 'x == 0', 'x'), ('S381', 'F == 1', 'F'), ('S381', 'A[0] == 1', 'A'),
        ('S381', '1.0 == 1.0', '1.0'), ('S381', '"x" == "x"', '"x"'),
        ('S382', 'true && 1 / (1-1) == 0', '/'), ('S382', '1 % 0 == 0', '%'),
        ('S383', '1 + 2', '1 + 2'), ('S383', 'false + 1 == 1', '+'),
        ('S383', '1 == true', '=='), ('S383', 'true || 1', '||'), ('S383', '!1', '!'),
        ('S370', 'sizeof(NoFrame) == 0', 'NoFrame'),
        ('S329', 'offsetof(SavedFrame,rii) == 120', 'rii'),
        ('S104', '9223372036854775808 == 1', '9223372036854775808'),
        ('S402', '('*65+'true'+')'*65, 'true'),
    ]:
        text = prefix+f'static_assert({expr});\n'+main
        result = unit(text, code=code)
        assert unit(text, 'build', code) == result
        at = len((prefix+'static_assert('+expr[:expr.index(token)]).encode())
        assert result['offset'] == at and result['span'] == dict(start=at, end=at+len(token)), result
        if code.startswith('S38'):
            assert result['hint'] and cli('explain', code)['message'] == result['message']
    for bad in ('static_assert(true)', 'static_assert(true;', 'static_assert true);',
                'static_assert(true,1);', 'static_assertion(true);'):
        unit(bad+empty, 'build', 'S201')

    # Constant and layout names in a later file are visible. An assertion
    # itself must stay in one file, and its diagnostic is local to that file.
    entry, rules, types = [work/n for n in ('entry.gy', 'rules.gy', 'types.gy')]
    entry.write_text('fn main()->i64{return DEST_RIP;}', encoding='ascii')
    rules.write_bytes(CHECKS.encode())
    types.write_bytes(FRAME.encode())
    out = work/('many'+suffix)
    cli('check-many', entry, rules, types, '--json')
    cli('build-many', '-o', out, entry, rules, types)
    run(out, 120)
    bad_rules = ('\ufeff// 결 🌱\r\n'+CHECKS.replace('== 120', '== 128')).encode()
    rules.write_bytes(bad_rules)
    info = cli('check-many', entry, rules, types, '--json', code='S380')
    span = info['span']
    assert info['fileIndex'] == 2 and bad_rules[span['start']:span['end']] == b'offsetof(SavedFrame,rip) == 128'
    blocked = work/('blocked'+suffix)
    assert cli('build-many', '-o', blocked, entry, rules, types, code='S380') == info
    assert not blocked.exists()
    rules.write_bytes(b'static_assert(true)')
    types.write_bytes(b';'+FRAME.encode())
    cli('check-many', entry, rules, types, '--json', code='S316')

    plain = FRAME+EXPORT+ENTRY
    checked = plain+CHECKS
    wrong = checked.replace('== 120', '== 128')
    for target in ('linux-x64', 'windows-x64'):
        unit(checked, target=target)
        cli('check', '--export', work/'unit.gy', '--json', '--target', target)
        app = unit(checked, 'build', target=target)
        image = app.read_bytes()
        assert image == unit(plain, 'build', target=target).read_bytes()
        totals['equalImages'] += 1
        if target == host:
            run(app, 121)
        obj = unit(checked, 'object', target=target)
        header = unit(checked, 'header', target=target)
        proof = unit(checked, 'proof', target=target)
        for verb, data in [('object', obj), ('header', header), ('proof', proof)]:
            assert unit(plain, verb, target=target) == data
        row, = proof['exports']
        body, offset = bytes.fromhex(row['hex']), row['offset']
        assert row['spec']['cases'] == 5 and row['linkSymbol'].encode() in header
        assert body and obj[offset:offset+len(body)] == body and body in image
        for verb in ('check', 'build', 'object', 'header', 'proof'):
            unit(wrong, verb, 'S380', target)
            unit(checked+'static_assert(true || savedRip(0)==120);', verb, 'S381', target)
            unit(checked+'static_assert('+'!'*65+'true);', verb, 'S402', target)
            defect = checked.replace('x+offsetof(SavedFrame,rip)', 'x+offsetof(SavedFrame,cs)')
            failure = unit(defect, verb, 'S324', target)['contractFailure']
            assert (failure['inputs'], failure['expected'], failure['actual']) == ([-2], 118, 126)
        (work/'unit.gy').write_bytes(wrong.encode())
        cli('check', '--export', work/'unit.gy', '--json', '--target', target, code='S380')

    for target in ('bare-x64', 'bare-arm64', 'bare-rv64', 'uefi-x64'):
        program = FRAME+'fn main(a:i64,b:i64)->i64{return a+DEST_RIP;}'
        unit(CHECKS+program, target=target)
        image = unit(CHECKS+program, 'build', target=target).read_bytes()
        assert image == unit(program, 'build', target=target).read_bytes()
        totals['equalImages'] += 1
        unit(CHECKS.replace('== 160', '== 152')+program, 'build', 'S380', target)
    # A preceding assertion must not change bare scalar mode inference.
    unit(CHECKS+FRAME+EXPORT, target='bare-x64')
    assert unit(CHECKS+FRAME+EXPORT, 'proof', target='bare-x64') == unit(FRAME+EXPORT, 'proof', target='bare-x64')

    # A previously successful cache cannot cover a later assertion failure.
    cache = work/'step.gic'
    entry.write_bytes(checked.encode())
    cli('build', '--jobs', '2', entry, '-o', work/('warm'+suffix), '--incremental', cache)
    original = cache.read_bytes()
    entry.write_bytes(wrong.encode())
    cli('build', '--jobs', '2', entry, '-o', blocked, '--incremental', cache, code='S380')
    assert not blocked.exists() and cache.read_bytes() == original
    return totals


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    args = parser.parse_args()
    with TemporaryDirectory(prefix='static-assert-', dir=root/'build') as folder:
        print(json.dumps(dict(host=host, **test(Path(folder), args.compiler.resolve()))))
