"""Exercise the native verifier's object readers on isolated metadata records."""
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, invoke, root, suffix


# Compile the same reader functions with a unit-test entry point. Each input
# is one metadata record or a string table, never an executable or object.
DRIVER = r'''
fn probe(kind:str, data:[]u8)->bool {
    if kind=="bounds" {
        return inside(64,96,word(data,0,8),word(data,8,8));
    }
    if kind=="section" {
        let part=elf_part(data,80,0,1,1,6,16);
        return part.start==64 && part.past==80;
    }
    if kind=="text" {
        let part=coff_part(data,0,".text\0\0",0x60500020,0,0);
        return part.start==144 && part.past==160;
    }
    if kind=="relocation" { return coff_relocation(data,0,2); }
    if kind=="string" { return object_name(data,1,array_len(data),"sample"); }
    let strings=bytes(8);
    for i in 0..6 { strings[1+i]=codepoint_at("sample",i); }
    let layout=Tables(64,96,0,0,8,0);
    if kind=="elf" {
        return symbol_matches(strings,layout,elf_symbol(data,0,0),1,"sample",80,16);
    }
    if kind=="coff" {
        return symbol_matches(strings,layout,coff_symbol(data,0,18,0),1,"sample",80,16);
    }
    return false;
}
fn main()->unit {
    let data=read_bytes("record.bin");
    if !probe(arg_text(0),data) { object_error(0); }
    print("ok");
}
'''


def records():
    """Good records followed by independent changes to one field at a time."""
    yield 'bounds', 'qq', (64, 32), [(0, -1), (0, 63), (0, 65), (1, -1),
                                    (1, 33), (0, 2**63-1), (1, 2**63-1)]
    yield 'section', '80xIIQQQQIIQQ', (1, 1, 6, 0, 64, 16, 0, 0, 16, 0), [
        (0, 2), (1, 4), (1, 9), (1, 19), (2, 2), (3, 1), (4, 48), (4, 2**64-1),
        (5, 17), (5, 2**63), (6, 3), (7, 1), (8, 0), (9, 24)]
    yield 'text', '8sIIIIIIHHI120x', (b'.text', 0, 0, 16, 144, 0, 0, 0, 0, 0x60500020), [
        (0, b'.data'), (2, 16), (3, 17), (4, 140), (4, 2**32-1),
        (5, 80), (6, 44), (7, 1), (7, 65535), (8, 1), (9, 0x40500040)]
    yield 'relocation', 'IIH', (8, 1, 3), [(0, 0), (0, 7), (0, 12), (1, 0), (1, 3), (2, 1)]
    yield 'elf', 'IBBHQQ', (1, 18, 0, 1, 16, 16), [
        (0, 0), (0, 2), (0, 2**32-1), (1, 2), (1, 17), (2, 2), (3, 0), (3, 2),
        (4, 0), (4, 2**63), (5, 0), (5, 15), (5, 17), (5, 2**64-1)]
    yield 'coff', 'IIIHHBBIII', (0, 1, 16, 1, 32, 2, 0, 16, 32, 0), [
        (0, 1), (1, 2), (2, 0), (3, 2), (4, 0), (5, 3), (6, 1),
        (7, 15), (8, 16), (8, 31), (8, 33), (9, 1)]


def run(work):
    source = (root / 'verify_scalar.gy').read_text('utf8')
    assert source.count('fn main()->unit {') == 1
    (work / 'probe.gy').write_text(source.partition('fn main()->unit {')[0] + DRIVER,
                                   encoding='utf8', newline='\n')
    exe = work / ('probe' + suffix)
    invoke([cc, 'dev', 'build', 'probe.gy', '-o', exe.name], work)
    passed = rejected = 0

    def check(kind, record, ok=False):
        nonlocal passed, rejected
        (work / 'record.bin').write_bytes(record)
        reply = invoke([exe, kind], work, 0 if ok else 1)
        if ok:
            assert reply.stdout.strip() == b'ok', (kind, reply)
        else:
            failure = json.loads(reply.stdout)
            assert failure['scope'] == 'scalar-arithmetic' and failure['ok'] is False
            assert failure['reason'] == 'object_mismatch' and 'exports' not in failure
            rejected += 1
        passed += 1

    for kind, fmt, fields, changes in records():
        good = pack('<' + fmt, *fields)
        check(kind, good, True)
        check(kind, good[:-1])
        for index, value in changes:
            sample = list(fields)
            sample[index] = value
            check(kind, pack('<' + fmt, *sample))
    check('string', b'\0sample\0', True)
    for name in (b'', b'\0sample', b'\0sam\0le\0', b'\0samplex\0', b'\0other\0sample\0'):
        check('string', name)
    return dict(passed=passed, accepted=passed-rejected, rejected=rejected)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Enable assertions.')
    with TemporaryDirectory() as tmp:
        print(json.dumps(run(Path(tmp))))
