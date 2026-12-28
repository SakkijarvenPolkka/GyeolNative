"""Verify Preview 37 record addresses in every compiled Windows core function.

Read the PE unwind directory, independently of the Gyeol code generator.
Run on either host with a Windows full compiler or Windows seed as input.
"""
import argparse
import json
import struct
from pathlib import Path

FRAME = bytes.fromhex('535657415441554156554881ec200400004889cb4889d64c89c74d89cc')
DEPTH = bytes.fromhex('4989e24d29fa4d6bd2204c01d04889842418040000')


def inspect(data):
    def word(i):
        return struct.unpack_from('<I', data, i)[0]

    pe = word(60)
    assert data[:2] == b'MZ' and data[pe:pe+4] == b'PE\0\0'
    machine, count = struct.unpack_from('<HH', data, pe+4)
    assert machine == 0x8664 and count >= 7
    optional = pe+24
    assert word(optional) & 65535 == 0x20b
    start = optional+(word(pe+20) & 65535)
    sections = {}
    for i in range(count):
        at = start+40*i
        name = bytes(data[at:at+8]).rstrip(b'\0')
        assert name not in sections
        sections[name] = struct.unpack_from('<IIII', data, at+8)
    core_size, core, length, raw = sections[b'.core']
    size, work, _, _ = sections[b'.records']
    pdata_size, address, pdata_length, pdata = sections[b'.pdata']
    table, nbytes = struct.unpack_from('<II', data, optional+112+8*3)
    assert work == word(696) == core+core_size and size == (16 << 20)
    assert core == word(684) and raw == word(680) and length <= core_size
    assert table == address and 0 < nbytes <= min(pdata_size, pdata_length)
    assert nbytes % 12 == 0 and pdata+nbytes <= len(data)
    assert raw+length <= len(data) and data[raw] == 0xe9
    entry = word(raw+1)+5
    frames = []
    stop = 0
    for i in range(nbytes//12):
        begin, end = struct.unpack_from('<II', data, pdata+i*12)
        assert stop <= begin < end, (i, stop, begin, end)
        stop = end
        if begin < core:
            assert end <= core
            continue
        assert core <= begin < end <= core+length and (begin-core) % 32 == 0
        at = raw+begin-core
        assert (begin-core == entry) == (not frames)
        assert data[at:at+len(FRAME)] == FRAME, hex(begin)
        cursor = at+len(FRAME)
        frames.append(cursor)
        assert data[cursor:cursor+3] == b'\x48\x8d\x05', hex(begin)
        displacement, = struct.unpack_from('<i', data, cursor+3)
        cursor += 7
        assert core+cursor-raw+displacement == work
        assert data[cursor:cursor+len(DEPTH)] == DEPTH
        assert cursor+len(DEPTH) <= raw+end-core
    assert frames and len(frames)+word(672) == nbytes//12
    return frames


def verify(path):
    data = bytearray(path.read_bytes())
    frames = inspect(data)
    # Corrupt the frame opcode, RIP displacement and depth calculation
    # separately. Never execute the mutated bytes.
    offsets = [frames[0]-len(FRAME), frames[-1]+3, frames[-1]+7+2]
    for offset in offsets:
        data[offset] ^= 1
        try:
            inspect(data)
        except AssertionError:
            pass
        else:
            raise AssertionError(('accepted a bad record instruction', offset))
        finally:
            data[offset] ^= 1
    return dict(frames=len(frames), rejected=len(offsets))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('compiler', type=Path, nargs='+')
    args = parser.parse_args()
    if not __debug__:
        parser.error('assertions must be enabled')
    print(json.dumps({str(path): verify(path) for path in args.compiler}))
