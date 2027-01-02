"""Exercise typed integer instructions through the public compiler CLI."""
from itertools import product
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coff import validate_coff
from exports import validate_elf
from variants import ModuleBuilder, cc, host, invoke, root, dev_success


def require(condition, detail):
    if not condition:
        raise AssertionError(detail)


def verify(work):
    compile_one = ModuleBuilder(work, require)
    unit = work/'unit.gy'
    source = (root/'examples/integer_instructions.gy').read_text('ascii')
    infix = (source.replace('i64.add(x,y)', 'x+y')
             .replace('i64.and(i64.sub(total,3),31)', '(total-3)&31')
             .replace('i64.or(low,32)', 'low|32'))
    wrong = source.replace('i64.add(x,y)', 'i64.sub(x,y)')
    small = source.replace('fn combine', '@machine_contract { target:x86_64 max_bytes: 1 }\nfn combine')
    unknown = source.replace('i64.or(low,32)', 'i64.xor(low,32)')
    reference = None
    for target in ('linux-x64', 'windows-x64'):
        flags = ['--target', target]
        compile_one(source, 'check', target=target)
        assert json.loads(invoke([cc, 'dev', 'check', '--export', unit, '--json', *flags], work).stdout) == dev_success()
        program = compile_one(source, target=target)
        report = compile_one(source, 'proof', target=target)
        obj = compile_one(source, 'object', target=target)
        header = compile_one(source, 'header', target=target)
        row, = report['exports']
        assert row['symbol'] == 'combine' and row['linkSymbol'].encode() in header
        assert row['spec']['cases'] == 289 and row['spec']['evidence'] == 'decoded-x86-64'
        if target == 'linux-x64':
            validate_elf(obj, report, results={'combine': 289})
            reference = report
        else:
            validate_coff(obj, report, header.decode('ascii'), reference)
        view = json.loads(invoke([cc, 'inspect', unit, '--json', *flags], work).stdout)
        fn, = [f for f in view['functions'] if f['name'] == 'combine']
        assert not fn['calls'] and not fn.get('unsafe')
        leaf = fn['machine']['leaf']
        assert program.read_bytes()[leaf['start']:leaf['end']].hex() == row['hex']
        assert compile_one(infix, 'object', target=target) == obj
        if target == host:
            assert invoke([program], work).stdout.strip() == b'42'
        for verb in ('check', 'build', 'object', 'header', 'proof'):
            # ModuleBuilder requires an absent output on every refusal.
            bad = compile_one(wrong, verb, 'S324', target)
            failure = bad['contractFailure']
            assert failure['reason'] == 'spec_mismatch'
            assert (failure['inputs'], failure['expected'], failure['actual']) == ([-8, -8], 45, 61)
            budget = compile_one(small, verb, 'S324', target)['contractFailure']
            assert budget['reason'] == 'max_bytes' and budget['actual'] > budget['limit'] == 1
            err = compile_one(unknown, verb, 'S361', target)
            assert 'i64.or' in err['hint'] and err['span']['start'] == unknown.index('xor')

    # Independent integer results, including wraparound outside @spec.
    sweep = source.split('fn main')[0] + """
fn main()->unit {
    for i in 0..17 { for j in 0..17 { print(combine(i-8,j-8)); } }
}"""
    expected = [((a+b-3) & 31) | 32 for a, b in product(range(-8, 9), repeat=2)]
    assert list(map(int, invoke([compile_one(sweep)], work).stdout.split())) == expected
    plain = compile_one("""
fn main(a:i64,b:i64)->unit {
    print(i64.add(a,b)); print(i64.sub(a,b));
    print(i64.and(a,b)); print(i64.or(a,b));
}""")
    edge = 1 << 63
    words = (-edge, -41, -1, 0, 1, 42, edge-1)
    for a, b in product(words, repeat=2):
        values = [(v+edge) % (2*edge) - edge for v in (a+b, a-b, a & b, a | b)]
        got = invoke([plain, str(a), str(b)], work).stdout
        assert list(map(int, got.split())) == values, (a, b, got)

    # A user-defined add stays an ordinary call. Nested operands must run
    # once, from left to right, even when the first result must be saved.
    order = compile_one("""
fn add(x:i64,y:i64)->i64 { return x-y; }
fn mark(x:i64)->i64 { print(x); return x; }
fn main()->i64 { return add(9,5) + i64.add(mark(40),i64.sub(mark(2),mark(4))); }
""")
    assert invoke([order], work).stdout.split() == [b'40', b'2', b'4', b'42']

    prefix = '\ufeff// 결 🌱\r\nfn main()->i64 {return '
    for expr, symbol, index, actual, focus in (
        ('i64.add(true,1)', 'add', 1, 'bool', 'true'),
        ('i64.sub(1,"결")', 'sub', 2, 'str', '"결"'),
        ('i64.or(i64.and(1,2.5),3)', 'and', 2, 'f64', '2.5'),
        ('i64.or([1,2],1)', 'or', 1, '[i64;2]', '[1,2]'),
        ('i64.add(1,2<3)', 'add', 2, 'bool', '2<3'),
        ('i64.and()', 'and', 1, 0, ''),
        ('i64.or(7)', 'or', 2, 1, ''),
        ('i64.sub(1,2,i64.or(3,4))', 'sub', 3, 3, 'i64.or(3,4)'),
    ):
        text = prefix + expr + ';}'
        count = isinstance(actual, int)
        at = len(prefix.encode()) + expr.encode().index((focus or ')').encode())
        for verb in ('check', 'build'):
            err = compile_one(text, verb, 'S307' if count else 'S305')
            assert (err['symbol'], err['argIndex']) == (symbol, index), err
            assert (err['expected'], err['actual']) == (2 if count else 'i64', actual), err
            assert err['offset'] == at and err['span'] == dict(start=at, end=at+len(focus.encode())), err
    for expr, code in (
        ('i64.sub(1,)', 'S204'), ('i64.add(1 2)', 'S201'), ('i64.or 1,2', 'S201'),
        ('i64.add(1,i64.load(2,3))', 'S361'), ('i64.byte(1,2)', 'S361'),
        ('i64.and(1,asm(x86_64,1,2){nop;})', 'S360'),
        ('i64.or(1,ptr(*u8,0))', 'S360'),
        ('i64.add(1,'*65 + '2' + ')'*65, 'S402'),
    ):
        compile_one(prefix + expr + ';}', 'build', code)
    return dict(passed=compile_one.serial+4, compilerRuns=compile_one.serial+4, hostedTargets=2, proofCasesPerTarget=289,
                executedTarget=host, sweepValues=len(expected), boundaryValues=4*len(words)**2)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('enable assertions')
    with TemporaryDirectory(dir=root/'build', prefix='integer-instructions-') as folder:
        print(json.dumps(verify(Path(folder))))
