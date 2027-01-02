"""Separate the historical test dialect and published reference from the release tree."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from assemble import BILL, FULL, HOST, PY, digest, executable, record, read, run, sha
from retention import bytes_at, history, ORIGIN

TAG = '35c0f08fc213468f8a3deafc8fde196d97f76f86'


def write(root, name, data):
    path = root / name
    assert path.resolve() == path and path.is_relative_to(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as f:
        f.write(data)


def prepare(home):
    """Use the candidate's actual compiler for the full, unedited paired run."""
    t, project = home/'test', home/'project'
    lab = home/'compat'
    lab.mkdir()
    archived = bytes_at(TAG, 'native', '.github/scripts/rc2_cli.py')
    assert archived == bytes_at(ORIGIN, 'native', '.github/scripts/rc2_cli.py')
    manifest = read(t/'inputs.json')
    lineage = read(t/'lineage.json')
    before = history()['publicTests']
    assert len(before) == 336 and all(sha(archived[k]) == v for k, v in before.items())
    assert all(sha(archived[k]) == v for k, v in lineage['initial'].items())
    compatibility = {}
    for name, pin in manifest.items():
        data = (project/name).read_bytes()
        assert sha(data) == pin
        if name.startswith(('native/tests/', 'native/bench/')) and name in archived:
            data = archived[name]
        write(lab/'project', name, data)
        compatibility[name] = sha(data)
    assert all(compatibility[k] == v for k, v in before.items())
    assert all(compatibility[k] == v for k, v in lineage['initial'].items())
    pins = {n: v for n, v in compatibility.items() if manifest[n] != v}
    assert set(lineage['changed']) == {n for n in pins if n.startswith('native/tests/')}
    assert all(n.startswith(('native/tests/', 'native/bench/')) for n in pins)
    record(t/'paired.json', dict(base=TAG, restored=pins))
    for name, pin in read(t/'tools.json').items():
        src = project/'native/build'/name
        assert digest(src) == pin
        install(src, lab/'project/native/build'/name)
    for name, pin in read(t/'issuers.json').items():
        assert digest(home/'rc2'/name) == pin
        install(home/'rc2'/name, lab/'rc2'/name)
    tools = home/HOST
    station = read(tools/'installation.json')
    for name, pin in station['sha256'].items():
        assert digest(tools/name) == pin
        install(tools/name, lab/HOST/name)
    write(lab/HOST, 'installation.json', (tools/'installation.json').read_bytes())
    for p in t.iterdir():
        if p.is_file() and p.suffix in ('.py', '.json') and p.name != 'inputs.json':
            write(lab/'test', p.name, p.read_bytes())
    record(lab/'test/inputs.json', compatibility)

    # The historical process contract and the original narrow broker role
    # remain executable checks on their own published host.
    old = home/'history'
    for name, data in archived.items():
        write(old/'project', name, data)
    ref = home/'rc3'/FULL[HOST]
    assert digest(ref) == read(t/'previous.json')[ref.name]
    install(ref, old/'project/native/build'/ref.name)
    # Historical integrity runs its own immutable transport and checks the published
    # reference, never the new tools.json belonging to the candidate.
    for item in ('assemble.py','baseline.json','broker_role.py','development.py','integrity.py','legacy.py'):
        write(old/'test', item, (t/item).read_bytes())
    record(old/'test/tools.json',read(t/'previous.json'))
    return dict(old=TAG, edited=len(pins), host=HOST)


def install(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    executable(dst, src.read_bytes())


def legacy_cli(home):
    old = home/'history'
    n = old/'project/native'
    sample = n/'examples/certified-bill'
    tools = old/HOST
    assert digest(sample/'gyeol.policy.json') == BILL
    assert digest(n/'build'/FULL[HOST]) == read(home/'test/previous.json')[FULL[HOST]]
    run(n, *PY, 'bootstrap/certify.py', '--compiler', n/'build'/FULL[HOST], '--target', HOST,
        '--out', tools, '--policy', sample/'gyeol.policy.json', '--approve-sha256', BILL)
    run(n, *PY, HERE/'trace_cli.py', tools, sample, home/'trace')


if __name__ == '__main__':
    directory = Path(sys.argv[1]).resolve(strict=True)
    if sys.argv[2:] == ['trace']:
        legacy_cli(directory)
    else:
        assert sys.argv[2:] == []
        print(prepare(directory))
