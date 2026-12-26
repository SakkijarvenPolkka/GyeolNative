"""Transform checked old source and compare both programs under a trusted compiler."""
import argparse
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root/'bootstrap'))
from migrate import migrate

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--previous', required=True, type=Path)
args = parser.parse_args()
old = args.previous.resolve()
suffix = '.exe' if sys.platform == 'win32' else ''
cc = root/'build'/('gyeol.exe' if suffix else 'gyeol-linux-x64')
checks = 0

with TemporaryDirectory(dir=root/'build') as folder:
    work = Path(folder)
    source = work/'before'
    dest = work/'after'
    parts = [Path('src/app.gy'), Path('lib/app.gy')]
    units = [source/p for p in parts]
    for unit in units:
        unit.parent.mkdir(parents=True)
    units[0].write_bytes("""// 결. Leave v += 3 and else if in this comment.
fn index()->i64 { print("+= else if"); return 0; }
fn main(x:i64) {
    vec v
    v += x
    v[index()] += 2 * 3
    map counts:str
    counts["한"] += vec_get(v,0)
    var n = map_get(counts,"한")
    if n < 0 { n *= -1; } else if n == 6 { n += 10; } else { n -= 1; }
    return add(n,1)
}
""".replace('\n', '\r\n').encode())
    units[1].write_bytes(b"""@spec { result: add(x0,x1) }
@machine_contract { target: x86_64 max_bytes: 32 max_stack: 0 max_branches: 0
    range0: 0 63 range1: 0 63 }
fn add(a,b:i64)->i64 { return a+b; }
""")
    original = [p.read_bytes() for p in units]
    result = migrate(old, cc, units, dest)
    assert result['functions'] == 3
    translated = [dest/p for p in parts]
    text = translated[0].read_text('utf8')
    assert text.startswith('// 결. Leave v += 3 and else if in this comment.')
    assert 'vec_push(' in text and 'map_get_or(' in text
    assert 'else if n == 6' in text
    assert '@spec' in translated[1].read_text('utf8')
    checks += 5
    for compiler, paths, name in [(old, units, 'old'), (cc, translated, 'new')]:
        exe = work/(name+suffix)
        subprocess.run([compiler, 'build-many', '-o', exe, *paths], cwd=work, check=True,
                       stdout=subprocess.PIPE)
        for x, y in [(-9, 4), (0, 17), (7, 13)]:
            output = subprocess.check_output([exe, str(x)], cwd=work).splitlines()
            assert output == [b'+= else if', str(y).encode()], output
            checks += 1
    saved = [p.read_bytes() for p in translated]
    for files, target in [(units, dest), ([units[0]]*2, work/'duplicate')]:
        try:
            migrate(old, cc, files, target)
        except ValueError:
            checks += 1
        else:
            raise AssertionError(target)
    assert not (work/'duplicate').exists()
    assert [p.read_bytes() for p in units] == original
    assert [p.read_bytes() for p in translated] == saved
    checks += 3
    for bad in [b'//%gy1 0\n', b'fn main( {']:
        units[0].write_bytes(bad)
        try:
            migrate(old, cc, units, work/'invalid')
        except ValueError:
            assert not (work/'invalid').exists()
            checks += 1
        else:
            raise AssertionError(bad)

print(json.dumps(dict(passed=checks)))
