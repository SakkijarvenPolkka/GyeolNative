"""Recover failed let/var constructors without suppressing valid move errors."""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

NATIVE = Path(__file__).resolve().parents[1]
WIN = sys.platform == 'win32'
COMPILER = NATIVE / 'build' / ('gyeol.exe' if WIN else 'gyeol-linux-x64')
ENV = {'PATH': ''}
if WIN:
    ENV.update({k: os.environ[k] for k in ('SystemRoot', 'windir') if k in os.environ})


def require(ok, note):
    if not ok:
        raise AssertionError(note)


def reject(compiler, folder, *args):
    result = subprocess.run([compiler, 'dev', *args], input=b'', env=ENV, cwd=folder,
                            capture_output=True, timeout=45)
    require(result.returncode == 1 and not result.stderr,
            (args, result.returncode, result.stdout[:240], result.stderr[:240]))
    value = json.loads(result.stdout)
    require(value.get('ok') is False, value)
    return value


def expected_spans(marked):
    """Remove [Snnn|token] annotations and measure each half-open UTF-8 span."""
    raw = bytearray()
    spans = []
    last = 0
    for match in re.finditer(r'\[(S\d{3})\|([^]]*)\]', marked):
        raw.extend(marked[last:match.start()].encode())
        code, token = match.groups()
        start = len(raw)
        raw.extend(token.encode())
        spans.append(dict(code=code, token=token, start=start, end=len(raw)))
        last = match.end()
    raw.extend(marked[last:].encode())
    return bytes(raw), spans


def cases():
    prefix = '''struct S{xs:vec[i64],n:i64}
struct P{a:vec[i64],b:vec[i64]}
struct R{a:vec[i64],m:map[str,i64],n:i64}
fn main()->i64{
// 새 컬렉션
vec v:i64;
'''
    for name, body in [
        ('bad_scalar',
         'let h=S(v,[S305|true]);vec_push(v,42);let n=vec_len(v);return v[0];'),
        ('two_owners',
         'map m:str,i64;var h=R(v,m,[S305|true]);m["ok"]=42;vec_push(v,1);return m["ok"];'),
        ('duplicate_move',
         'let h=P(v,[S334|v]);return vec_len(v);'),
        ('annotation',
         'let h:i64=[S305|S(v,1)];return vec_len(v);'),
        ('duplicate_local',
         'let h=1;let [S302|h]=S(v,0);return vec_len(v);'),
        ('prior_move',
         'vec w:i64;let ok=S(w,1);let h=S(v,[S305|true]);_=vec_len(v);return vec_len([S334|w]);'),
        ('previous_owner_stays_moved',
         'let ok=S(v,1);let h:i64=[S305|true];return vec_len([S334|v]);'),
        ('invalid_arity',
         'let h=P(v[S307|]);return vec_len(v);'),
        ('two_recoveries',
         'let h=S(v,[S305|true]);let g=P(v,[S334|v]);let s=S(v,2);return vec_len([S334|v]);'),
        ('already_moved_as_second_field',
         'vec w:i64;let keep=S(w,3);let bad=P(v,[S334|w]);_=vec_len(v);return vec_len([S334|w]);'),
    ]:
        yield name, prefix + body + '}'

    # The final field fails after all 15 ownership transfers. Recovery must
    # skip the declaration without exhausting the diagnostic limit.
    fields = ','.join('f%d:vec[i64]' % i for i in range(15))
    vecs = ''.join('vec v%d:i64;' % i for i in range(15))
    args = ','.join('v%d' % i for i in range(15))
    uses = ''.join('_=vec_len(v%d);' % i for i in range(15))
    yield 'fifteen_owners', ('struct W{' + fields + ',n:i64}fn main()->i64{' + vecs +
                             'let a=W(' + args + ',[S305|true]);' + uses + 'return 0;}')


def run(compiler, folder):
    results = []
    for name, marked in cases():
        f = folder / (name + '.gy')
        raw, expected = expected_spans(marked)
        f.write_bytes(raw)
        first = reject(compiler, folder, 'check', f, '--json')
        report = reject(compiler, folder, 'check', f, '--json', '--fix-suggestions')
        image = folder / (name + ('.exe' if WIN else '.bin'))
        failure = reject(compiler, folder, 'build', f, '-o', image)
        require(not image.exists() and failure == first == report['diagnostics'][0], (name, first, report))
        require(report['limitReached'] is False and report['recovery'] == 'statement-or-function', name)
        spans = []
        for d in report['diagnostics']:
            start, end = d['span']['start'], d['span']['end']
            require(0 <= start <= end <= len(raw), (name, d))
            if d['code'] == 'S307':
                require(start == end and raw[start:start+1] == b')' and d['argIndex'] == 2, (name, d))
            spans.append(dict(code=d['code'], token=raw[start:end].decode(), start=start, end=end))
        require(spans == expected, (name, spans, expected))
        results.append(dict(name=name, sourceSha256=hashlib.sha256(raw).hexdigest(),
                            diagnostics=spans, noArtifact=True))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=COMPILER)
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    compiler = args.compiler.resolve()
    with TemporaryDirectory(dir=NATIVE/'build', prefix='owner-recovery-') as folder:
        rows = run(compiler, Path(folder))
    summary = dict(host='windows-x64' if WIN else 'linux-x64',
                   compiler=hashlib.sha256(compiler.read_bytes()).hexdigest(),
                   passed=len(rows), rejectedBuilds=len(rows))
    if args.report:
        with args.report.open('x', encoding='utf8') as out:
            json.dump(dict(summary, cases=rows), out, indent=2)
            out.write('\n')
    print(json.dumps(summary))


if __name__ == '__main__':
    main()
