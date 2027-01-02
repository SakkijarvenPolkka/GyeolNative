"""Compare inspect file offsets against the selected image or object on either host."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, root, host, invoke, prologue, epilogue, dev_command
from exports import validate_elf
from coff import validate_coff


def check_targets(work):
    passed = 0

    def cli(*args, error=None):
        nonlocal passed
        p = invoke(dev_command(cc, *args), work, 1 if error else 0)
        data = json.loads(p.stdout)
        if error:
            assert not data['ok'] and data['code'] == error and 'functions' not in data, data
        else:
            assert data['ok'], data
        passed += 1
        return data

    def example(name):
        return (root/'examples'/(name+'.gy')).read_bytes().split(b'fn main(')[0]

    # Vary argument passing, symbol lengths and alignment. A private kernel
    # also has compiler-side section storage but no bytes in the object.
    module = work/'exports.gy'
    module.write_bytes(example('affine') + b"""
fn hidden(a:[i64;8],b:[i64;8])->[i64;8] { kernel u16x8 {return sub_sat(a,b);} }
fn helper(v:i64)->i64 {return affine(v,2,1);}
""" + example('damage') + example('pcm_double'))
    main = work/'app.gy'
    main.write_bytes(b'fn main()->i64 {return helper(20);}\n')
    default = cli('inspect', module)
    application = cli('inspect', main, module)
    assert application['target'] == host
    reference = None
    for target in ('linux-x64', 'windows-x64'):
        flags = ('--target', target)
        win = target == 'windows-x64'
        desc = cli('inspect', module, '--symbols', '--json', *flags)
        assert desc == cli('inspect', module, *flags)
        if not win:
            assert desc == default
        cli('check', '--export', module, '--json', *flags)
        obj, header, proof = (work/(target+ext) for ext in ('.obj', '.h', '.json'))
        for verb, path in (('object', obj), ('header', header), ('proof', proof)):
            cli(verb, module, '-o', path, *flags)
        raw, report = obj.read_bytes(), json.loads(proof.read_bytes())
        assert desc['target'] == target and desc['format'] == report['format']
        assert desc['abi'] == report['abi']
        # The independent parsers check symbols, section-relative addresses,
        # .pdata extents and each COFF adapter's direct call to its leaf.
        if win:
            adapters = validate_coff(raw, report, header.read_text('ascii'), reference)
        else:
            validate_elf(raw, report, pcm={'pcm_double'}, results={'affine': 32*32*64})
            reference = report
        machines = {f['name']: f['machine'] for f in desc['functions']}
        for i, symbol in enumerate(report['exports']):
            view = machines.pop(symbol['symbol'])
            assert view['offsetBasis'] == 'object' and view['body'] == view['leaf']
            start, end = view['leaf']['start'], view['leaf']['end']
            assert start == symbol['offset'] and end-start == view['proof']['bytes']
            assert raw[start:end].hex() == symbol['hex']
            if win:
                entry, size = view['entryOffset'], view['adapterBytes']
                assert entry == symbol['entryOffset'] and size == symbol['adapterBytes']
                assert end <= entry and raw[entry:entry+size] == adapters[i][0]
            else:
                assert 'entryOffset' not in view and 'adapterBytes' not in view
        assert set(machines) == {'hidden', 'helper'}
        for view in machines.values():
            assert view['body'] is view['leaf'] is view['proof'] is None
            assert 'entryOffset' not in view and 'adapterBytes' not in view

        # Adding main changes the offset basis, even for explicit Windows.
        image = work/(target+'.exe')
        cli('build-many', '-o', image, main, module, *flags)
        raw = image.read_bytes()
        info = cli('inspect', main, module, '--json', *flags)
        assert info['target'] == target and raw.startswith(b'MZ' if win else b'\x7fELF')
        if target == host:
            assert info == application
        views = {f['name']: f['machine'] for f in info['functions']}
        for view in views.values():
            assert 'offsetBasis' not in view and 'entryOffset' not in view and 'adapterBytes' not in view
        body = views['main']['body']
        assert raw[body['start']-len(prologue):body['start']] == prologue
        assert raw[body['end']:body['end']+len(epilogue)] == epilogue
        for symbol in report['exports']:
            leaf = views[symbol['symbol']]['leaf']
            assert raw[leaf['start']:leaf['end']].hex() == symbol['hex']

    cli('inspect', module, '--target', 'unknown', error='S500')
    cli('inspect', module, '--target', 'bare-x64', error='S362')
    invalid = work/'invalid.gy'
    invalid.write_bytes(example('affine').replace(b'product + bias', b'product - bias'))
    for target in ('windows-x64', 'linux-x64'):
        cli('inspect', invalid, '--json', '--target', target, error='S324')
    return dict(host=host, passed=passed)


if __name__ == '__main__':
    with TemporaryDirectory(dir=root/'build', prefix='inspect-targets-') as folder:
        print(json.dumps(check_targets(Path(folder))))
