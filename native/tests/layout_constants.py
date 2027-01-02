"""Exercise the experimental inspect -> GNU as pipeline on Linux x64 with cc."""
from itertools import permutations
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root

fixture = root/'tests/layout_constants.gy'
sources = [root/'examples/layout_constants.gy', *(root/'stdlib'/(name+'.gy')
           for name in ('text', 'decimal', 'json'))]
checks = 0


def check(ok, detail):
    global checks
    if not ok:
        raise AssertionError(detail)
    checks += 1


def inspect(*units, target=host, error=None):
    p = invoke([cc, 'inspect', *units, '--json', '--target', target], work, int(bool(error)))
    info = json.loads(p.stdout)
    check(info['ok'] is (error is None) and info.get('code') == error, info)
    return p.stdout


def export(raw, name, error=None):
    path = work/name
    previous = path.read_bytes() if path.exists() else None
    p = run([writer, '-o', name], cwd=work, input=raw, capture_output=True, timeout=20)
    check(p.returncode == int(bool(error)) and not p.stdout, p)
    if error:
        check(error in p.stderr, p)
        check(path.read_bytes() == previous if previous is not None else not path.exists(), name)
        return
    check(not p.stderr and path.is_file(), p)
    return path.read_bytes()


def oracle(folder, expected_error=False):
    # The assembler consumes the actual include. The C declaration and
    # offsetof values are independent of both Gyeol and the writer.
    exe = folder/'oracle'
    run(['cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror', '-I', work,
         root/'tests/layout_constants.c', root/'tests/layout_constants.S',
         work/'packet.o', '-o', exe], cwd=folder, check=True, timeout=30)
    p = run([exe], cwd=folder, capture_output=True, timeout=10)
    if expected_error:
        check(p.returncode == 1 and p.stderr == b'index 4 expected 4 got 8\n', p)
    else:
        check(p.returncode == 0 and not p.stderr, p)
    return p.stdout


def artifacts():
    build = ModuleBuilder(work, check)
    src = fixture.read_text('ascii')
    for target in ('linux-x64', 'windows-x64'):
        build(src, 'check', target=target)
        invoke([cc, 'dev', 'check', '--export', fixture, '--json', '--target', target], work)
        app = build(src, target=target)
        obj = build(src, 'object', target=target)
        header = build(src, 'header', target=target)
        proof = build(src, 'proof', target=target)['exports'][0]
        body, pos = bytes.fromhex(proof['hex']), proof['offset']
        raw = inspect(fixture, target=target)
        leaf, = (f['machine']['leaf'] for f in json.loads(raw)['functions'] if f['name'] == proof['symbol'])
        check(proof['spec']['cases'] == 8 and app.read_bytes()[leaf['start']:leaf['end']] == body, proof)
        check(obj[pos:pos+len(body)] == body and proof['linkSymbol'].encode() in header, proof)
        if target == host:
            document = raw
            (work/'packet.o').write_bytes(obj)
            (work/'packet.h').write_bytes(header)
            answers = invoke([app], work).stdout
        wrong = src.replace('base+offsetof(Packet,length)', 'base+offsetof(Packet,sample)')
        for verb in ('check', 'build', 'object', 'header', 'proof'):
            failure = build(wrong, verb, 'S324', target)['contractFailure']
            check((failure['inputs'], failure['expected'], failure['actual']) == ([0], 4, 8), failure)

    include = export(document, 'layout.inc')
    check(oracle(work) == answers, answers)
    lines = include.splitlines(keepends=True)
    check(len(lines) == 12 and all(line.endswith(b'\n') and b'\r' not in line for line in lines), include)
    check([line.split(b',')[0] for line in lines] == sorted(line.split(b',')[0] for line in lines), include)
    bad = work/'mutant'
    bad.mkdir()
    (bad/'layout.inc').write_bytes(include.replace(b'PACKET_LENGTH, 4', b'PACKET_LENGTH, 8'))
    oracle(bad, expected_error=True)
    export(document, 'layout.inc', b'already exists')
    return document, include


def ordering(include):
    pieces = fixture.read_bytes().split(b'\n', 3)
    units = [work/(name+'.gy') for name in ('a', 'b', 'entry')]
    for unit, data in zip(units, pieces[1:]):
        unit.write_bytes(data+b'\n')
    for target in ('linux-x64', 'windows-x64'):
        for i, order in enumerate(permutations(units)):
            raw = inspect(*order, target=target)
            check(export(raw, f'{target}-{i}.inc') == include, order)


def boundaries():
    source = work/'wide.gy'
    source.write_text('struct Limit @layout {v:u8 @offset(9223372036854775806)} fn main()->unit{}')
    huge = export(inspect(source), 'large.inc')
    check(b'GYEOL_OFFSET_LIMIT_V, 9223372036854775806\n' in huge and
          b'GYEOL_SIZE_LIMIT, 9223372036854775807\n' in huge, huge)
    fields = ','.join(f'f{i}:u8' for i in reversed(range(16)))
    source.write_text(''.join(f'struct R{i} @layout {{{fields}}}\n' for i in reversed(range(128)))
                      + 'fn main()->unit{}')
    check(len(export(inspect(source), 'wide.inc').splitlines()) == 128*18, source)
    for decl, symbol in [
        ('struct A_B @layout {c:u8} struct A @layout {B_c:u8}', b'GYEOL_OFFSET_A_B_C'),
        ('struct Item @layout {id:u8, ID:u8}', b'GYEOL_OFFSET_ITEM_ID'),
        ('struct Type @layout {x:u8} struct TYPE @layout {y:u16}', b'GYEOL_SIZE_TYPE'),
    ]:
        source.write_text(decl+' fn main()->unit{}')
        export(inspect(source), 'collision.inc', b'duplicate symbol '+symbol)

    source.write_text('struct Wide @layout {x:u8 @offset(9223372036854775807)} fn main()->unit{}')
    export(inspect(source, error='S330'), 'overflow.inc', b'successful schema')
    source.write_bytes('// 결\n'.encode()+fixture.read_bytes().replace(b'24,8', b'20,8'))
    failure = inspect(source, error='S370')
    span = json.loads(failure)['span']
    check(source.read_bytes()[span['start']:span['end']] == b'20', span)
    export(failure, 'wrong-size.inc', b'successful schema')
    export(inspect(root/'examples/records.gy'), 'private.inc', b'no external layouts')


def malformed(raw):
    for old, new, error in [
        (b'"schema":1', b'"schema":2', b'successful schema'),
        (b'"schema":1', b'"schema":1,"schema":1', b'duplicate key'),
        (b'"Packet"', b'"Packet;ret"', b'bad identifier'),
        (b'"alignmentBytes":8', b'"alignmentBytes":0', b'invalid size'),
        (b'"offsetBytes":4', b'"offsetBytes":24', b'outside layout'),
        (b'"offsetBytes":4', b'"offsetBytes":"4"', b'invalid offsetBytes'),
        (b'"payloadBytes":24', b'"payloadBytes":9223372036854775808', b'invalid payloadBytes'),
    ]:
        check(old in raw, old)
        export(raw.replace(old, new, 1), 'invalid.inc', error)
    export(raw.rstrip()[:-1], 'truncated.inc', b'expected inspect JSON')


if __name__ == '__main__':
    if host != 'linux-x64':
        raise SystemExit('requires Linux x64 and GNU as')
    with TemporaryDirectory(dir=root/'build', prefix='layout-constants-') as temp:
        work = Path(temp)
        writer = work/'layout-constants'
        invoke([cc, 'dev', 'check-many', *sources, '--json'], work)
        invoke([cc, 'dev', 'build-many', '-o', writer, *sources], work)
        check(b'NEW.inc' in invoke([writer, '--help'], work).stdout, 'help')
        check(b'usage' in invoke([writer], work, 2).stderr, 'missing arguments')
        document, artifact = artifacts()
        ordering(artifact)
        boundaries()
        malformed(document)
    print(json.dumps(dict(passed=checks, permutationsPerTarget=6, oracle='C11 + GNU as')))
