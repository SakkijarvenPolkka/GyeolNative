"""Self-rebuild regression for the lifetime of PE bindings and ABI tokens.

Use an optimized compiler and a new directory. The Windows target is explicit
so the PE writer is also exercised on Linux hosts.
"""
from argparse import ArgumentParser
from pathlib import Path
import json
import re
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from incremental_g03_audit import Audit, digest, snapshot, stage_compiler


def abi_spans(raw):
    # This fixed ABI unit contains no quoted strings or block comments.
    assert b'"' not in raw and b'/*' not in raw
    clean = re.sub(rb'//[^\n]*', lambda m: b' '*len(m[0]), raw)
    result = []
    for decl in re.finditer(rb'(?m)^fn\s+(\w+)\s*\([^)]*\)\s*->\s*\w+\s*(\{)', clean):
        depth = 0
        start = decl.start(2)
        for brace in re.finditer(rb'[{}]', clean[start:]):
            depth += 1 if brace[0] == b'{' else -1
            if depth == 0:
                result.append((decl[1].decode(), start, start+brace.end()))
                break
        else:
            raise AssertionError(decl[1])
    assert len(result) == len(re.findall(rb'\bfn\b', clean)) and result[0][0] == 'main'
    return result


def inspect_cache(audit, expected, image):
    # Read the GIC2 offset table independently of the compiler's row accessors.
    data = audit.cache.read_bytes()
    head = struct.Struct('<26Q')
    q = head.unpack_from(data)
    assert (q[1], q[4], q[12], q[13], q[16]) == (len(data), 2, 0, 1, len(image))
    at = head.size + q[6] + q[8] + q[9] + 16*q[10] + q[11]
    assert len(expected) <= q[14] and 144*q[14] <= q[15]
    assert data[at+q[15]:] == image
    for i, (name, first, last) in enumerate(expected):
        have = struct.unpack_from('<3Q', data, at+144*i)
        assert have == (first, last, 1), (name, have, first, last)
    return q[14]


def verify(audit, root):
    src = stage_compiler(audit, root)
    expected = abi_spans((audit.work/'platform/abi.gy').read_bytes())
    # The only dependency of the new caller is the new leaf. Alter only the
    # body, keeping type, source order, global layout and host inputs stable.
    source = src.read_bytes()
    extra = (b'\nfn g03_span_leaf(x:i64)->i64 { return x+71; }\n'
             b'fn g03_span_caller(x:i64)->i64 { return g03_span_leaf(x); }\n')
    src.write_bytes(source+extra)
    host = audit.work/'host/windows.gya'
    original = host.read_bytes()
    marker = re.search(rb'(?m)^entry ', original)
    present = len(re.findall(rb'(?m)^bss ', original))
    assert marker and 0 < present <= 64 and b'g03-span-' not in original

    def bindings(total):
        padding = b''.join(b'bss g03-span-%d %d\n' % (i, 2048+8*i)
                           for i in range(present, total))
        host.write_bytes(original[:marker.start()]+padding+original[marker.start():])

    def check(label, mode):
        image = audit.pair(label, None, target='windows-x64', mode=mode)
        count = inspect_cache(audit, expected, image)
        events = (json.loads(row) for row in (audit.work/'events.jsonl').read_text('utf8').splitlines())
        event, = [e for e in events if e.get('cached') and e['index'] == audit.count]
        stats = json.loads(event['stdout'])['incremental']
        assert stats['cache'] == ('hit' if mode == 'noop' else 'written'), stats
        assert stats['reusedProofs'] == 0
        audit.log(abiRows=len(expected), functions=count, stats=stats, image=digest(image))
        return image, count, stats

    bindings(64)
    first, count, cold = check('64 bindings', 'refresh')
    assert cold['invalidated'] == count and cold['reusedBodies'] == 0, cold
    same, _, hit = check('same host', 'noop')
    assert same == first and hit['invalidated'] == hit['reusedBodies'] == 0, hit
    src.write_bytes(source+extra.replace(b'+71', b'+72'))
    changed, _, edit = check('body edit', 'refresh')
    assert changed != first and edit['invalidated'] == 2 and edit['reusedBodies'] > 0, edit
    saved = snapshot(audit.cache)
    bindings(65)
    audit.pair('too many bindings', None, target='windows-x64', error='S508')
    assert saved == snapshot(audit.cache)
    bindings(64)
    restored, _, _ = check('restore after rejection', 'noop')
    assert restored == changed
    return dict(abiRows=len(expected), functions=count, edit=edit)


def main():
    if not __debug__:
        raise RuntimeError('Run without -O. Assertions are the oracle.')
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--native', type=Path, default=Path.cwd())
    args = parser.parse_args()
    audit = Audit(args.compiler.resolve(strict=True), args.out.resolve())
    result = dict(ok=False)
    try:
        result.update(verify(audit, args.native.resolve(strict=True)))
        result['ok'] = True
    except BaseException as exc:
        result['failure'] = repr(exc)[:1024]
        raise
    finally:
        result['pairsStarted'] = audit.count
        audit.log(**result)
        print(json.dumps(result, sort_keys=True))


if __name__ == '__main__':
    main()
