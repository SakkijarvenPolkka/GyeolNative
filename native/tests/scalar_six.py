"""Exercise all SysV integer arguments, including the Windows stack adapter."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coff import validate_coff
from scalar_arity_diagnostics import MACHINE, MODES, Suite, TARGETS, WRITERS
from variants import cc, host, invoke, root, suffix

DOT = (root/'examples/scalar_six.gy').read_text('ascii')
LO, HI = -(1 << 63), (1 << 63)-1


def unit(n, ref, body, bounds='0 1', name='probe'):
    fields = ' '.join(f'range{i}:{bounds}' for i in range(n))
    params = ','.join(x+':i64' for x in 'abcdef'[:n])
    return f'@spec {{{fields} result:{ref}}}\nfn {name}({params})->i64{{{body}}}\n'


def test(suite, checker):
    def replay(files, error=None):
        args = [checker, files['proof'].name, '--object', files['object'].name]
        reply = json.loads(invoke(args, suite.work, int(bool(error))).stdout)
        if error:
            assert reply['reason'] == error, reply
        else:
            assert reply['ok'] and reply['objectCompared'], reply
        suite.counts['replayed'] += 1
        return reply

    def export(text, target, expected=None, standalone=True):
        files = {}
        for mode in ('check', 'export', *WRITERS):
            _, files[mode] = suite.run(text, target, mode)
        doc = json.loads(files['proof'].read_bytes())
        header = files['header'].read_text('ascii')
        raw = files['object'].read_bytes()
        if target == 'windows-x64':
            validate_coff(raw, doc, header)
        for row in doc['exports']:
            code = bytes.fromhex(row['hex'])
            off = row['offset']
            assert raw[off:off+len(code)] == code and code in files['build'].read_bytes()
            assert row['linkSymbol'] in header
            for r in row['inputRanges']:
                assert f"(uint64_t)gyeol_a{r['argument']}" in header
        if target == host and expected is not None:
            assert int(invoke([files['build']], suite.work).stdout) == expected
            suite.counts['executed'] += 1
        if standalone:
            report = replay(files)
            assert [e['cases'] for e in report['exports']] == [e['spec']['cases'] for e in doc['exports']]
        return files, doc

    _, bare = suite.run(DOT.split('fn main')[0], 'bare-x64', 'proof')
    bare_row, = json.loads(bare.read_bytes())['exports']
    assert bare_row['spec']['grid'] == [2]*6 and len(bare_row['inputRanges']) == 6
    for target in TARGETS:
        files, doc = export(DOT, target, 32)
        row, = doc['exports']
        assert row['hex'] == bare_row['hex'] and row['arithmetic'] == 'polynomial'
        assert row['spec']['grid'] == [2]*6 and row['spec']['cases'] == 64
        assert [r['argument'] for r in row['inputRanges']] == list(range(6))
        row['spec']['result'] = row['spec']['result'].replace('x5', 'x4')
        files['proof'].write_text(json.dumps(doc), encoding='ascii')
        counter = replay(files, 'spec_mismatch')
        ax, ay, az, bx, by, bz = counter['inputs']
        assert counter['actual'] == ax*bx + ay*by + az*bz != counter['expected']
        assert counter['expected'] == ax*bx + ay*by + az*by

        # A wide literal in the previous export must not obscure x4/x5.
        old = unit(1, 'add(x0,100000)', 'return a+100000;', name='wide')
        five = unit(5, 'min(x0,x4)', 'if a<e {return a;} return e;', name='fifth')
        # Keep all inputs live across multiplies. Scratch must avoid R8/R9.
        six = unit(6, 'add(mul(add(mul(add(x0,1),add(x1,2)),mul(add(x2,3),add(x3,4))),'
                   'add(x4,x5)),add(add(add(x0,x1),add(x2,x3)),add(x4,x5)))',
                   'return ((a+1)*(b+2)+(c+3)*(d+4))*(e+f)+a+b+c+d+e+f;')
        main = 'fn main()->i64{return probe(1,0,1,0,1,0)+fifth(1,0,0,0,1);}\n'
        _, doc = export(old + five + six + main, target, 24)
        assert [r['spec']['cases'] for r in doc['exports']] == [2, 32, 64]

        # A final-argument fault must retain all earlier inputs in order.
        for n in (5, 6):
            ref = f'div(0,sub(1,x{n-1}))'
            text = unit(n, ref, 'return 0;') + 'fn main()->i64{return 0;}'
            for mode in ('check', 'export', *WRITERS):
                doc, _ = suite.run(text, target, mode, 'S324')
                f = doc['contractFailure']
                assert (f['reason'], f['inputs']) == ('spec_domain', [0]*(n-1)+[1]), doc
            axis = n-1
            missing = text.replace(f'range{axis}:0 1 ', '')
            suite.reject(missing, target, 'S353', 'abcdef'[axis]+':i64', MODES,
                         detail=('no @spec range', f'range{axis}:'))
        xor = unit(6, 'bxor(x4,x5)', 'return e^f;', f'{LO} {HI}')
        xor += 'fn main()->i64{return probe(0,0,0,0,42,17);}'
        _, doc = export(xor, target, 59)
        assert doc['exports'][0]['arithmetic'] == 'bitvector'
        bad, _ = suite.run(xor.replace('e^f', 'e|f'), target, 'object', 'S324')
        f = bad['contractFailure']
        a, b, c, d, e, last = f['inputs']
        assert f['reason'] == 'spec_mismatch' and f['actual'] == e | last != f['expected'] == e ^ last

        # No reference graph here. Exercise the application wrapper, the
        # distinct high arguments and both runtime precondition checks.
        static = MACHINE.replace(' }', ' range4:-100 100 range5:-100 100 }')
        static += 'fn dot3' + DOT.split('fn dot3', 1)[1].split('fn main')[0]
        static += 'fn main(e:i64,f:i64)->i64{return dot3(1,2,3,4,e,f);}'
        files, doc = export(static, target, standalone=False)
        row, = doc['exports']
        assert row['arithmetic'] == 'unverified'
        assert [r['argument'] for r in row['inputRanges']] == [4, 5]
        if target == host:
            exe = files['build']
            assert int(invoke([exe, '5', '6'], suite.work).stdout) == 32
            for args in (['101', '0'], ['0', '-101']):
                assert invoke([exe, *args], suite.work, 2).stderr.startswith(b'R008 ')
            suite.counts['executed'] += 3

        values = [f'v{i}' for i in range(12)]
        pressure = MACHINE + 'fn live(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64)->i64{'
        pressure += ''.join(f'let {v}=a*{7*i+2}+b;' for i, v in enumerate(values))
        pressure += 'return ' + '+'.join(values) + '-' + '*'.join(values) + ';}'
        # Splitting shared pure recipes fits the register file. Enforce
        # the original size contract against all inserted instructions.
        bad, _ = suite.run(pressure, target, 'proof', 'S324')
        failure = bad['contractFailure']
        assert failure['reason'] == 'max_bytes' and failure['actual'] > failure['limit'] == 64


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    if not __debug__:
        parser.error('enable assertions')
    compiler = parser.parse_args().compiler.resolve(strict=True)
    with TemporaryDirectory() as folder:
        work = Path(folder)
        checker = work / ('checker'+suffix)
        invoke([compiler, 'dev', 'build', root/'verify_scalar.gy', '-o', checker], work)
        suite = Suite(compiler, work)
        test(suite, checker)
        print(json.dumps(dict(passed=sum(suite.counts.values()), host=host, **suite.counts)))
