"""Offline entry-point checks, separate from the historical regression counts.

Run from a checkout or from a matching platform and tools overlay. A successful
project qualification additionally needs the installed, approved sample tools.
"""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / 'tests' / 'run.py'
PYTHON = [sys.executable, '-I', '-B', '-S']


def main():
    if not __debug__:
        raise RuntimeError('Assertions are required.')
    observed = []

    def call(*args, status=0, optimized=False):
        command = [*PYTHON, *(['-O'] if optimized else []), RUNNER, *args]
        proc = subprocess.run(command, cwd=ROOT, input=b'', capture_output=True, timeout=360)
        assert proc.returncode == status, (command, proc.returncode, proc.stdout[-500:], proc.stderr[-500:])
        observed.append(proc.returncode)
        if status:
            assert proc.stderr and not proc.stdout, (command, proc.stdout)
            return
        assert not proc.stderr, (command, proc.stderr)
        return [json.loads(line) for line in proc.stdout.splitlines()]

    dev = ['--mode', 'dev']
    certified = ['--mode', 'certified']
    plan, = call(*dev, '--list')
    assert plan['mode'] == 'dev' and plan['partial'] is False
    manifest = set((ROOT / 'platform/distribution.txt').read_text('ascii').splitlines())
    for script, *_ in plan['plan'].values():
        assert script in manifest and (ROOT / script).is_file(), script
    for script in ('tests/run.py', 'tests/runner_modes.py', 'tests/certification.py', 'bootstrap/certify.py'):
        assert script in manifest and (ROOT / script).is_file(), script
    chosen = ['--suite', 'diagnostics']
    subset, = call(*dev, *chosen, '--list')
    assert subset['plan'] == {'diagnostics': plan['plan']['diagnostics']} and subset['partial'] is True
    row, summary = call(*dev, *chosen)
    assert row['suite'] == 'diagnostics' and row['category'] == 'current'
    assert summary['ok'] is True and summary['mode'] == 'dev' and summary['partial'] is True
    assert summary['suites'] == {'diagnostics': row['report']['passed']}
    assert summary['checks'] == row['report']['passed'] > 0 and not summary['failed']

    call(status=2)
    call(*dev, '--list', optimized=True, status=2)
    call('--mode', 'automatic', status=2)
    call(*certified, *dev, '--list', status=2)
    call(*dev, *dev, '--list', status=2)
    call(*dev, '--peer', ROOT, '--peer', ROOT, '--list', status=2)
    call(*dev, '--suite', 'not-a-suite', status=2)
    call(*dev, *chosen, *chosen, status=2)
    call(*dev, '--peer-mode', 'dev', status=2)
    call(*certified, status=2)
    with TemporaryDirectory(dir=ROOT / 'build', prefix='runner-modes-') as tmp:
        tools = Path(tmp)
        out = tools / 'evidence'
        installation = ['--tools', tools, '--out', out]
        call(*dev, *installation, status=2)
        call(*certified, *installation, status=2)
        (tools / 'installation.json').write_bytes(b'{}')
        call(*certified, *installation, '--tools', tools, status=2)
        call(*certified, *installation, '--out', out, status=2)
        for flags in (chosen, ['--list'], ['--peer', tools], ['--vocab', tools], ['--pre-fix', tools]):
            call(*certified, *installation, *flags, status=2)
        assert not out.exists()
        # A malformed installation must reach the real qualification and fail.
        # No test compiler or successful report is supplied.
        call(*certified, *installation, status=1)
        assert not (out / 'report.json').exists()
        marker = tools / 'keep'
        marker.write_bytes(b'unchanged')
        call(*certified, '--tools', tools, '--out', tools, status=2)
        assert marker.read_bytes() == b'unchanged'
    print(json.dumps(dict(ok=True, invocations=len(observed), refusals=sum(bool(x) for x in observed),
                          planned=len(plan['plan']), developmentChecks=summary['checks'])))


if __name__ == '__main__':
    main()
