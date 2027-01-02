"""Exercise exact binary ranges through the hosted compiler and runtime.

Use --bits 31 32 to include real offset crossings in the data file.
Temporary files are private to this run. Some file systems allocate the
whole range even when only bytes around the selected offsets are written.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix

PROGRAM = '''fn fetch(path:str,offset:i64,count:i64)->unit {
    let block=read_bytes_at(path,offset,count);
    write_bytes(block);
}
fn main(offset:i64,count:i64)->unit { fetch("payload.bin",offset,count); }
'''


def test(compiler, folder, bits):
    count = 0
    source = folder/'case.gy'

    def build(text, name, target=host, error=None):
        nonlocal count
        source.write_text(text, encoding='ascii')
        result = folder/(name+suffix)
        cmd = [compiler, 'dev', 'build', source, '-o', result, '--target', target]
        reply = json.loads(invoke(cmd, folder, int(bool(error))).stdout)
        assert reply.get('code') == error and result.exists() == (error is None), reply
        count += 1
        return result

    def trial(exe, *args, expected=b'', error=None):
        nonlocal count
        p = invoke([exe, *map(str, args)], folder, 2 if error else 0)
        assert p.stdout == expected, (args, p.stdout[:80], expected[:80])
        if error:
            assert p.stderr.startswith(error.encode() + b' '), (args, p.stderr)
        count += 1

    # The real read site uses a path parameter, a dynamic offset and a
    # dynamic length. Also check that the other hosted target can link it.
    exe = build(PROGRAM, 'part')
    cross = 'windows-x64' if host == 'linux-x64' else 'linux-x64'
    build(PROGRAM, 'cross', target=cross)
    path = folder/'payload.bin'
    trial(exe, 0, 0, error='R019')
    path.write_bytes(b'')
    trial(exe, 0, 0)
    trial(exe, 1, 0, error='R019')
    raw = bytes(range(256))*257
    path.write_bytes(raw)
    for first, length in [(0, 0), (0, len(raw)), (1, 254), (255, 3),
                          (len(raw)-1, 1), (len(raw), 0)]:
        trial(exe, first, length, expected=raw[first:first+length])
    for first, length in [(-1, 0), (0, -1), (len(raw), 1), (len(raw)+1, 0),
                          (1, len(raw)), ((1<<63)-1, 2), (1, (1<<63)-1)]:
        trial(exe, first, length, error='R019')
    invalid = build('fn main()->unit{_=read_bytes_at("../no",0,0);}', 'bad-path')
    trial(invalid, error='R018')

    modify = build('''fn main()->unit{
    let chunk=read_bytes_at("payload.bin",3,5);
    chunk[1]=255;
    write_bytes(byte_slice(chunk,1,4));
    write_bytes(read_bytes_at("payload.bin",4,3));
}''', 'modify')
    trial(modify, expected=b'\xff\x05\x06\x04\x05\x06')
    assert path.read_bytes() == raw

    for i, (expression, error) in enumerate([
            ('read_bytes_at(1,0,1)', 'S305'),
            ('read_bytes_at("x",false,1)', 'S305'),
            ('read_bytes_at("x",0,true)', 'S305'),
            ('read_bytes_at("x",0)', 'S307'),
            ('read_bytes_at("x",0,1,2)', 'S307'),
            ('read_bytes_atlas("x",0,1)', 'S306'),
            ('read_byte_at("x",0,1)', 'S306')]):
        build('fn main()->unit{_='+expression+';}', 'reject'+str(i), error=error)
    build('fn main()->unit{_=read_bytes_at("x",0,1);}', 'freestanding',
          target='bare-x64', error='S362')
    shadow = build('fn read_bytes_at(x:i64)->i64{return x+2;}'
                   'fn main()->i64{return read_bytes_at(7);}', 'shadow')
    assert int(invoke([shadow], folder).stdout) == 9
    count += 1

    # The high payload and the low bytes at the same truncated offsets
    # differ. An accidental DWORD seek would return valid but wrong data.
    checks = []
    for bit in bits:
        edge = 1 << bit
        assert edge > len(raw) and edge < (1<<63)-len(raw)
        marker = bytes(reversed(raw[:256]))
        first = edge-len(marker)//2
        with path.open('r+b') as f:
            f.seek(first)
            f.write(marker)
            f.truncate()
        size = path.stat().st_size
        assert size == first+len(marker)
        trial(exe, first, len(marker), expected=marker)
        trial(exe, edge, size-edge, expected=marker[edge-first:])
        trial(exe, edge+1, 11, expected=marker[edge-first+1:edge-first+12])
        trial(exe, size, 0)
        trial(exe, size, 1, error='R019')
        checks.append(dict(boundary=edge, bytes=size, first=first))
    return dict(host=host, passed=count, highOffsets=checks)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--work', type=Path, default=root/'build')
    parser.add_argument('--bits', type=int, nargs='+', default=[])
    args = parser.parse_args()
    if not __debug__:
        parser.error('run with assertions enabled')
    with TemporaryDirectory(prefix='ranges-', dir=args.work.resolve()) as temp:
        print(json.dumps(test(args.compiler.resolve(strict=True), Path(temp), args.bits)))
