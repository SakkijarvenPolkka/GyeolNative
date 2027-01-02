"""Run one historical script against explicit development commands.

Used in CI only. The released CLI and the tests for default certification
are never started through this adapter. Historical compilers keep their
original command lines. Full traces for the release gate are exported by
regression.py, which runs the original suite under a separately pinned set.
"""
from pathlib import Path
import hashlib
import json
import os
import runpy
import sys
import tempfile

if not __debug__:
    raise RuntimeError('Assertions are required')
root = Path.cwd().resolve()
tool = root / 'build' / ('gyeol.exe' if os.name == 'nt' else 'gyeol-linux-x64')
pin = hashlib.sha256(tool.read_bytes()).hexdigest()
adapter = Path(__file__).resolve().with_name('development.py')
script = Path(sys.argv[1]).resolve(strict=True)
with tempfile.TemporaryDirectory(prefix='gyeol-ci-') as tmp:
    folder = Path(tmp)
    (folder / 'traces').mkdir()
    (folder / 'tools.json').write_text(json.dumps({tool.name: pin}), encoding='ascii')
    sys.argv = [str(adapter), tmp, 'paired', script.stem, str(script), str(root), *sys.argv[2:]]
    runpy.run_path(str(adapter), run_name='__main__')
