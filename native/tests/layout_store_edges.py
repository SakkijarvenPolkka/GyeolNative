"""Boundary and mixed-module checks for ordinary hosted store_field statements."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root, suffix, dev_command, dev_success

prefix = 'struct Prefix @layout(16,8) { code:u8, count:u32, tail:i64 }\n'
targets = ('linux-x64', 'windows-x64')
checks = 0


def check(ok, why):
    global checks
    if not ok:
        raise AssertionError(why)
    checks += 1


def cli(*args, error=False):
    return json.loads(invoke(dev_command(cc, *args), work, int(error)).stdout)


def extent():
    # A single byte at the last unaligned address is legal. The empty
    # slice at the end of that same allocation must fail before the RHS.
    app = build("""
struct Byte @layout(1,1) { key:u8 }
fn value()->i64 { write("V"); return 255; }
fn main(i:i64)->unit {
    let b=stdin_bytes();
    store_field(Byte,key,byte_slice(b,i,8),value());
    write_bytes(b);
}
""")
    raw = b'ABCDEFGH'
    check(invoke([app, '7'], work, raw=raw).stdout == b'VABCDEFG\xff', 'last byte')
    p = invoke([app, '8'], work, 2, raw=raw)
    check(not p.stdout and p.stderr.startswith(b'R007 '), p)

    # Deliberately select the first field. If a compiler truncated sizeof
    # to 32 bits, the narrowed layout would fit this 8-byte view. No large
    # buffer or access to the distant member is needed to tell them apart.
    for ty, width in [('u8', 1), ('u16', 2), ('u32', 4), ('i64', 8)]:
        layout = f'struct Sparse @layout({2**32+width},{width}) {{ tag:u8, far:{ty} @offset(4294967296) }}'
        src = layout+"""
fn rhs()->i64 { write("V"); return 99; }
fn main()->unit {
    let b=stdin_bytes();
    store_field(Sparse,tag,b,rhs());
    write_bytes(b);
}
"""
        p = invoke([build(src)], work, 2, raw=raw)
        check(not p.stdout and p.stderr.startswith(b'R007 '), (ty, p))
        # An explicitly wrong length calculation would let the first byte
        # change. Exercise the counterexample with ordinary checked indexing.
        narrow = layout+"""
fn main()->unit {
    let b=stdin_bytes();
    if array_len(b)>=(sizeof(Sparse) & 0xffffffff) { b[0]=99; }
    write_bytes(b);
}
"""
        check(invoke([build(narrow)], work, raw=raw).stdout == b'cBCDEFGH', ty)


def evaluation():
    # Observe the alias before the outer store, including a nested store
    # and changes to a padding byte and the outer destination itself.
    src = prefix+"""
fn mark_start(x:i64)->i64 { write("A"); return x; }
fn mark_end(x:i64)->i64 { write("B"); return x; }
fn rhs(b:[]mut u8,n:i64)->i64 {
    write("C");
    store_field(Prefix,code,byte_slice(b,24,40),101);
    b[9]=77;
    b[15]=42;
    write_bytes(b);
    return n;
}
fn main(lo:i64,hi:i64,n:i64)->unit {
    let b=stdin_bytes();
    let alias:[]u8=b;
    store_field(Prefix,count,byte_slice(b,mark_start(lo),mark_end(hi)),rhs(b,n));
    write_bytes(alias);
}
"""
    app = build(src)
    raw = bytes(range(48))
    # Fixed byte strings, independent of layout queries and compiler metadata.
    before = raw[:9]+b'M'+raw[10:15]+b'*'+raw[16:24]+b'e'+raw[25:]
    after = before[:12]+b'\x4c\x3b\xa2\xf1'+before[16:]
    for end in (24, 48):
        p = invoke([app, '8', str(end), str(0xf1a23b4c)], work, raw=raw)
        check(p.stdout == b'ABC'+before+after, p)
    for lo, hi, n, seen in [(8, 23, 42, b'AB'), (4, 20, 42, b'AB'),
                             (8, 24, -1, b'ABC'+before), (8, 24, 2**32, b'ABC'+before)]:
        p = invoke([app, str(lo), str(hi), str(n)], work, 2, raw=raw)
        check(p.stdout == seen and p.stderr.startswith(b'R007 '), p)


def permissions():
    # Same-size, one-letter edits in a second unit switch a nested borrow
    # from writable to a read-only alias or a packed constant. A failed
    # edit must not publish a program or replace the last valid cache.
    types, entry = work/'types.gy', work/'entry.gy'
    types.write_bytes(b'struct Byte @layout { key:u8 }\n')
    lead = ('// 결 🌱\r\nconst k:[]u8=[11];\r\nfn main()->unit { '
            'let b=bytes(1); let r:[]u8=b; store_field(Byte,key,').encode()
    for target in targets:
        cache = work/(target+'.gic')
        flags = ['--target', target]
        saved = None
        for index, name in enumerate(('b', 'r', 'b', 'k', 'b')):
            view = f'byte_slice(byte_slice({name},0,1),0,1)'.encode()
            lo, hi = len(lead), len(lead)+len(view)
            header = b'\xef\xbb\xbf'+f'//%gy1 1\r\n//% {lo} {hi} 12 123 157\r\n'.encode()
            source = header+lead+view+b',42);write_bytes(b);}'
            entry.write_bytes(source)
            bad = name != 'b'
            full = work/(target+str(index)+'-full'+suffix)
            fast = work/(target+str(index)+'-fast'+suffix)
            normal = cli('build-many', '-o', full, types, entry, *flags, error=bad)
            result = cli('build-many', '--jobs', '2', '-o', fast, types, entry,
                         *flags, '--incremental', cache, error=bad)
            if bad:
                info = cli('check-many', types, entry, '--json', *flags, error=True)
                check(info == normal == result and info['code'] == 'S305', result)
                recovery = cli('check-many', types, entry, '--json', '--fix-suggestions', *flags, error=True)
                check(recovery['diagnostics'] == [info], recovery)
                check((info['symbol'], info['argIndex'], info['expected'], info['actual']) ==
                      ('store_field', 3, '[]mut u8', '[]u8'), info)
                check(info['fileIndex'] == 2 and info['origin'] == dict(file=12, start=123, end=157), info)
                check(info['span'] == dict(start=len(header)+lo, end=len(header)+hi), info)
                check(not full.exists() and not fast.exists() and cache.read_bytes() == saved, name)
                check(entry.read_bytes() == source, name)
            else:
                check(result['incremental']['cache'] == ('hit' if index else 'written'), result)
                check(fast.read_bytes() == full.read_bytes(), target)
                if target == host:
                    check(invoke([fast], work).stdout == b'*', name)
                saved = cache.read_bytes()


def proof_boundary():
    # Bind the decoded helper to the exact leaf offsets on both targets.
    # The writes in put_count have no machine proof of their own.
    src = prefix+"""
@spec { range0:0 7 result:add(x0,3) }
@machine_contract { target:x86_64 max_bytes:64 }
fn increase(n:i64)->i64 { return n+3; }
fn put_count(b:[]mut u8,n:i64)->unit { store_field(Prefix,count,b,increase(n)); }
fn main()->unit { let b=bytes(16); put_count(b,6); write_bytes(b); }
"""
    path = work/'mixed.gy'
    path.write_bytes(src.encode())
    for target in targets:
        flags = ['--target', target]
        check(cli('check', '--export', path, '--json', *flags) == dev_success(), target)
        info = cli('inspect', path, '--json', *flags)
        machine = {f['name']: f['machine'] for f in info['functions']}
        helper = machine['increase']['leaf']
        private = machine['put_count']
        check(private['body'] and private['leaf'] is None and private['proof'] is None, private)
        app = build(src, target=target)
        obj = build(src, 'object', target=target)
        header = build(src, 'header', target=target)
        leaf, = build(src, 'proof', target=target)['exports']
        check(leaf['symbol'] == 'increase' and b'increase' in header and b'put_count' not in header, leaf)
        raw = bytes.fromhex(leaf['hex'])
        p = leaf['offset']
        check(raw and raw == obj[p:p+len(raw)] == app.read_bytes()[helper['start']:helper['end']], leaf)
        # A correct arithmetic proof cannot establish where a private
        # caller stored the result. Only the byte oracle sees this edit.
        wrong = src.replace('Prefix,count,b', 'Prefix,tail,b')
        changed, = build(wrong, 'proof', target=target)['exports']
        check(changed['hex'] == leaf['hex'], changed)
        if target == host:
            correct = invoke([app], work).stdout
            misplaced = invoke([build(wrong)], work).stdout
            check(correct == bytes(4)+b'\x09'+bytes(11), target)
            check(misplaced == bytes(8)+b'\x09'+bytes(7) and misplaced != correct, misplaced)
        tiny = src.replace('max_bytes:64', 'max_bytes:1')
        for verb in ('check', 'build', 'object', 'header', 'proof'):
            fail = build(tiny, verb, 'S324', target)['contractFailure']
            check((fail['reason'], fail['limit'], fail['actual']) == ('max_bytes', 1, len(raw)), fail)


if __name__ == '__main__':
    with TemporaryDirectory(prefix='store-edges-', dir=root/'build') as tmp:
        work = Path(tmp)
        build = ModuleBuilder(work, check)
        extent()
        evaluation()
        permissions()
        proof_boundary()
    print(json.dumps(dict(passed=checks, host=host, targets=targets)))
