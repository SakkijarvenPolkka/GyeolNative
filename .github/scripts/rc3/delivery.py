"""Build seven independent packages, verify each archive and install the published examples."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from assemble import HOST, WIN, VERSION, BILL, PY, FULL, read, digest, record
from check_packages import EDITIONS, LABEL, validate, contents
from smoke_public import smoke


def call(cwd, *args, good=True, timeout=180):
    p = subprocess.run(args, cwd=cwd, input=b'', capture_output=True, timeout=timeout)
    assert (p.returncode == 0) == good and not p.stderr, (
        args, p.returncode, p.stdout[-440:], p.stderr[-700:])
    return p.stdout


def install(archives, products):
    edition = 'win64' if WIN else 'linux-x64'
    with TemporaryDirectory(prefix='gyeol-install-') as tmp:
        root = Path(tmp).resolve()
        n = root / 'native'
        name = FULL[HOST]
        cc = n / 'build' / name
        suffix = '.exe' if WIN else ''
        for label in [edition, 'tools']:
            for path, data in contents(archives / (LABEL + label + '.zip')).items():
                if not path.startswith('native/'):
                    continue
                f = root / path
                assert f.resolve().is_relative_to(n) and not f.exists()
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_bytes(data)
                if path.startswith('native/build/'):
                    f.chmod(0o755)
            if label == edition:
                assert digest(cc) == products[name]
                assert call(n, cc, '--version').decode().strip() == VERSION
                out = 'build/sum' + suffix
                deny = json.loads(call(n, cc, 'build', 'examples/sum.gy', '-o', out, good=False))
                assert deny == dict(ok=False, certified=False, reason='certifier_unavailable', mode='policy')
                assert not (n/out).exists() and not (n/(out+'.gyeol.json')).exists()
                checked = json.loads(call(n, cc, 'dev', 'check', 'examples/sum.gy', '--json'))
                assert checked['ok'] and checked['certified'] is False and checked['mode'] == 'development'
                dev = json.loads(call(n, cc, 'dev', 'build', 'examples/sum.gy', '-o', out))
                assert dev == dict(ok=True, certified=False, mode='development')
                assert call(n, n/out, '99').strip() == b'4950'
        sample = n / 'examples/certified-bill'
        assert digest(sample/'gyeol.policy.json') == BILL
        tools = n / 'build/bill-tools'
        call(n, *PY, 'bootstrap/certify.py', '--compiler', 'build/'+name,
             '--policy', 'examples/certified-bill/gyeol.policy.json', '--approve-sha256', BILL,
             '--out', 'build/bill-tools')
        installed = read(tools/'installation.json')
        assert all(digest(tools/k) == v for k, v in installed['sha256'].items())
        assert installed['sha256'][name] == products[name]
        assert installed['sha256']['gyeol-verify'+suffix] == products['gyeol-verify'+suffix]
        image = 'bill' + suffix
        replies = {}
        for verb in ('check', 'build', 'verify'):
            args = ['--json'] if verb == 'check' else ['-o', image]
            reply = json.loads(call(sample, tools/name, verb, 'bill.gy', *args))
            assert reply['ok'] is True and reply['certified'] is True and reply['command'] == verb
            assert reply['policySha256'] == BILL and reply['scope'] == 'closed-scalar-v1'
            if verb != 'check':
                assert reply['imageSha256'] == digest(sample/image)
            replies[verb] = reply
        assert call(sample, sample/image, '27', '4').strip() == b'955'
        assert read(sample/(image+'.gyeol.json'))['dependencyProof'] == 'independent-words-v1'
        # The scalar utilities must neither infer dev from the source nor drop its explicit status.
        probes = {}
        for script, argv in [
            ('scalar.py', ['source', 'examples/pixel_offset.gy', '--target', 'bare-x64']),
            ('scalar_proof.py', ['emit', 'examples/spec_auto.gy', '--target', 'linux-x64',
                                 '-o', 'build/attempt-proof']),
            ('portable_scalar.py', ['examples/scalar_portable.gy', '--bundle',
                                    '-o', 'build/attempt-portable', '--checker', tools/('gyeol-verify'+suffix)])]:
            args = [*PY, 'bootstrap/'+script, *argv, '--compiler', cc]
            refusal = json.loads(call(n, *args, good=False))
            assert refusal['ok'] is False and 'certifier_unavailable' in json.dumps(refusal)
            if '-o' in argv:
                assert not (n/argv[argv.index('-o')+1]).exists()
            result = json.loads(call(n, *args, '--dev'))
            assert result['ok'] is True and result['certified'] is False and result['mode'] == 'development'
            probes[script] = dict(reason='certifier_unavailable', scope=result['scope'], certified=False)
        return dict(host=HOST, version=VERSION, installed=installed['sha256'], refusal=deny,
                    check=checked, development=dev, sum=4950, bill=955, commands=replies, auxiliary=probes, ok=True)


def build(home):
    n = home / 'project/native'
    archives = home / 'assets'
    archives.mkdir()
    products = read(home/'test/tools.json')
    reports = home / 'delivery'
    reports.mkdir()
    for name, argv in [
            ('source', ['bootstrap/package.py', '--write']),
            ('offline', ['bootstrap/package.py', '--offline', '--write']),
            ('examples', [HERE/'build_examples.py']),
            ('kernels', [HERE/'build_kernels.py']),
            ('verifiers', [HERE/'build_verifiers.py', '--out', archives])]:
        print('Building', name, flush=True)
        data = json.loads(call(n, *PY, *argv, timeout=900))
        record(reports/(name+'.json'), data)
    for label in EDITIONS[:-1]:
        folder = {'bmp': 'examples-'+VERSION, 'kernels': 'kernels'}.get(label, 'packages')
        item = LABEL + label + '.zip'
        assert not (archives/item).exists()
        shutil.copyfile(n/'build'/folder/item, archives/item)
    assert len(list(archives.iterdir())) == len(EDITIONS)
    summary = validate(archives, products, source_pins=read(home/'test/inputs.json'))
    record(reports/'packages.json', summary)
    for key, script, which in [('abi', 'check_kernel_archive', 'kernels'), ('images', 'smoke_bmp', 'bmp')]:
        print('Checking', key, flush=True)
        result = json.loads(call(n, *PY, HERE/(script+'.py'), archives/(LABEL+which+'.zip')))
        record(reports/(key+'.json'), result)
    record(reports/'standalone.json', smoke(archives, products))
    record(reports/'installed.json', install(archives, products))
    print('Archive and installation checks passed', HOST, summary['distribution'], flush=True)


if __name__ == '__main__':
    build(Path(sys.argv[1]).resolve(strict=True))
