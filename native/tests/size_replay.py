"""Size replay must preserve calls, traps, binding resolution and the final limit."""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, root, invoke, suffix, win


def exercise(compiler, work):
    checks = 0
    newline = b'\r\n' if win else b'\n'
    src = work/'discard.gy'
    # Distinct total operations, boolean short circuit and high words.
    # Each group alone emits far more than a single zeroing instruction.
    closed = ('_=(3000000000+9000000000)*7; _=3.25*2.5; '
              '_=!false && 5<6; _=~(-13); _=7<<66;\n')*3000
    effect = '''fn log(n:i64)->i64 { print(n); return n+1; }
fn main(n:i64)->i64 {
    _=log(40);
    _=log(n);
    _=311/n;
    _=5%(n-1);
    let buf=bytes(4);
    _=buf[n];
'''
    tail = '''    var _=33;
    _=40;
    return _+n;
}
'''
    # Padding follows every observable site, keeping diagnostic positions
    # identical. Compare with execution of the small program as a control.
    runs = []
    for i, padding in enumerate(('', closed)):
        src.write_text(effect+padding+tail, encoding='ascii')
        exe = work/('run'+str(i)+suffix)
        assert json.loads(invoke([compiler,'dev','check',src,'--json'],work).stdout)['ok']
        assert json.loads(invoke([compiler,'dev','build',src,'-o',exe],work).stdout)['ok']
        current = []
        for n, code in [(2,None),(0,b'R001 5:10'),(1,b'R001 6:8'),(4,b'R007 8:10')]:
            proc = invoke([exe,str(n)],work,2 if code else 0)
            expected = b'40'+newline+str(n).encode()+newline
            if code:
                assert proc.stdout == expected and proc.stderr.startswith(code+b' '), proc
            else:
                assert proc.stdout == expected+b'42'+newline and not proc.stderr, proc
            current.append((proc.returncode,proc.stdout,proc.stderr))
            checks += 1
        runs.append(current)
    assert runs[0] == runs[1]
    checks += 1

    # A large body must preserve every call, type and name check.
    def calls(count):
        return ('fn log(x:i64)->i64 {print(x);return x;}\n'
                'fn main(x:i64)->i64 {var n=x;\n'+closed+'n=log(n);'*count+'return n;}\n')

    # The call count alone is not the budget. Keep the large but valid
    # workload and execute it to check that replay kept every argument.
    src.write_text(calls(10000), encoding='ascii')
    many = work/('many'+suffix)
    invoke([compiler,'dev','build',src,'-o',many], work)
    assert invoke([many,'42'],work).stdout == (b'42'+newline)*10001
    checks += 1

    # A direct rel32 call alone uses five bytes, excluding argument setup.
    oversized = (128 << 10)//5+1
    src.write_text(calls(oversized), encoding='ascii')
    large = work/('large'+suffix)
    invoke([compiler,'dev','build',src,'-o',large], work)
    assert invoke([large,'42'],work).stdout == (b'42'+newline)*(oversized+1)
    checks += 1
    for case, (body, issue) in enumerate([('_=42+false;', 'S305'), ('_=missing;', 'S303')]):
        src.write_text('fn log(x:i64)->i64 {print(x);return x;}\n'
                       'fn main(x:i64)->i64 {var n=x;\n'+closed+body+'return n;}\n',
                       encoding='ascii')
        path = work/(f'invalid{case}'+suffix)
        for verb, args in [('check',['--json']),('build',['-o',path])]:
            bad = invoke([compiler,'dev',verb,src,*args],work,1)
            reply = json.loads(bad.stdout)
            assert not reply['ok'] and reply['code'] == issue and not path.exists(), reply
            checks += 1
    return checks


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    options = parser.parse_args()
    with TemporaryDirectory(prefix='size-replay-', dir=root/'build') as tmp:
        print(json.dumps(dict(passed=exercise(options.compiler.resolve(), Path(tmp)))))
