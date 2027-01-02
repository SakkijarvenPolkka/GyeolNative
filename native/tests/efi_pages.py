"""Compare the compiled page allocator with sets of frames, optionally booting OVMF."""
from hashlib import sha256
from pathlib import Path
from random import Random
from struct import pack, unpack_from
from tempfile import TemporaryDirectory
import argparse
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boot import boot_efi
from freestanding import efi
from variants import cc, root, suffix, invoke

examples = root/'examples/device'
page = 4096
runtime = 1 << 63

# Only the driver is hosted. It supplies the exact bytes over stdin and
# prints a bounded number of replies, even for a broken allocator.
driver = """
@unsafe fn main(stride:i64,calls:i64,previous:i64,alias:i64)->unit {
    let data=stdin_bytes();
    let state=bytes(8);
    var address=addr(state);
    if alias!=0 { address=addr(data)+array_len(data)-8; }
    let cursor=ptr(*mut i64,address);
    if alias==0 { cursor[0]=previous; }
    for i in 0..calls {
        print(take_page(addr(data),array_len(data),stride,cursor));
    }
    write_bytes(data);
}
"""


def reference(data, stride):
    # Decode the wire format independently. Only expand conventional
    # frames, never an MMIO aperture. The guest has 128 MiB of RAM.
    if stride < 40 or stride % 8 or len(data) % stride:
        return []
    free, blocked = set(), []
    for offset in range(0, len(data), stride):
        kind, start, count, flags = unpack_from('<I4xQ8xQQ', data, offset)
        end = start + count*page
        if start % page or count == 0 or end > 2**52:
            return []
        if kind == 7 and not (flags & runtime):
            assert count*page <= 128 << 20
            free.update(range(start, end, page))
        else:
            blocked.append(range(start, end, page))
    return sorted(p for p in free if p and not any(p in r for r in blocked))


def cases():
    # Out of order, duplicates, overlapping reservations, page zero,
    # runtime memory and a gap. Padding must not influence the result.
    mixed = [(7, 9*page, 2, 0), (7, 0, 6, 8), (7, 2*page, 4, 0),
             (0, 2*page, 2, 0), (7, 5*page, 1, runtime), (2, 10*page, 1, 0)]
    for stride in (40, 48, 64):
        for rows in (mixed, reversed(mixed)):
            yield stride, list(rows)
    yield 48, []
    yield 48, [(kind, (kind+1)*page, 1, 0) for kind in range(16) if kind != 7]
    yield 40, [(7, 2**52-page, 1, 0)]
    for addr, count in [(page+1, 1), (0, 0), (2**52-page, 2), (page, 2**64-1)]:
        yield 48, [(7, page, 1, 0), (7, addr, count, 0)]
    # Require a full scan past 64 KiB and reject malformed reservations
    # even when the first record would already supply a frame.
    yield 48, [(0, (i+2)*page, 1, 0) for i in range(1500)]+[(7, page, 1, 0)]
    yield 48, [(7, page, 1, 0), (11, 2**52, 1, 0)]
    yield 48, [(7, page, 1, 0), (0, 2*page, 0, 0)]
    rng = Random(1719)
    for _ in range(24):
        yield rng.choice([40, 48, 56, 72]), [
            (rng.choice([0, 2, 5, 7, 7, 7, 11]), rng.randrange(32)*page,
             rng.randrange(1, 8), rng.choice([0, 8, runtime]))
            for _ in range(rng.randrange(1, 16))]


def guest(image, work, options):
    work.mkdir()
    trace = work/'pages.bin'
    boot_efi(image, work, options.ovmf, options.share,
             ['-smp', '1', '-debugcon', 'file:'+trace.name])
    payload = trace.read_bytes()
    a, b, stride = unpack_from('<QQQ', payload)
    data = payload[24:]
    expected = reference(data, stride)
    assert [a, b] == expected[:2], (a, b, expected[:2])
    return dict(descriptors=len(data)//stride, stride=stride,
                pages=[hex(a), hex(b)], available=len(expected))


def run(work, options):
    allocator = examples/'pages.gy'
    entry = work/'driver.gy'
    entry.write_bytes(driver.encode())
    exe = work/('host'+suffix)
    image = work/'BOOTX64.EFI'
    services = examples/'efi-services.gy'
    for unit, out, target in [(entry, exe, []), (examples/'efi-pages.gy', image, ['--target', 'uefi-x64'])]:
        inputs = [allocator, services, unit] if target else [allocator, unit]
        invoke([cc, 'dev', 'check-many', *inputs, '--json', *target], work)
        invoke([cc, 'dev', 'build-many', '-o', out, *inputs, *target], work)
    efi(image.read_bytes())
    fixtures = []
    for stride, rows in cases():
        raw = b''.join(pack('<IIQQQQ', k, 0xa5a5a5a5, addr, 0, n, f).ljust(stride, b'\xad')
                       for k, addr, n, f in rows)
        fixtures.append((stride, raw))
    record = pack('<I4xQ8xQQ', 7, page, 1, 0)
    fixtures.extend([(0, record), (32, record[:32]), (41, record+b'!'), (40, record+b'!')])
    def check_pages(stride, data, expected, previous=0, alias=False):
        result = invoke([exe, str(stride), str(len(expected)+2), str(previous),
                         str(int(alias))], work, raw=data)
        assert result.stdout.endswith(data), 'map was modified'
        actual = list(map(int, result.stdout.removesuffix(data).splitlines()))
        assert actual == expected+[0, 0], (stride, previous, expected, actual)

    allocated = 0
    for stride, data in fixtures:
        expected = reference(data, stride)
        check_pages(stride, data, expected)
        allocated += len(expected)
    prior = [0, page, 2*page, 3*page, -1, 1, page+1, 2**52-page, 2**52]
    batch = pack('<I4xQ8xQQ', 7, page, 3, 0)
    for cursor in prior:
        expected = [p for p in reference(batch, 40) if p > cursor] if cursor >= 0 and cursor%page == 0 else []
        check_pages(40, batch, expected, cursor)
        allocated += len(expected)
    # A cursor overlapping the attributes word must not mutate the map.
    check_pages(40, batch, [], alias=True)
    report = dict(passed=len(fixtures)+len(prior)+1, simulatedPages=allocated,
                  sha256=sha256(image.read_bytes()).hexdigest(), qemu=None)
    if options.ovmf:
        report['qemu'] = guest(image, work/'regular', options)
        # A stale key must be discarded. The second call uses the fresh
        # map and must complete the same independent frame checks.
        app = (examples/'efi-pages.gy').read_text('utf8')
        key = 'words[1]=words[6];'
        assert app.count(key) == 1
        stale = work/'stale.gy'
        stale.write_bytes(app.replace(key, key+' if !retried { words[1]=~words[6]; }').encode())
        variant = work/'stale.efi'
        invoke([cc, 'dev', 'build-many', '-o', variant, allocator, services, stale, '--target', 'uefi-x64'], work)
        report['staleKey'] = guest(variant, work/'stale', options)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ovmf', type=Path, help='boot with OVMF_CODE_4M.fd and OVMF_VARS_4M.fd')
    parser.add_argument('--share', type=Path, help='QEMU data directory')
    options = parser.parse_args()
    if not __debug__:
        parser.error('run with assertions enabled')
    if options.share:
        options.share = options.share.resolve()
    with TemporaryDirectory(dir=root/'build') as tmp:
        print(json.dumps(run(Path(tmp), options)))
