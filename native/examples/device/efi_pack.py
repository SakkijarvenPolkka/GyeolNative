"""Split one read-only asset into a new directory for the EFI data example."""
import argparse
import io
from pathlib import Path
import stat
import struct

MAX_POSITION=(1 << 63)-1
FAT_FILE_MAX=(1 << 32)-1
HEADER=struct.Struct('<5Q')


def pack(source, destination, offset, length, part_bytes):
    if part_bytes<1 or part_bytes>MAX_POSITION:
        raise ValueError('part size must be a positive signed 64-bit byte count')
    info=source.stat()
    size=info.st_size
    if not stat.S_ISREG(info.st_mode) or size>MAX_POSITION:
        raise ValueError('expected an ordinary file with signed 64-bit size')
    if offset<0 or offset>size or length<0 or length>size-offset:
        raise ValueError('sample range is outside the input file')
    parts=max(1,(size+part_bytes-1)//part_bytes)
    destination.mkdir()
    # Publish the index last. An interrupted copy has no valid request.
    total=0
    cursor=0
    with source.open('rb') as data:
        for i in range(parts):
            end=min(size,cursor+part_bytes)
            with (destination/f'{i:X}.DAT').open('xb') as out:
                while cursor<end:
                    buf=data.read(min(end-cursor,io.DEFAULT_BUFFER_SIZE))
                    if not buf:
                        raise OSError('input shrank during copy')
                    start=max(0,offset-cursor)
                    stop=min(len(buf),offset+length-cursor)
                    if start<stop:
                        total+=sum(buf[start:stop])
                    out.write(buf)
                    cursor+=len(buf)
        if data.read(1):
            raise OSError('input grew during copy')
    with (destination/'DATA.IDX').open('xb') as index:
        index.write(HEADER.pack(size,offset,length,parts,total% (1 << 64)))
        for i in range(parts):
            index.write(f'{i:X}.DAT\0'.encode('utf-16-le'))
    return parts


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input',type=Path)
    parser.add_argument('out',type=Path,help='new directory, copy its contents to the volume root')
    parser.add_argument('--offset',type=int,default=0)
    parser.add_argument('--length',type=int,required=True,help='number of bytes the EFI demo reads')
    parser.add_argument('--part-bytes',type=int,default=FAT_FILE_MAX)
    args=parser.parse_args()
    try:
        parts=pack(args.input,args.out,args.offset,args.length,args.part_bytes)
    except (ValueError,OSError) as error:
        parser.error(str(error))
    print(f'{parts} parts and DATA.IDX written to {args.out}')


if __name__=='__main__':
    main()
