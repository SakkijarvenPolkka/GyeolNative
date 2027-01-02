"""Exercise block-local diagnostics through the hosted and device CLIs."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix, dev_command, dev_success

HOSTED = ('linux-x64', 'windows-x64')
DEVICE = ('bare-x64', 'bare-arm64', 'bare-rv64', 'uefi-x64')
PREFIX = '\ufeff// 결 🌱\r\n'
CONTRACT = ('@spec {range0:0 42 result:add(x0,2)}\r\n'
            'fn offset_by_two(x:i64)->i64{return x+2;}\r\n')
LIVE = '''struct Item{n:i64}
fn get(v:[]u8)->i64{return v[0];}
fn main(n:i64)->i64{
    let root=bytes(4);
    var saved=Item(0);
    for i in 0..4 {
        let view=byte_slice(root,i,i+1);
        view[0]=38+i;
        if i<2 {let copy=get(view);continue;}
        if i==2 {let copy=get(view);saved=Item(copy);break;}
    }
    if n==0 {let unsafe=saved.n;return offset_by_two(unsafe);}
    return offset_by_two(root[2]);
}
'''


def cases():
    # Mark only the rejected use. Spelling, slot reuse and sibling scopes
    # must leave the ordinary S303 suggestion list intact.
    for body in (
        'if true{let x=2;}let y=1;let z=2;return |x|;',
        'if true{let tmp=3;}else{return |tmp|;}return 1;',
        'if true{var local=3;}|local|=7;return 1;',
        'if true{let data=[42];}return |data|[0];',
        'if true{let item=Item(2);}return |item|.n;',
        'if true{let line="ok";}return byte_len(|line|);',
        'let root=bytes(1);if true{let part=byte_slice(root,0,1);}return |part|[0];',
        'if true{vec items:i64;}return vec_len(|items|);',
        'if true{map totals:str,i64;}return |totals|["ok"];',
        'if true{let arg=2;}return offset_by_two(|arg|);',
        'for i in 0..3{}return |i|;',
    ):
        yield 'S303', 'out of scope', 'struct Item{n:i64}fn main()->i64{'+body+'}'
    yield 'S327', 'out of scope', 'fn main()->unit{if true{builder t;}append(|t|,"ok");}'
    yield 'S303', 'out of scope', '@unsafe fn main()->i64{if true{let b=bytes(1);}return addr(|b|);}'
    yield 'S303', 'unsafe block', 'fn main()->i64{|unsafe| {return 1;}}'
    yield 'S203', 'unsafe block', 'fn main()->i64{|@unsafe| {return 1;}}'
    yield 'S360', 'unsafe caller', 'fn main()->i64{return |f|(2);}@unsafe fn f(n:i64)->i64{return n;}'
    yield 'S360', 'unsafe caller', 'fn main()->unit{if false{|f|();}}@unsafe fn f()->unit{}'
    yield 'S360', 'Raw operations', 'fn main()->i64{let b=bytes(2);return |addr|(b);}'
    yield 'S360', 'Raw operations', 'fn main()->unit{let p=|ptr|(*u8,0);}'
    yield 'S360', 'Raw operations', 'fn main()->i64{return |asm|(x86_64,1,2){nop;};}'
    yield 'S360', 'raw type', 'fn main()->unit{let p:|*|u8=0;}'
    yield 'S334', 'byte view', 'fn main()->i64{let b=bytes(1);return |b|;}'
    yield 'S334', 'byte view', 'fn |f|(b:[]u8)->[]u8{return b;}fn main()->unit{}'
    yield 'S334', 'outer owner', 'struct R{v:vec[i64]}fn main()->unit{vec xs:i64;if true{let r=R(|xs|);}}'
    yield 'S304', 'mutable byte slice', 'fn main()->unit{let b=bytes(1);let r:[]u8=b;|r|[0]=1;}'
    # No false positives on an unrelated function, a future declaration,
    # a misspelled name, a live non-builder, a moved or a borrowed owner.
    yield 'S303', None, 'fn main()->i64{let other=1;return other;}fn f()->i64{return |other|;}'
    yield 'S303', None, 'fn main()->unit{let a=|later|;let later=2;}'
    yield 'S303', None, 'fn main()->unit{if |unsafe| {return;}}'
    yield 'S303', None, 'fn main()->i64{if true{let val=1;}return |vla|;}'
    yield 'S327', None, 'fn main()->unit{let t=42;append(|t|,"ok");}'
    yield 'S334', None, 'struct R{v:vec[i64]}fn main()->i64{vec v:i64;let r=R(v);return vec_len(|v|);}'
    yield 'S334', None, 'fn f(xs:mut vec[i64])->vec[i64]{return |xs|;}fn main()->unit{}'


def device_cases():
    start = 'fn main(a:i64,b:i64)->i64{'
    yield 'S303', 'out of scope', start+'if a>b{let v=a;}return |v|;}'
    yield 'S303', 'unsafe block', start+'|unsafe| {return a;}}'
    yield 'S360', 'unsafe caller', start+'return |f|(a);}@unsafe fn f(x:i64)->i64{return x;}'
    yield 'S362', 'freestanding', start+'let v=|bytes|(2);return v[0];}'
    yield 'S362', 'freestanding', start+'return a+b;}fn read(|buf|:[]u8)->i64{return buf[0];}'


def run(work, compiler, reference):
    unit = work/'unit.gy'
    output = work/('rejected'+suffix)
    stats = dict(rejections=0, noArtifact=0, referenceDiagnostics=0,
                 identicalArtifacts=0, checkedLeaves=0, executions=0, traps=0)

    def cli(*args, code=0, tool=compiler):
        return json.loads(invoke(dev_command(tool, *args) if tool == compiler else [tool, *args], work, code).stdout)

    def reject(target, code, hint, marked):
        hosted = target in HOSTED
        before, token, after = marked.split('|')
        prefix = (PREFIX+(CONTRACT if hosted else '')+before).encode()
        raw = prefix+token.encode()+after.encode()
        unit.write_bytes(raw)
        opts = ['--target', target]
        args = ['check', unit, '--json']
        first = cli(*args, *opts, code=1)
        assert first['code'] == code and first['offset'] == len(prefix), (marked, first)
        assert first['span'] == dict(start=len(prefix), end=len(prefix)+len(token.encode())), first
        assert (hint in first.get('hint', '') if hint else 'hint' not in first), (marked, first)
        if code == 'S303':
            assert first['symbol'] == token and first['auto_fix'] is False, first
            assert token not in [s['name'] for s in first['suggestions']], first
            if token == 'x':
                assert first['ambiguous'] and [s['name'] for s in first['suggestions']] == ['y', 'z']
        if reference:
            old = cli(*args, *opts, code=1, tool=reference)
            assert dict(old, hint=None) == dict(first, hint=None), (old, first)
            stats['referenceDiagnostics'] += 1
        report = cli(*args, '--fix-suggestions', *opts, code=1)
        assert report['diagnostics'][0] == first, report
        if hosted:
            assert cli('check', '--export', unit, '--json', *opts, code=1) == first
        for verb in (('build', 'object', 'header', 'proof') if hosted else ('build',)):
            assert cli(verb, unit, '-o', output, *opts, code=1) == first, (marked, verb)
            assert not output.exists() and unit.read_bytes() == raw
            stats['noArtifact'] += 1
        stats['rejections'] += 1

    for target in DEVICE:
        for case in device_cases():
            reject(target, *case)
    for target in HOSTED:
        for case in cases():
            reject(target, *case)
        opts = ['--target', target]
        unit.write_bytes((PREFIX+CONTRACT+LIVE).encode())
        assert cli('check', unit, '--json', *opts) == dev_success()
        assert cli('check', '--export', unit, '--json', *opts) == dev_success()
        product = {}
        for verb in ('build', 'object', 'header', 'proof'):
            path = work/(target+'-'+verb+suffix)
            assert cli(verb, unit, '-o', path, *opts) == dev_success()
            product[verb] = path.read_bytes()
            if reference:
                old = work/('old-'+path.name)
                assert cli(verb, unit, '-o', old, *opts, tool=reference) == {'ok': True}
                assert product[verb] == old.read_bytes(), (target, verb)
                stats['identicalArtifacts'] += 1
            if verb == 'build' and target == host:
                for n in ('0', '1'):
                    assert invoke([path, n], work).stdout.splitlines() == [b'42']
                    stats['executions'] += 1
        row, = json.loads(product['proof'])['exports']
        assert row['symbol'] == 'offset_by_two' and row['spec']['cases'] == 43
        assert row['linkSymbol'].encode() in product['header']
        graph = cli('inspect', unit, '--symbols', *opts)['functions']
        assert all('unsafe' not in f for f in graph)
        leaf, = [f['machine']['leaf'] for f in graph if f['name'] == row['symbol']]
        body = bytes.fromhex(row['hex'])
        assert body and product['object'][row['offset']:row['offset']+len(body)] == body
        assert product['build'][leaf['start']:leaf['end']] == body
        stats['checkedLeaves'] += 1

    # Recover an expired name, an unrelated unknown and a raw operation
    # without leaking the first hint across statements or source files.
    entry = work/'entry.gy'
    entry.write_bytes(b'fn main()->unit{}')
    unit.write_bytes((PREFIX+'fn f()->unit{if true{let a=1;}let b=a;let c=missing;let d=addr(a);}').encode())
    multi = ['check-many', entry, unit, '--json']
    errors = cli(*multi, '--fix-suggestions', code=1)['diagnostics']
    assert [d['code'] for d in errors] == ['S303', 'S303', 'S360'], errors
    assert all(d['fileIndex'] == 2 for d in errors)
    assert 'out of scope' in errors[0]['hint'] and 'hint' not in errors[1]
    assert 'Raw operations' in errors[2]['hint']
    assert errors[0] == cli(*multi, code=1) == cli('build-many', '-o', output, entry, unit, code=1)
    assert not output.exists()
    stats['noArtifact'] += 1

    unit.write_bytes((PREFIX+CONTRACT+LIVE.replace('offset_by_two(root[2])', 'get(byte_slice(root,4,4))')).encode())
    trap = work/('trap'+suffix)
    assert cli('build', unit, '-o', trap) == dev_success()
    result = invoke([trap, '1'], work, 2)
    assert not result.stdout and result.stderr.startswith(b'R007 '), result
    stats['traps'] += 1
    stats['passed'] = stats['rejections'] + stats['checkedLeaves'] + stats['traps']
    return stats


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--reference', type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(dir=root/'build', prefix='block-diagnostics-') as folder:
        print(json.dumps(dict(host=host, **run(Path(folder), args.compiler.resolve(),
                                              args.reference and args.reference.resolve()))))
