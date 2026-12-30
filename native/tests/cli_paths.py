"""The host and target must agree on -o path operands, suffixes and conflicts."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, root, invoke

compiler = Path(sys.argv[1]).resolve(strict=True) if len(sys.argv) > 1 else cc
passed = 0
with TemporaryDirectory(prefix='path-output-', dir=root/'build') as temp:
    for target, magic in [('windows-x64', b'MZ'), ('linux-x64', b'\x7fELF')]:
        work = Path(temp)/target
        work.mkdir()
        source = work/'unit.gy'
        original = b'fn main()->i64 { return 42; }\n'
        source.write_bytes(original)
        cmd = [compiler, 'build', '--target', target, 'unit.gy', '-o']
        reference = None
        for path in ['ordinary.exe', 'ordinary', 'different.extension', './--target', './--force']:
            out = work/path
            invoke(cmd+[path], work)
            raw = out.read_bytes()
            if reference is None:
                reference = raw
            assert raw.startswith(magic) and raw == reference, path
            out.write_bytes(b'prior output')
            error = invoke(cmd+[path], work, 1)
            assert json.loads(error.stdout)['code'] == 'S503' and out.read_bytes() == b'prior output'
            invoke(cmd+[path, '--overwrite'], work)
            assert out.read_bytes() == reference
            passed += 3
        for path in ['--target', '--force']:
            error = invoke(cmd+[path], work, 1)
            assert json.loads(error.stdout)['code'] == 'S500' and (work/path).read_bytes() == reference
            passed += 1
        error = invoke(cmd+['./unit.gy', '--force'], work, 1)
        assert json.loads(error.stdout)['code'] == 'S503' and source.read_bytes() == original
        passed += 1
print(json.dumps(dict(passed=passed)))
