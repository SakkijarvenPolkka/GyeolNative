"""F4. Check the array help and the existing struct element restriction."""
from argparse import ArgumentParser
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = sys.platform == 'win32'
COMPILER = ROOT / 'build' / ('gyeol.exe' if WINDOWS else 'gyeol-linux-x64')


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=COMPILER)
    cc = parser.parse_args().compiler.resolve(strict=True)
    with TemporaryDirectory(prefix='array-help-') as folder:
        def invoke(*args, code=0):
            p = subprocess.run(args, input=b'', capture_output=True, cwd=folder, timeout=30)
            require(p.returncode == code and not p.stderr, (args, p.returncode, p.stdout, p.stderr))
            return p.stdout

        line = invoke(cc, 'explain', 'array')
        ending = b'\r\n' if WINDOWS else b'\n'
        require(line.splitlines(keepends=True) == [line] and line.endswith(ending), line)
        require(b'Struct elements must have only scalar fields.' in line, line)
        description, sep, example = line.partition(b'fn main()')
        require(sep and b'array_replace' in description and b'R007' in description, line)
        source = Path(folder) / 'sample.gy'
        output = Path(folder) / 'sample.exe'
        source.write_bytes(sep + example)
        require(json.loads(invoke(cc, 'build', source, '-o', output)) == {'ok': True}, line)
        require(invoke(output) == b'9' + ending, example)

        cases = {
            'scalar': 'struct Row{x:i64,y:bool} fn main()->i64{let a:[Row;2]=[Row(42,true);2];return a[1].x;}',
            'owner': 'struct Box{xs:vec[i64]} fn main()->i64{vec v:i64;vec_push(v,42);let b=Box(v);return b.xs[0];}',
            'vector-array': 'struct Box{xs:vec[i64]} fn test(v:[Box;1])->i64{return 0;} fn main()->i64{return 42;}',
            'map-array': 'struct Box{xs:map[str,i64]} fn test(v:[Box;1])->i64{return 0;} fn main()->i64{return 42;}',
        }
        results = {}
        for name, text in cases.items():
            source.write_text(text, encoding='ascii')
            rejected = name in ('vector-array', 'map-array')
            doc = json.loads(invoke(cc, 'check', source, '--json', code=int(rejected)))
            require(doc['ok'] is (not rejected), (name, doc))
            if rejected:
                require(doc['code'] == 'S334', (name, doc))
            results[name] = doc.get('code', 'ok')
        print(json.dumps(dict(check='F4', help='ok', example=9, types=results, commands=7)))


if __name__ == '__main__':
    main()
