"""Exercise a complete packet pipeline and compare clean and cached outputs."""
import json
from pathlib import Path
from random import Random
from struct import pack
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix, dev_success


def reference(pairs):
    payload = b''.join(pack('>HH', left, right) for left, right in pairs)
    totals = tuple(sum(int(pair[i]) for pair in pairs) % 65536 for i in range(2))
    raw = pack('<HHI', 0xeeee, 0x7777, len(payload)) + payload
    return raw, pack('<HHI', *totals, len(payload)) + payload


def exercise(work):
    source = work/'packet.gy'
    library = root/'stdlib/endian.gy'
    original = (root/'examples/packet.gy').read_bytes()
    edit = original.replace(b'i64.add(', b'i64.sub(')
    assert original.count(b'i64.add(') == 1 and edit != original
    inputs = [[(1, 2), (3, 4)], [], [(65535, 32768), (4, 32768), (0, 1)]]
    random = Random(420118)
    for length in (1, 3, 15, 16, 17, 255, 1024, 16385):
        inputs.append([(random.randrange(65536), random.randrange(65536)) for _ in range(length)])
    checks = matches = rejects = 0
    for target in ('windows-x64', 'linux-x64'):
        cache = work/(target+'.gic')
        for phase, text in (('start', original), ('edit', edit), ('restore', original)):
            source.write_bytes(text)
            stem = phase+'-'+target
            baseline = work/(stem+suffix)
            args = [source, library, '--target', target]
            result = invoke([cc, 'dev', 'build-many', '-o', baseline, *args], work)
            assert json.loads(result.stdout) == dev_success()
            for mode, jobs, expected in [('parallel', 4, None), ('update', 2, 'written'), ('warm', 1, 'hit')]:
                dest = work/(stem+mode+suffix)
                cmd = [cc, 'dev', 'build-many', '--jobs', str(jobs), '-o', dest, *args]
                if expected:
                    cmd += ['--incremental', cache]
                report = json.loads(invoke(cmd, work).stdout)
                assert report['ok'] and dest.read_bytes() == baseline.read_bytes(), (stem, mode, report)
                if expected:
                    assert report['incremental']['cache'] == expected, report
                matches += 1
            if phase == 'start':
                first = baseline.read_bytes()
            elif phase == 'edit':
                assert baseline.read_bytes() != first
            else:
                assert baseline.read_bytes() == first
            if target == host:
                for pairs in inputs:
                    packet, answer = reference(pairs)
                    reply = invoke([dest], work, raw=packet)
                    assert not reply.stderr
                    if phase == 'edit':
                        # Both sums now descend. The payload must stay intact.
                        minus = [(x * -1, y * -1) for x, y in pairs]
                        totals = [sum(v[i] for v in minus) % 65536 for i in range(2)]
                        expected = pack('<HH', *totals) + packet[4:]
                        assert reply.stdout == expected
                        if pairs == inputs[0]:
                            assert reply.stdout != answer
                    else:
                        assert reply.stdout == answer
                        assert invoke([dest], work, raw=reply.stdout).stdout == answer
                    checks += 1
        snapshot = cache.read_bytes()
        source.write_bytes(original.replace(b'== 8);', b'== 9);'))
        invalid = work/(target+'-invalid'+suffix)
        report = json.loads(invoke([cc, 'dev', 'build-many', '--jobs', '4', '-o', invalid, *args,
                                    '--incremental', cache], work, 1).stdout)
        assert report['code'] == 'S380' and not invalid.exists() and cache.read_bytes() == snapshot, report
        rejects += 1
        if target == host:
            for data in [b'', b'x'*7, pack('<II', 0, 4), pack('<II', 0, 2)+b'12',
                         pack('<II', 0, 3)+b'123', pack('<II', 0, 0xffffffff)+b'1234']:
                failure = invoke([dest], work, 2, raw=data)
                assert not failure.stdout and b'complete sample pairs' in failure.stderr
                rejects += 1
    return dict(passed=checks+matches+rejects, executions=checks, matches=matches, rejections=rejects)


if __name__ == '__main__':
    with TemporaryDirectory(dir=root/'build', prefix='packet-') as folder:
        print(json.dumps(dict(host=host, **exercise(Path(folder)))))
