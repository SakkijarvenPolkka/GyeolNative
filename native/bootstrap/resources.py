"""Build an external or appended GYDATA01 archive for 64-bit positioned reads."""
import argparse
import errno
import json
import os
from pathlib import Path
import stat
import struct
import tempfile

MAGIC = b'GYDATA01'
HEADER = struct.Struct('<8sQQ')
OFFSET = struct.Struct('<Q')
MAX = (1 << 63) - 1
BLOCK = 1 << 20


def checked(*parts):
    n = sum(parts)
    if n < 0 or n > MAX:
        raise ValueError('file extent exceeds signed 64-bit range')
    return n


def identity(info):
    if not stat.S_ISREG(info.st_mode):
        raise ValueError('expected a regular file')
    return (info.st_dev, info.st_ino, checked(info.st_size), info.st_mtime_ns, info.st_ctime_ns)


def exact(src, n):
    data = src.read(n)
    if len(data) == n:
        return data
    # Unbuffered regular-file reads can end early after an interruption.
    partial = bytearray(data)
    while len(partial) < n:
        part = src.read(n - len(partial))
        if not part:
            raise ValueError('truncated file')
        partial.extend(part)
    return bytes(partial)


def image_end(src, extent):
    """Find the first byte outside all PE headers and raw sections."""
    src.seek(0)
    dos = exact(src, 64)
    start, = struct.unpack_from('<I', dos, 60)
    if dos[:2] != b'MZ' or start < len(dos):
        raise ValueError('expected DOS header')
    src.seek(start)
    header = exact(src, 24)
    count, = struct.unpack_from('<H', header, 6)
    size, = struct.unpack_from('<H', header, 20)
    if header[:4] != b'PE\0\0' or not count or size < 112:
        raise ValueError('invalid PE header')
    opt = exact(src, size)
    if struct.unpack_from('<H', opt)[0] != 0x20b:
        raise ValueError('expected PE32+')
    headers, = struct.unpack_from('<I', opt, 60)
    directories, = struct.unpack_from('<I', opt, 108)
    if directories > (size - 112) // 8 or headers < src.tell() + count * 40:
        raise ValueError('truncated PE directory or section table')
    # Directory index four is the certificate table. Its address is a file offset.
    if directories > 4 and any(struct.unpack_from('<II', opt, 112 + 4 * 8)):
        raise ValueError('signed executable cannot be extended')
    end = headers
    for _ in range(count):
        length, offset = struct.unpack_from('<II', exact(src, 40), 16)
        if length:
            if offset < headers:
                raise ValueError('raw section overlaps PE headers')
            end = max(end, checked(offset, length))
    if end > extent:
        raise ValueError('truncated PE image')
    return end


def layout(image, count, payload):
    if count < 1:
        raise ValueError('no resources')
    start = checked(image, HEADER.size, (count + 1) * OFFSET.size)
    return dict(imageBytes=image, resources=count, dataOffset=start, payloadBytes=payload,
                fileBytes=checked(start, payload))


def describe(path):
    with Path(path).open('rb') as src:
        original = identity(os.fstat(src.fileno()))
        extent = original[2]
        image = 0 if src.read(len(MAGIC)) == MAGIC else image_end(src, extent)
        src.seek(image)
        magic, count, total = HEADER.unpack(exact(src, HEADER.size))
        if magic != MAGIC:
            raise ValueError('missing GYDATA01 archive')
        info = layout(image, count, total)
        if info['fileBytes'] != extent:
            raise ValueError('archive size mismatch')
        previous = 0
        for index in range(count + 1):
            value, = OFFSET.unpack(exact(src, OFFSET.size))
            if (index == 0 and value != 0) or value < previous or value > total:
                raise ValueError('invalid resource offset')
            previous = value
        if previous != total or identity(os.fstat(src.fileno())) != original:
            raise ValueError('archive end changed or does not match')
        return info


def copy_payload(src, dst, length):
    """Copy file extents to the current position, preserving zero-filled holes."""
    first = dst.tell()
    pos = 0
    sparse = hasattr(os, 'SEEK_DATA') and hasattr(os, 'SEEK_HOLE')
    while pos < length:
        stop = length
        if sparse:
            data = None
            try:
                data = os.lseek(src.fileno(), pos, os.SEEK_DATA)
                hole = os.lseek(src.fileno(), data, os.SEEK_HOLE)
                if data < pos or hole <= data or data >= length:
                    raise ValueError('invalid or changed input extent')
                pos, stop = data, min(hole, length)
            except OSError as exc:
                if exc.errno == errno.ENXIO and data is None:
                    break
                # Only a failed SEEK_DATA can establish a trailing hole.
                # If SEEK_HOLE is unavailable, copy the rest densely.
                if exc.errno not in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP, errno.ENXIO):
                    raise
                sparse = False
        src.seek(pos)
        dst.seek(first + pos)
        while pos < stop:
            data = exact(src, min(BLOCK, stop - pos))
            dst.write(data)
            pos += len(data)
    dst.seek(first + length)


def pack(output, inputs, exe=None):
    out = Path(output)
    if os.path.lexists(out):
        raise FileExistsError(str(out))
    entries = []
    total = 0
    for path in inputs:
        path = Path(path)
        stamp = identity(path.stat())
        total = checked(total, stamp[2])
        entries.append((path, stamp))
    image = 0
    if exe is not None:
        exe = Path(exe)
        image_stamp = identity(exe.stat())
        image = image_stamp[2]
    info = layout(image, len(entries), total)
    # Open a private sibling first. A concurrent winner keeps its destination.
    with tempfile.NamedTemporaryFile(dir=out.parent, delete=False) as dst:
        tmp = Path(dst.name)
        try:
            if exe is not None:
                with exe.open('rb', buffering=0) as src:
                    if identity(os.fstat(src.fileno())) != image_stamp:
                        raise ValueError('input executable changed')
                    if image_end(src, image) != image:
                        raise ValueError('executable already has an overlay')
                    copy_payload(src, dst, image)
                    if identity(os.fstat(src.fileno())) != image_stamp:
                        raise ValueError('input executable changed')
            dst.write(HEADER.pack(MAGIC, len(entries), total))
            offset = 0
            dst.write(OFFSET.pack(offset))
            for path, stamp in entries:
                offset += stamp[2]
                dst.write(OFFSET.pack(offset))
            for path, stamp in entries:
                with path.open('rb', buffering=0) as src:
                    if identity(os.fstat(src.fileno())) != stamp:
                        raise ValueError('resource changed before copy')
                    copy_payload(src, dst, stamp[2])
                    if identity(os.fstat(src.fileno())) != stamp:
                        raise ValueError('resource changed during copy')
            if dst.tell() != info['fileBytes']:
                raise ValueError('output extent mismatch')
            dst.truncate(info['fileBytes'])
            dst.flush()
            os.fsync(dst.fileno())
            dst.close()
            if describe(tmp) != info:
                raise ValueError('written archive mismatch')
            if exe is not None:
                tmp.chmod(0o700)
            if os.name == 'nt':
                os.rename(tmp, out)
            else:
                os.link(tmp, out)
            return info
        finally:
            dst.close()
            tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('-o', '--output', type=Path)
    parser.add_argument('--exe', type=Path)
    parser.add_argument('--inspect', type=Path)
    parser.add_argument('files', type=Path, nargs='*')
    args = parser.parse_args()
    try:
        if args.inspect is not None:
            if args.output is not None or args.exe is not None or args.files:
                parser.error('--inspect takes one archive')
            info = describe(args.inspect)
        else:
            if args.output is None or not args.files:
                parser.error('supply -o NEW and one or more input files')
            info = pack(args.output, args.files, args.exe)
    except (OSError, ValueError, OverflowError) as exc:
        print(json.dumps(dict(ok=False, error=str(exc))))
        return 1
    print(json.dumps(info))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
