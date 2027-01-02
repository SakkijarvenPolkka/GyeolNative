"""Regression tests for independent roles, machine specialization and stage recovery."""
from pathlib import Path
from contextlib import contextmanager
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

if not __debug__:
    raise RuntimeError('Assertions are required')
WIN = os.name == 'nt'
EXT = '.exe' if WIN else ''
ENGINE = 'gyeol.exe' if WIN else 'gyeol-linux-x64'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@contextmanager
def active(lease):
    """Use the actual OS lock while a second CLI attempts recovery."""
    end = time.monotonic() + 30
    if WIN:
        import ctypes as c
        kernel = c.WinDLL('kernel32', use_last_error=True)
        create = kernel.CreateFileW
        create.argtypes = [c.c_wchar_p, c.c_uint32, c.c_uint32, c.c_void_p, c.c_uint32, c.c_uint32, c.c_void_p]
        create.restype = c.c_void_p
        close = kernel.CloseHandle
        close.argtypes = [c.c_void_p]
        while True:
            handle = create(str(lease), 0x80000000, 4, None, 3, 0x00200000, None)
            if handle != c.c_void_p(-1).value:
                break
            assert time.monotonic() < end, 'live child has not released its lease'
            time.sleep(.01)
        try:
            yield
        finally:
            assert close(handle)
    else:
        import fcntl
        with lease.open('rb') as stream:
            while True:
                try:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    assert time.monotonic() < end, 'live child has not released its lease'
                    time.sleep(.01)
            yield


def main(tools, sample, out):
    out.mkdir()
    install = json.loads((tools / 'installation.json').read_bytes())
    assert all(digest(tools / k) == v for k, v in install['sha256'].items())
    assert digest(sample / 'gyeol.policy.json') == install['policySha256']
    cc = tools / ENGINE
    broker = tools / ('gyeol-cert' + EXT)
    original = (sample / 'bill.gy').read_text('utf8')
    evidence = dict(installation=install, decisions=[], ok=False)
    log = out / 'result.json'

    def save():
        log.write_bytes((json.dumps(evidence, sort_keys=True, indent=2) + '\n').encode())

    def workspace(name, source=original):
        path = out / name
        path.mkdir()
        shutil.copyfile(sample / 'gyeol.policy.json', path / 'gyeol.policy.json')
        (path / 'app.gy').write_bytes(source.encode())
        return path

    def request(folder, args, reason=None):
        p = subprocess.run([cc, *args], cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
        assert not p.stderr, p.stderr[:256]
        result = json.loads(p.stdout)
        evidence['decisions'].append(dict(suite=folder.name, source=digest(folder / 'app.gy'),
            argv=args, code=p.returncode, result=result))
        save()
        detail = (folder.name, args, p.returncode, result)
        if reason:
            assert p.returncode in (1, 2) and not result['ok'] and result['certified'] is False, detail
            assert result.get('cause', result)['reason'] == reason, detail
            if args[0] == 'build':
                output = args[args.index('-o') + 1]
                assert not (folder / output).exists() and not (folder / (output + '.gyeol.json')).exists()
        else:
            assert not p.returncode and result['ok'] and result['certified'] is True, detail
            assert result['policySha256'] == install['policySha256']
            if args[0] in ('build', 'verify'):
                image = folder / args[args.index('-o') + 1]
                receipt = json.loads(Path(str(image) + '.gyeol.json').read_bytes())
                assert receipt['dependencyProof'] == 'independent-words-v1'
                assert len(receipt['cases']) == 5 and receipt['sourceSha256'] == digest(folder / 'app.gy')
                assert digest(image) == result['imageSha256'] == receipt['imageSha256']
                assert all(len(v['replay']['exports']) == 2 for v in receipt['cases'])
        return result

    def build(name):
        return ['build', 'app.gy', '-o', name + EXT, '--incremental', 'state.gic']

    def verify(name):
        return ['verify', 'app.gy', '-o', name + EXT]

    def execute(folder, name):
        for x, y in [(0, 0), (0, 7), (27, 4), (50, 7)]:
            raw = subprocess.check_output([folder / (name + EXT), str(x), str(y)], cwd=folder, timeout=10)
            assert int(raw) == sum([17] * x, 500 - y)

    body = 'return usage_charge(units, rebate) + BASE_FEE;'
    price = 'units * UNIT_PRICES[1]'
    assert original.count(body) == original.count(price) == 1
    valid = [
        original,
        original.replace(body, 'let amount=usage_charge(units, rebate); return (BASE_FEE-8)+(amount+8);'),
        original.replace(price, '(UNIT_PRICES[1]-6)*units + units*6'),
        original.replace(body, 'let piece=usage_charge(units, rebate); let delta=rebate*3; return piece+delta+BASE_FEE-delta;')
    ]
    good = workspace('equivalent')
    for i, text in enumerate(valid):
        (good / 'app.gy').write_bytes(text.encode())
        label = 'good' + str(i)
        request(good, build(label))
        request(good, verify(label))
        execute(good, label)

    # Preserve the external result on every domain input. Only the
    # counterfactual use of the call result or the data has changed.
    attempts = []
    for mask in (3, 15, 255):
        snippet = ('let computed=usage_charge(units, rebate); let parallel=units+units*16-rebate; '
                   f'return BASE_FEE + parallel + ((computed-parallel) & {mask});')
        attempts.append(('masked-' + str(mask), original.replace(body, snippet), 'dependency_mismatch'))
    attempts.extend([
        ('literal', original.replace(price, 'units*17'), 'inactive_constant'),
        ('arithmetic', original.replace(price, '(units*25)-(units*8)'), 'inactive_constant'),
        ('unbound-scalar', original.replace(' + BASE_FEE;', ' + 499+1;'), 'inactive_constant'),
        ('annulled', original.replace(price, 'units*(UNIT_PRICES[1]-UNIT_PRICES[1]+17)'), 'dependency_mismatch'),
        ('annulled-fee', original.replace(' + BASE_FEE;', ' + 500 + (BASE_FEE-BASE_FEE);'), 'dependency_mismatch'),
        ('partial-data', original.replace(price, 'units*(17+((UNIT_PRICES[1]-17)&7))'), 'dependency_mismatch'),
        ('wrong-role', original.replace(price, 'units*(UNIT_PRICES[0]+6)'), 'inactive_constant'),
    ])
    for label, text, reason in attempts:
        work = workspace(label, text)
        shutil.copyfile(good / 'state.gic', work / 'state.gic')
        for suffix in ('', '.gyeol.json'):
            file = 'good0' + EXT + suffix
            shutil.copyfile(good / file, work / file)
        before = {p.name:digest(p) for p in work.iterdir()}
        for args in [['check', 'app.gy'], build('refused'), verify('good0')]:
            request(work, args, reason)
            assert before == {p.name:digest(p) for p in work.iterdir()}

    # Force an interruption only in the broker started here, using its own
    # process handle and a disposable fixture. Never search by PID or name.
    app = workspace('interruption')
    with subprocess.Popen([broker, *build('retry')], cwd=app, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE) as p:
        deadline = time.monotonic() + 20
        while p.poll() is None and time.monotonic() < deadline:
            victim = next(app.glob('gyeol-stage-*/original.gy'), None)
            if victim is not None:
                p.kill()
                break
            time.sleep(.0005)
        raw, err = p.communicate(timeout=90)
        assert p.returncode and victim and not list(app.glob('retry*')), (p.returncode, raw, err)
    stage = victim.parent
    guard = app / (stage.name + '.lease')
    with active(guard):
        (stage / 'unrelated.dat').write_bytes(b'keep')
        stale = {p.name:digest(p) for p in stage.iterdir()}
        request(app, build('busy'), 'stage_busy')
        assert stale == {p.name:digest(p) for p in stage.iterdir()}
        assert not list(app.glob('gyeol-recovered-*'))
    result = request(app, build('retry'))
    restored = app / result['recoveredStage']
    assert restored.resolve().is_relative_to(app) and restored.name == 'interrupted'
    assert stale == {p.name:digest(p) for p in restored.iterdir()}
    assert not guard.exists() and not stage.exists()
    hot = request(app, build('next'))
    assert hot['developmentEngine']['incremental']['cache'] == 'hit'
    assert (app / ('retry' + EXT)).read_bytes() == (app / ('next' + EXT)).read_bytes()
    request(app, verify('retry'))
    execute(app, 'retry')

    # Legacy, unowned and wrong-marker directories are never moved or
    # deleted. The alternative slot must itself retain cache identity.
    for marker in (False, True):
        work = workspace('unowned-' + str(int(marker)))
        other = work / stage.name
        other.mkdir()
        (other / 'original.gy').write_bytes(b'unrelated')
        if marker:
            (work / guard.name).write_bytes(b'unknown owner')
        first = request(work, build('fresh'))
        second = request(work, build('hot'))
        assert 'recoveredStage' not in first and 'recoveredStage' not in second
        assert second['developmentEngine']['incremental']['cache'] == 'hit'
        assert (other / 'original.gy').read_bytes() == b'unrelated'
        if marker:
            assert (work / guard.name).read_bytes() == b'unknown owner'
        assert not list(work.glob('gyeol-recovered-*'))
    blocked = workspace('saturated')
    first = int(stage.name.split('-')[-1])
    for i in range(32):
        slot = blocked / ('gyeol-stage-' + str(first+i))
        slot.mkdir()
        (slot / 'foreign').write_bytes(bytes([i]))
    request(blocked, build('full'), 'stage_collision')
    assert not list(blocked.glob('*.lease')) and not list(blocked.glob('gyeol-recovered-*'))
    for i in range(32):
        assert (blocked / ('gyeol-stage-' + str(first+i)) / 'foreign').read_bytes() == bytes([i])

    uncertain = workspace('shared')
    keep = uncertain / 'original-marker'
    marker = ('gyeol.stage/1 ' + install['policySha256'] + ' ' + stage.name).encode()
    keep.write_bytes(marker)
    other = uncertain / guard.name
    other.hardlink_to(keep)
    (uncertain/stage.name).mkdir()
    request(uncertain, build('shared'), 'stage_busy')
    assert keep.read_bytes() == marker and other.samefile(keep)
    assert (uncertain/stage.name).is_dir() and not list(uncertain.glob('gyeol-recovered-*'))

    evidence.update(ok=True, blockedSlots=32, sharedMarkerPreserved=True, positiveVariants=len(valid), executionChecks=(len(valid)+1)*4,
                    structuralRefusals=3*len(attempts), activePreserved=True, crashReclaimed=True,
                    warmHit=True, unknownOwnersPreserved=2)
    save()
    print('Role and recovery checks', len(evidence['decisions']), 'of which refused', 3*len(attempts)+3)


if __name__ == '__main__':
    main(*(Path(a).resolve(strict=False) for a in sys.argv[1:]))
