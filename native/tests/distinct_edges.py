"""Independent CLI cases for distinct integers, diagnostics and checked arrays."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root, suffix


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def span(text, item):
    s = item['span']
    raw = text.encode()
    require(0 <= s['start'] <= s['end'] <= len(raw), item)
    return raw[s['start']:s['end']].decode()


def compile_one(source, verb='build', code=''):
    return builder(source, verb, code, compiler=compiler)


def cli(*args, status=0):
    return json.loads(invoke([compiler, *args], work, status).stdout)


def reject(text, code, token):
    info = compile_one(text, 'check', code)
    assert info['offset'] == info['span']['start'] and span(text, info) == token, info
    assert compile_one(text, 'build', code) == info, info
    return info


def run(image, want, *args):
    result = invoke([image, *map(str, args)], work).stdout.splitlines()
    assert result == [str(n).encode() for n in want], (args, want, result)


prefix = '\ufeff// 결 🌱\r\ndistinct Count=i64;distinct Total=i64;\r\n'
locals_ab = 'let valA=Count(1);let valB=Total(2);'
functions = 'fn makeA()->Count{return Count(1);}fn makeB()->Total{return Total(2);}'


def ranking(info, bad, known):
    stem = bad[:-1]
    expected = [(stem+'B', True), (stem+'A', False)] if known else [(stem+'A', None), (stem+'B', None)]
    assert info['symbol'] == bad and info['auto_fix'] is False and info['ambiguous'] is True, info
    assert info.get('expected') == ('Total' if known else None), info
    assert info['suggestions'] == [dict(name=n, compatible=c, distance=1) for n, c in expected], info


def suggestion(expr, known, invalid_order=False):
    text = prefix+'fn main()->unit{'+locals_ab+'let r='+expr+';}'+functions
    name, code = ('valZ', 'S303') if 'valZ' in expr else ('makeZ', 'S306')
    info = reject(text, code, name)
    src = work/'unit.gy'
    report = cli('check', src, '--json', '--fix-suggestions', status=1)
    assert report['diagnostics'] == [info] and src.read_bytes() == text.encode(), report
    ranking(info, name, known)
    better = text.replace(name, name[:-1]+'B')
    if known:
        run(compile_one(better), [])
        mismatch = compile_one(text.replace(name, name[:-1]+'A'), 'build', 'S305')
        assert {mismatch['expected'], mismatch['actual']} == {'Count', 'Total'}, mismatch
    if invalid_order:
        mismatch = compile_one(better, 'build', 'S305')
        assert (mismatch['expected'], mismatch['actual']) == ('i64', 'Total'), mismatch


def qualified():
    lib, main = work/'math.gy', work/'entry.gy'
    lib.write_bytes(('module math;'+functions).encode())
    text = '\ufeff// 🐿\r\nimport math;distinct Count=i64;distinct Total=i64;\r\n'
    text += 'fn main()->unit{let r=math.makeZ()!=math.makeB();}'
    main.write_bytes(text.encode())
    info = cli('check-many', lib, main, '--json', status=1)
    assert info['fileIndex'] == 2 and info['code'] == 'S306' and span(text, info) == 'makeZ', info
    ranking(info, 'makeZ', True)
    # A module qualifier cannot name a global constructor. Nor may a
    # declaration from an unimported module determine a local suggestion.
    main.write_bytes(text.replace('math.makeB()', 'math.Total(2)').encode())
    ranking(cli('check-many', lib, main, '--json', status=1), 'makeZ', False)
    hidden = text.replace('import math;', '').replace('let r=math.makeZ()', locals_ab+'let r=valZ')
    main.write_bytes(hidden.encode())
    ranking(cli('check-many', lib, main, '--json', status=1), 'valZ', False)
    main.write_bytes(text.replace('makeZ', 'makeB').encode())
    out = work/('joined'+suffix)
    cli('build-many', '-o', out, lib, main)
    run(out, [])


def discard():
    start = prefix+'fn tick()->Count{print(7);return Count(1);}fn main()->unit{'
    info = reject(start+'i64(tick());}', 'S317', 'i64')
    assert 'discard' in info['hint'], info
    reject(start+'i64;}', 'S203', 'i64')
    reject(start+'_=i64(7);}', 'S204', '7')
    run(compile_one(start+'_=i64(tick());}'), [7])


def legacy():
    for decl in ('', 'struct Record{x:i64}'):
        reject(decl+'fn main()->unit{i64(1);}', 'S203', 'i64')
        text = decl+'fn main()->unit{let valA=1;let valB=2;let same=valZ==valB;}'
        ranking(reject(text, 'S303', 'valZ'), 'valZ', False)


def recovery():
    start = prefix+'fn main()->unit{'+locals_ab+'\r\n'
    src = work/'recovery.gy'

    def report(body):
        text = start+body+'}'+functions
        src.write_bytes(text.encode())
        data = cli('check', src, '--json', '--fix-suggestions', status=1)
        assert src.read_bytes() == text.encode() and not data['complete'], data
        assert cli('check', src, '--json', status=1) == data['diagnostics'][0], data
        return text, data

    text, data = report('let first=valZ==valB;i64(valB);let second=valZ<valA;let third=makeZ()==makeB();')
    ds = data['diagnostics']
    assert [d['code'] for d in ds] == ['S303', 'S317', 'S303', 'S306'], ds
    assert [span(text, d) for d in ds] == ['valZ', 'i64', 'valZ', 'makeZ'], ds
    ranking(ds[0], 'valZ', True)
    ranking(ds[2], 'valZ', False)
    ranking(ds[3], 'makeZ', True)
    # Keep the existing recovery limit and never skip past an unmatched delimiter.
    _, data = report('i64(valB);'*17)
    assert data['limitReached'] and len(data['diagnostics']) == 16, data
    offsets = [d['offset'] for d in data['diagnostics']]
    assert offsets == sorted(set(offsets)), offsets
    _, data = report('i64(valB;let second=valZ<valA;')
    assert [d['code'] for d in data['diagnostics']] == ['S317'], data


def calls(count):
    # Both sequences strictly increase, so swapping any two arguments changes the dot product.
    types = ['D'+str(i) for i in range(count)]
    values = [7+11*i for i in range(count)]
    decl = ''.join(f'distinct {t}=i64;' for t in types)
    terms = '+'.join(f'i64(x{i})*{i+1}' for i in range(count))
    formals = ','.join(f'x{i}:{t}' for i, t in enumerate(types))
    body = f'fn sum({formals})->D0{{return D0({terms});}}'
    args = [f'{t}({v})' for t, v in zip(types, values)]
    bindings = ''.join(f'let p{i}={a};' for i, a in enumerate(args))
    direct = [f'p{i}' for i in range(count)]
    start = decl+body+'fn main()->unit{'+bindings

    def call(actual):
        return 'print(i64(sum('+','.join(actual)+')));'

    text = start+call(direct)+call(args)+'}'
    want = sum(i*v for i, v in enumerate(values, 1))
    compile_one(text, 'check')
    run(compile_one(text), [want, want])
    fn = cli('query', work/'unit.gy', '--function', 'sum')['symbol']
    assert fn['result'] == 'D0' and [p['type'] for p in fn['parameters']] == types, fn
    for i in range(count):
        other = (i+1) % count
        for original, replacement in ((direct, direct[other]), (args, f'{types[other]}({values[i]})')):
            wrong = original.copy()
            wrong[i] = replacement
            info = reject(start+call(wrong)+'}', 'S305', replacement)
            assert (info['symbol'], info['argIndex'], info['expected'], info['actual']) == (
                'sum', i+1, types[i], types[other]), info


def arithmetic():
    text = prefix+'distinct Byte=u8;distinct Word=u16;distinct Large=u32;'
    text += ('fn step(x:Count,b:Byte,w:Word,n:Large)->Total{'
             'return Total(i64(x)*i64(b)+i64(w)-i64(n));}'
             'fn main(n:i64)->i64{let t=step(Count(n),Byte(255),Word(65535),Large(0xffffffff));'
             'assert(t==Total(i64(t)));assert(t!=Total(i64(t)+1));return i64(Count(i64(t)));}')
    image = compile_one(text)
    for n in (-2**63, -2**63+1, -1, 0, 1, 2**63-2, 2**63-1):
        want = (n*255+65535-4294967295+2**63) % 2**64 - 2**63
        run(image, [want], n)


values = [7, -2, 14, 42]
array_start = (prefix+'fn main(n:i64)->i64{var xs=[7,-2,14,42];'
               'let pos=Count(n);let d=Total(-13);\r\n')


def arrays(body, fault, expected):
    text = array_start+body+'}'
    compile_one(text, 'check')
    image = compile_one(text)
    for i, value in enumerate(values):
        run(image, [expected(value)], i)
    # All positions in the final source line are ASCII, including the bracket or call.
    location = f'R007 {text.count(chr(10))+1}:{body.index(fault)+1} '.encode()
    for i in (-2**63, -1, len(values), 2**63-1):
        result = invoke([image, str(i)], work, 2)
        assert not result.stdout and result.stderr.startswith(location), (i, location, result)


def no_implicit(stmt, token, actual, arg=None):
    info = reject(array_start+stmt+'return 0;}', 'S305', token)
    assert (info['expected'], info['actual'], info['argIndex']) == ('i64', actual, arg), info


def indices():
    bases = ['i64', 'u8', 'u32', 'u16']*16
    decl = ''.join(f'struct Row{i}{{n:i64}}distinct Level{i}={b};' for i, b in enumerate(bases))
    body = 'fn keep(x:Level63)->Level63{return x;}fn main()->i64{return i64(keep(Level63(65535)));}'
    text = decl+body
    run(compile_one(text), [65535])
    view = cli('inspect', work/'unit.gy', '--symbols', '--json')
    assert view['schema'] == 1 and len(view['distinctTypes']) == len(view['structs']) == 64
    for i, b in enumerate(bases):
        typed, record = view['distinctTypes'][i], view['structs'][i]
        assert (typed['index'], typed['name'], typed['base']) == (i, f'Level{i}', b), typed
        assert span(text, typed) == f'distinct Level{i}={b};', typed
        assert (record['index'], record['name']) == (i, f'Row{i}'), record
    run(compile_one(decl+'distinct Extra=i64;'+body), [65535])
    reject(decl+'distinct Extra=i64;distinct Extra=i64;'+body, 'S328', 'Extra')
    info = reject(text.replace('Level63(65535)', 'Level59(65535)'), 'S305', 'Level59(65535)')
    assert (info['expected'], info['actual']) == ('Level63', 'Level59'), info


def cache_identity():
    text = prefix+'fn keep(x:Count)->Count{return x;}fn main()->i64{return i64(keep(Count(7)));}'
    src, cache = work/'input.gy', work/'history.gic'
    src.write_bytes(text.encode())
    def cached(label, status=0):
        out = work/(label+suffix)
        data = cli('build', src, '-o', out, '--incremental', cache, status=status)
        if status:
            assert not out.exists() and data['code'] == 'S305', data
            return data
        run(out, [7])
        return data['incremental']['cache']
    assert cached('first') == 'written'
    prior = cache.read_bytes()
    src.write_bytes(text.replace('keep(Count(7))', 'keep(Total(7))').encode())
    err = cached('bad', 1)
    assert (err['expected'], err['actual']) == ('Count', 'Total') and cache.read_bytes() == prior, err
    src.write_bytes(text.encode())
    assert cached('restored') == 'hit'


def cases():
    for expr in ('valZ==valB', 'valB==valZ', 'makeZ()!=valB', 'valB!=makeZ()', 'valZ!=makeB()',
                 'valZ==Total(i64(valB))', 'makeZ()==makeB()', 'valZ==valB&&true', 'false||valZ==valB'):
        yield expr, suggestion, expr, True
    for op in ('<', '>', '<=', '>='):
        expr = 'valZ'+op+'valB'
        yield expr, suggestion, expr, False, True
    for expr in ('valZ==valB+1', 'valZ==valB[0]', 'valZ==valB.n', 'valZ==-valB',
                 '!valZ==valB', '~valZ==valB', 'valZ==missing()', 'valZ==makeB()+1', 'valZ==valB()',
                 'valZ==makeB(', 'valZ==Total(2)[0]'):
        yield expr, suggestion, expr, False
    yield 'qualified', qualified
    yield 'ordinary diagnostics', legacy
    yield 'discard', discard
    yield 'bounded recovery', recovery
    for n in (4, 5, 8, 9, 17):
        yield f'parameters {n}', calls, n
    yield 'wrapped arithmetic', arithmetic
    yield 'read', arrays, 'return i64(Total(xs[i64(pos)]));', '[', lambda v: v
    yield 'write', arrays, 'let saved=xs;xs[i64(pos)]=i64(d);return saved[i64(pos)]*100+xs[i64(pos)];', '[', lambda v: v*100-13
    yield 'replace', arrays, 'let ys=array_replace(xs,i64(pos),i64(d));return ys[i64(pos)]*100+xs[i64(pos)];', 'array_replace', lambda v: v-1300
    for args in [('let z=xs[pos];', 'pos', 'Count'), ('xs[pos]=i64(d);', 'pos', 'Count'),
                 ('xs[i64(pos)]=d;', 'd', 'Total'), ('let y=array_replace(xs,pos,1);', 'pos', 'Count', 2),
                 ('let y=array_replace(xs,i64(pos),d);', 'd', 'Total', 3),
                 ('let z=array_contains(xs,d);', 'd', 'Total', 2),
                 ('let z=array_find(xs,d);', 'd', 'Total', 2), ('let x=[pos;0];', 'pos', 'Count'),
                 ('let x=[i64(pos),pos];', 'pos', 'Count'), ('let x=[d,d];', 'd', 'Total')]:
        yield args[0], no_implicit, *args
    yield 'interleaved declarations', indices
    yield 'same-width cache edit', cache_identity


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Assertions required')
    parser = argparse.ArgumentParser()
    parser.add_argument('--compiler', type=Path, default=cc)
    compiler = parser.parse_args().compiler.resolve()
    failures, passed = [], 0
    with TemporaryDirectory(prefix='distinct-edges-', dir=root/'build') as folder:
        work = Path(folder)
        builder = ModuleBuilder(work, require)
        for name, test, *args in cases():
            try:
                test(*args)
                passed += 1
            except AssertionError as error:
                failures.append(dict(case=name, detail=str(error)[:600]))
    print(json.dumps(dict(host=host, passed=passed, failed=len(failures), failures=failures)))
    sys.exit(int(bool(failures)))
