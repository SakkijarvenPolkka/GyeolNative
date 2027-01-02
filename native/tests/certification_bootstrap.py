"""Use the unchanged G11 bootstrap procedure with explicit dev application builds.

This adds a refusal at the ordinary entry point. The compiler and seed
generations, cross-builds, fresh trees and complete binary comparisons
are all performed by tests/selfhost_bootstrap_g11.py.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from selfhost_bootstrap_g11 import (
    Audit, ENV, ROOT, TIMEOUT, WIN, bootstrap, digest, record_json, reply, require,
)


class ProjectBootstrap(Audit):
    def emit(self, issuer, label, verb='rebuild', **options):
        if verb != 'build':
            return super().emit(issuer, label, verb, **options)
        require(set(options) <= {'names', 'reject'} and len(options['names']) == 1, options)
        sample, = options['names']
        rejection = options.get('reject')
        out = self.images / (label + ('.exe' if WIN else '.elf'))
        require(not out.exists() and not out.is_symlink(), out)
        args = ['build', sample, '-o', out]
        # A fresh bootstrap has no trusted policy service. It may not
        # accidentally authorize an ordinary application build.
        probe = subprocess.run([issuer, *args], cwd=self.tree, env=ENV, input=b'',
                               capture_output=True, timeout=TIMEOUT)
        expected = {'ok': False, 'certified': False, 'reason': 'certifier_unavailable', 'mode': 'policy'}
        require(probe.returncode == 2 and not probe.stderr and reply(probe.stdout) == expected, probe)
        require(not out.exists() and not Path(str(out) + '.gyeol.json').exists(), out)
        self.summary.setdefault('uninstalledRefusals', []).append(dict(issuer=digest(issuer), decision=expected))
        raw, children = self.call(issuer, ['dev', *args], output=out, failure=rejection is not None)
        result = reply(raw)
        if rejection is None:
            require(result == {'ok': True, 'certified': False, 'mode': 'development'}, result)
            with out.open('rb') as fp:
                magic = fp.read(4)
            require(magic.startswith(b'MZ') if WIN else magic == b'\x7fELF', out)
        else:
            require(not result['ok'] and result.get('code') == rejection, result)
        require(not Path(str(out) + '.gyeol.json').exists(), 'unexpected development receipt')
        return out, result, children


def main():
    if not __debug__:
        raise RuntimeError('Assertions are required.')
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--issuers', type=Path, required=True)
    p.add_argument('--source', type=Path, default=ROOT)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--peer', type=Path)
    p.add_argument('--matching', action='store_true')
    audit = ProjectBootstrap(p.parse_args())
    audit.summary['ok'] = False
    try:
        bootstrap(audit)
        audit.check_inputs()
        audit.summary['ok'] = True
    finally:
        record_json(audit.out / 'report.json', audit.summary)
    print(json.dumps(audit.summary, sort_keys=True))


if __name__ == '__main__':
    main()
