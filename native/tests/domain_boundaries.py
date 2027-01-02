"""Two-file Preview 42 cases for ordinary i64 values and layout metadata.

From native/, run python3 -I -B -S tests/domain_boundaries.py --p41-controls
to test the existing record and layout paths. Omit --p41-controls to require
distinct and static_assert. Use --fixtures NEW_DIR to write the two inputs
and independent expectations for each case without invoking a compiler.

The S380 diagnostic covers the full false condition. Check both its
physical bytes and the original span in a separately mapped source.
These ordinary modules have no exported kernels. The original single-file
suite covers object, header and proof for contracted functions.
"""
import argparse
import ctypes
from dataclasses import dataclass
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from distinct_assertions import change
from layout_error_context import unique
from variants import cc, host, invoke, root, suffix, dev_command, dev_success


@dataclass(frozen=True)
class Case:
    name: str
    first: bytes
    second: bytes
    expect: dict


def case(name, first, body, *, runs=(), layout=None, error=None, nl='\n'):
    first = ('// 앞 파일 🌱\n' + first + '\n').encode()
    body = ('// 둘째 파일\n' + body + '\n').replace('\n', nl)
    if error is None:
        assert runs and '`' not in body, name
        return Case(name, first, body.encode('utf-8-sig'), dict(runs=runs, layout=layout))

    # A map uses CRLF even when the translated body uses lone CRs.
    left, token, right = body.split('`')
    begin, end = len(left.encode()), len((left + token).encode())
    origin = dict(file=43, start=2**32+5, end=2**32+15)
    header = f"//%gy1 1\r\n//% {begin} {end} {origin['file']} {origin['start']} {origin['end']}\r\n"
    prefix = header.encode('utf-8-sig')
    raw = prefix + (left + token + right).encode()
    offset = len(prefix) + begin
    span = dict(start=offset, end=len(prefix)+end)
    assert raw[span['start']:span['end']].decode() == token
    failure = dict(error, ok=False, fileIndex=2, offset=offset, span=span, origin=origin,
                   line=3+left.count(nl), column=1+len(left.rsplit(nl, 1)[-1].encode()))
    return Case(name, first, raw, dict(error=failure, token=token))


def domains(control):
    def unwrap(name):
        return name+'.value' if control else f'i64({name})'

    first = 'fn difference(x:i64,y:i64)->i64{return x-y;}'
    decl = ('struct RowId{value:i64}\nstruct BatchId{value:i64}' if control else
            'distinct RowId = i64;\ndistinct BatchId = i64;')
    convert = f"RowId({unwrap('batch')})"
    text = f"""{decl}
fn delta(row:RowId,batch:BatchId)->i64{{
    return difference({unwrap('row')},{unwrap('batch')});
}}
fn main(x:i64,y:i64)->unit{{
    let values=[x,y];
    var row=RowId(values[0]); let batch=BatchId(values[1]);
    let note="자료 e\u0301 🌱"; print(delta(row,batch));
    row={convert}; print({unwrap('row')});
}}"""
    # Keep the two ids unequal, including a pair with identical low words.
    pairs = [(7, 42), (2**32+7, 7), (7, 2**32+7), (0, -1),
             (-(2**63), 1), (2**63-1, -1), (-(2**63), 2**63-1)]
    runs = [([x, y], [ctypes.c_int64(x-y).value, y]) for x, y in pairs]
    yield case('convert', first, text, runs=runs)
    # A stale assignment passes a round trip when both inputs are equal.
    stale = change(text, convert, f"RowId({unwrap('row')})")
    assert runs[0] == ([7, 42], [-35, 42])
    yield case('stale-copy', first, stale, runs=[([7, 42], [-35, 7])])
    for name, args, expected, actual, index, nl in [
        ('repeat', 'row,`row`', 'BatchId', 'RowId', 2, '\r'),
        ('swap', '`batch`,row', 'RowId', 'BatchId', 1, '\r\n'),
        ('plain', 'row,`y`', 'BatchId', 'i64', 2, '\n'),
        ('nested', 'row,`RowId(byte_len("결🌱"))`', 'BatchId', 'RowId', 2, '\r\n'),
    ]:
        bad = change(text, 'delta(row,batch)', 'delta('+args+')')
        error = dict(code='S305', expected=expected, actual=actual, symbol='delta', argIndex=index)
        yield case(name, first, bad, error=error, nl=nl)
    yield case('assign', first, change(text, convert, '`batch`'),
               error=dict(code='S305', expected='RowId', actual='BatchId', symbol='main', argIndex=None))


QUERIES = ('sizeof(Pair)', 'alignof(Pair)', 'offsetof(Pair,left)')
MAIN = 'fn main()->unit{' + ''.join('print('+expr+');' for expr in QUERIES) + '}'
FIELDS = {
    'base': 'left:u16,right:u16',
    'size': 'left:u16,right:u16,tail:u8',
    'alignment': 'left:u8,a:u8,right:u8,b:u8',
    'offset': 'right:u16,left:u16',
}


def oracle(fields):
    widths = {'u8': ctypes.c_uint8, 'u16': ctypes.c_uint16}
    spec = [field.split(':') for field in fields.split(',')]
    record = type('Pair', (ctypes.Structure,), {'_fields_': [(k, widths[t]) for k, t in spec]})
    return [ctypes.sizeof(record), ctypes.alignment(record), record.left.offset]


def layout_body(control, fields, required, bad=None):
    values = [f'`{v}`' if control and i == bad else str(v) for i, v in enumerate(required)]
    decl = 'struct Pair @layout'
    if control:
        decl += '(' + ','.join(values[:2]) + ')'
    decl += ' {' + fields + '}'
    if not control:
        for index, (q, n) in enumerate(zip(QUERIES, values)):
            condition = f'{q} == {n}'
            if index == bad:
                condition = '`' + condition + '`'
            decl += f'\nstatic_assert({condition});'
    return decl


def layouts(control):
    code = 'S380'
    # Only the declaration changes in a failing candidate. Each mutation
    # changes exactly one queried fact. @layout alone misses the field swap.
    base = oracle(FIELDS['base'])
    assert base == [4, 2, 0]
    for name, fields in FIELDS.items():
        actual = oracle(fields)
        text = layout_body(control, fields, actual)
        yield case('pair-'+name, MAIN, text, runs=[([], actual)], layout=actual)
        if name == 'base':
            continue
        index, = [i for i, (a, b) in enumerate(zip(actual, base)) if a != b]
        assert index == ('size', 'alignment', 'offset').index(name)
        if control and index == 2:
            assert actual == [4, 2, 2]
            continue
        text = layout_body(control, fields, base, index)
        yield case('changed-'+name, MAIN, text, error=dict(code='S370' if control else code))

    # These are metadata only. No buffer of the declared size is allocated.
    top = 2**63-1
    facts = [top, 1, top-1]
    fields = f'left:u8 @offset({top-1})'
    yield case('last-byte', MAIN, layout_body(control, fields, facts), runs=[([], facts)], layout=facts)
    shorter = f'left:u8 @offset({top-2})'
    near = [top-1, 1, top-2]
    yield case('near-limit', MAIN, layout_body(control, shorter, near), runs=[([], near)], layout=near)
    yield case('one-short', MAIN, layout_body(control, shorter, [top, 1, top-2], 0),
               error=dict(code='S370' if control else code))
    overflow = f'left:u8 @offset(`{top}`)'
    yield case('past-end', MAIN, layout_body(control, overflow, facts), error=dict(code='S330'))


INPUTS = ('first.gy', 'second.gy')


def files(test):
    return dict(zip(INPUTS, (test.first, test.second)))


def emit(directory, tests, mode):
    directory.mkdir()
    index = dict(mode=mode, inputs=INPUTS, cases=[test.name for test in tests])
    (directory/'cases.json').write_bytes((json.dumps(index, indent=2)+'\n').encode())
    for test in tests:
        folder = directory/test.name
        folder.mkdir()
        for name, raw in files(test).items():
            (folder/name).write_bytes(raw)
        (folder/'expect.json').write_bytes((json.dumps(test.expect, indent=2)+'\n').encode())


def run(compiler, folder, tests):
    totals = dict(passed=0, refusals=0, images=0, executions=0)

    def call(test, target, *args):
        result = invoke(dev_command(compiler, *args, '--target', target), folder, None)
        reply = json.loads(result.stdout, object_pairs_hook=unique)
        assert result.returncode == int('error' in test.expect), (test.name, target, args, reply)
        assert all((folder/n).read_bytes() == raw for n, raw in files(test).items()), test.name
        return reply

    for test in tests:
        for name, raw in files(test).items():
            (folder/name).write_bytes(raw)
        error = test.expect.get('error')
        for target in ('linux-x64', 'windows-x64'):
            out = folder/(test.name+'-'+target+suffix)
            reply = call(test, target, 'check-many', *INPUTS, '--json')
            if error:
                assert reply['ok'] is False, reply
                assert all(reply[k] == v for k, v in error.items()), (test.name, error, reply)
                hints = call(test, target, 'check-many', *INPUTS, '--json', '--fix-suggestions')
                assert hints['complete'] is False and hints['diagnostics'][0] == reply, hints
            else:
                assert reply == dev_success(), (test.name, reply)
            built = call(test, target, 'build-many', '-o', out, *INPUTS)
            assert built == reply, (test.name, target, reply, built)
            if error:
                assert not out.exists(), (test.name, out)
                continue
            magic = b'\x7fELF' if target == 'linux-x64' else b'MZ'
            assert out.read_bytes().startswith(magic), out
            totals['images'] += 1
            if test.expect['layout']:
                info = call(test, target, 'inspect', *INPUTS, '--json')
                assert info['ok'] is True and info['target'] == target, info
                pair, = info['structs']
                left, = [f for f in pair['fields'] if f['name'] == 'left']
                observed = [pair['payloadBytes'], pair['alignmentBytes'], left['offsetBytes']]
                assert pair['name'] == 'Pair' and observed == test.expect['layout'], (test.name, observed)
            if target == host:
                for args, wanted in test.expect['runs']:
                    lines = invoke([out, *map(str, args)], folder).stdout.splitlines()
                    assert list(map(int, lines)) == wanted, (test.name, args, lines, wanted)
                    totals['executions'] += 1
        totals['refusals'] += int(error is not None)
        totals['passed'] += 1
    return totals


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument('--compiler', type=Path, default=cc)
    cli.add_argument('--p41-controls', action='store_true')
    cli.add_argument('--only', choices=('distinct', 'static_assert'))
    cli.add_argument('--fixtures', type=Path, help='write source files and expectations, then exit')
    opts = cli.parse_args()
    if not __debug__:
        cli.error('verification requires assertions')
    cases = []
    if opts.only != 'static_assert':
        cases.extend(domains(opts.p41_controls))
    if opts.only != 'distinct':
        cases.extend(layouts(opts.p41_controls))
    mode = 'p41-controls' if opts.p41_controls else 'p42'
    if opts.fixtures:
        if opts.fixtures.exists():
            cli.error('choose a new fixture directory')
        emit(opts.fixtures, cases, mode)
        result = dict(fixtures=len(cases))
    else:
        if not opts.compiler.is_file():
            cli.error(f'compiler missing at {opts.compiler}')
        (root/'build').mkdir(exist_ok=True)
        with TemporaryDirectory(prefix='p42-units-', dir=root/'build') as tmp:
            result = run(opts.compiler.resolve(), Path(tmp), cases)
    print(json.dumps(dict(mode=mode, group=opts.only or 'both', host=host, **result)))
