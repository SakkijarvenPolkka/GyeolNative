"""Check certified cache publication separately from the development reply.

Run from native/ with --tools pointing at an issued certified-bill installation
and --out pointing at a new directory. Only the checked-in sample is executed.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / 'examples' / 'certified-bill'
WIN = os.name == 'nt'
HOST = 'windows-x64' if WIN else 'linux-x64'
CROSS = 'linux-x64' if WIN else 'windows-x64'


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def main(tools, out):
    info = json.loads((tools / 'installation.json').read_bytes())
    assert info['target'] == HOST
    assert all(digest(tools / name) == pin for name, pin in info['sha256'].items())
    assert digest(SAMPLE / 'gyeol.policy.json') == info['policySha256']
    cc = tools / ('gyeol.exe' if WIN else 'gyeol-linux-x64')
    out.mkdir(parents=True, exist_ok=False)
    app = out / 'app'
    app.mkdir()
    shutil.copyfile(SAMPLE / 'gyeol.policy.json', app / 'gyeol.policy.json')
    original = (SAMPLE / 'bill.gy').read_bytes()
    edited = original.replace(b'energy', b'consumption_cost')
    wrong = edited.replace(b'UNIT_PRICES[1]', b'UNIT_PRICES[0]')
    assert len({original, edited, wrong}) == 3
    source = app / 'meter.gy'
    store = app / 'local'
    store.mkdir()
    cache = store / 'project.gic'
    source.write_bytes(original)
    events = []

    def call(label, args, error=None, during=None):
        begin = time.perf_counter_ns()
        with subprocess.Popen([cc, *args], cwd=app, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
            if during:
                end = time.monotonic() + 30
                while not list(app.glob('gyeol-stage-*/u0.gy')):
                    assert p.poll() is None and time.monotonic() < end, label
                    time.sleep(.001)
                during()
            raw, err = p.communicate(timeout=180)
        ns = time.perf_counter_ns() - begin
        assert not err, (label, p.returncode, raw, err)
        result = json.loads(raw)
        events.append(dict(name=label, argv=args, code=p.returncode, ns=ns,
                           source=digest(source), decision=result))
        assert not list(app.glob('gyeol-stage-*')), label
        if error:
            assert p.returncode in (1, 2) and result['ok'] is False and result['certified'] is False, result
            assert result.get('cause', result)['reason'] == error, result
        else:
            assert p.returncode == 0 and result['ok'] is True and result['certified'] is True, result
            assert result['policySha256'] == info['policySha256']
        return result

    def build(label, status, engine, target=HOST, during=None):
        name = label + ('.exe' if target == 'windows-x64' else '')
        args = ['build', source.name, '--target', target, '-o', name]
        if status:
            args += ['--incremental', cache.relative_to(app).as_posix()]
        result = call(label, args, during=during)
        assert result['cacheStatus'] == status, result
        if status:
            nested = result['developmentEngine']
            assert nested['certified'] is False and nested['incremental']['cache'] == engine, result
            assert result['cacheSnapshotPresent'] is (status in {'created', 'updated', 'hit'}), result
            events[-1]['snapshot'] = digest(cache)
        else:
            assert result['cacheSnapshotPresent'] is None and result['developmentEngine'] is None, result
        image = app / name
        receipt = app / (name + '.gyeol.json')
        doc = json.loads(receipt.read_bytes())
        assert result['imageSha256'] == digest(image) == doc['imageSha256']
        assert doc['sourceSha256'] == digest(source) and doc['policySha256'] == info['policySha256']
        assert len(doc['cases']) == 5
        for case in doc['cases']:
            replay = case['replay']
            assert replay['target'] == target and replay['referenceCompared'] and replay['imageCompared']
            assert replay['referenceSha256'] == replay['imageSha256']
        events[-1]['receipt'] = digest(receipt)
        return digest(image), digest(receipt)

    def reject(label, reason):
        call(label, ['build', source.name, '-o', label, '--incremental',
                     cache.relative_to(app).as_posix()], error=reason)
        assert not (app / label).exists() and not (app / (label + '.gyeol.json')).exists()

    first = build('cold', 'created', 'written')
    old = cache.read_bytes()
    assert build('warm', 'hit', 'hit') == first and cache.read_bytes() == old
    source.write_bytes(edited)
    updated = build('edit', 'updated', 'written')
    current = cache.read_bytes()
    assert current != old and updated[1] != first[1]
    assert build('followup', 'hit', 'hit') == build('clean', None, None) == updated
    assert cache.read_bytes() == current
    name = 'edit' + ('.exe' if WIN else '')
    call('verify', ['verify', source.name, '-o', name])
    assert int(subprocess.check_output([app / name, '27', '4'], cwd=app, timeout=10)) == 955

    # The unrewritten unit binds all source bytes, including comment edits.
    source.write_bytes(edited + b'// reviewed\n')
    comment = build('comment', 'updated', 'written')
    assert comment[0] == updated[0] and comment[1] != updated[1] and cache.read_bytes() != current
    changed_source = cache.read_bytes()
    assert build('comment-hit', 'hit', 'hit') == comment
    source.write_bytes(wrong)
    reject('wrong', 'spec_mismatch')
    assert cache.read_bytes() == changed_source
    source.write_bytes(edited)
    assert build('restored', 'updated', 'written') == updated
    assert cache.read_bytes() == current
    other = build('other', 'updated', 'written', CROSS)
    assert cache.read_bytes() != current and build('other-hit', 'hit', 'hit', CROSS) == other
    assert build('back', 'updated', 'written') == updated

    # Legacy raw GICs can hit but have no full approval namespace. Another
    # approval, even one sharing the slot prefix, cannot authorize replacement.
    marker, inner = current.split(b'\n', 1)
    assert marker == b'gyeol.cert-cache/1 ' + info['policySha256'].encode()
    cache.write_bytes(inner)
    assert build('legacy-hit', 'hit', 'hit') == updated and cache.read_bytes() == inner
    source.write_bytes(original)
    other_marker = marker[:-1] + (b'1' if marker.endswith(b'0') else b'0')
    for label, data, status, engine in [
        ('legacy', inner, 'preserved', 'written'),
        ('foreign', other_marker + b'\n' + inner, 'preserved', 'written'),
        ('damaged', current[:-1], 'bypass', 'bypass'),
        ('unrelated', b'not a snapshot', 'bypass', 'bypass'),
    ]:
        cache.write_bytes(data)
        assert build(label, status, engine) == first and cache.read_bytes() == data

    cache.write_bytes(current)
    copy = store / 'previous'
    copy.hardlink_to(cache)
    assert build('linked', 'unavailable', 'written') == first
    assert copy.samefile(cache) and cache.read_bytes() == current
    copy.unlink()
    cache.chmod(stat.S_IREAD)
    try:
        assert build('readonly', 'unavailable', 'written') == first and cache.read_bytes() == current
    finally:
        cache.chmod(stat.S_IREAD | stat.S_IWRITE)

    # Neither a new image nor a replacement snapshot may be published
    # if an output is claimed after the initial path checks.
    conflict = app / 'occupied'
    call('occupied', ['build', source.name, '-o', conflict.name, '--incremental',
                      cache.relative_to(app).as_posix()], error='publication_failed',
         during=lambda: conflict.write_bytes(b'reserved'))
    assert conflict.read_bytes() == b'reserved' and not (app / 'occupied.gyeol.json').exists()
    assert cache.read_bytes() == current

    # A different generation appeared after the broker took its private copy.
    changed = current[:-1] + bytes([current[-1] ^ 1])
    assert build('changed', 'changed', 'written', during=lambda: cache.write_bytes(changed)) == first
    assert cache.read_bytes() == changed
    with cache.open('wb') as f:
        f.truncate((32 << 20) + 1)
    reject('oversize', 'input_limit')
    assert cache.stat().st_size == (32 << 20) + 1
    assert list(store.iterdir()) == [cache]
    report = dict(ok=True, host=HOST, compiler=digest(cc), policy=info['policySha256'], events=events)
    (out / 'result.json').write_bytes((json.dumps(report, indent=2, sort_keys=True) + '\n').encode())
    print('Certified cache', HOST, len(events), 'CLI decisions')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Assertions required')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tools', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    main(args.tools.resolve(strict=True), args.out.resolve())
