"""Replay a real GIC2 artifact larger than the compiler's entire address quota.

Linux x64. Run on a local, executable filesystem with room for two copies
of the generated image. The optional --expect-contiguous flag is for
demonstrating the failure of the previous reader on its own source tree.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, copy_compiler, invoke, root

HEADER = struct.Struct('<26q')
ROW = struct.Struct('<18q')
PAGE = os.sysconf('SC_PAGE_SIZE') if sys.platform == 'linux' else None
GATE = """frame gate:packed_end 0 3 r12 r13 r14
  getrip r14 ctx
  call fn:packed_end
end 1"""


def digest(path):
    h = sha256()
    with path.open('rb') as f:
        for buf in iter(lambda: f.read(1 << 18), b''):
            h.update(buf)
    return h.hexdigest()


def program(steps):
    # A large entry body occupies more than a page. Its shorter edit
    # retains the signatures and removes the artificial alignment gap.
    return (b'@spec {range0:0 99 proof:exhaustive result:add(x0,1)}\n'
            b'fn checked(x:i64)->i64{return x+1;}\n'
            b'fn other(y:i64)->i64{return y*2;}\n'
            b'fn main(x:i64)->i64{var y=x;\n' +
            b'y=(y*3+1)%97;\n' * steps +
            b'return checked(x)+other(x)+y;}\n')


def answer(n, steps):
    y = n
    for _ in range(steps):
        y = (y*3+1) % 97
    return n*3+1+y


def run_build(compiler, folder, cache=True, limit=None, file_limit=None):
    import resource

    def restrict():
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        if file_limit is not None:
            resource.setrlimit(resource.RLIMIT_FSIZE, (file_limit, file_limit))

    cmd = [compiler, 'build', 'unit.gy', '-o', 'out']
    if cache:
        cmd += ['--incremental', 'state.gic']
    p = subprocess.run(cmd, cwd=folder, input=b'', env={'PATH': ''}, capture_output=True,
                       preexec_fn=restrict if limit else None)
    assert p.returncode in (0, 1) and not p.stderr, p
    reply = json.loads(p.stdout)
    assert reply['ok'] == (p.returncode == 0), reply
    return reply


def address_limit(compiler, folder):
    # Calibrate against a fresh, useful, checked build. Start with the
    # compiler's actual ELF load geometry and increase the quota by a
    # fraction of that geometry until both publications fit.
    raw = compiler.read_bytes()
    assert raw[:7] == b'\x7fELF\x02\x01\x01'
    offset, = struct.unpack_from('<Q', raw, 32)
    width, count = struct.unpack_from('<HH', raw, 54)
    rows = [struct.unpack_from('<II6Q', raw, offset+i*width) for i in range(count)]
    end = max(r[3]+r[6] for r in rows if r[0] == 1)
    step = ((end + 3*PAGE - 1) // (4*PAGE))*PAGE
    (folder/'unit.gy').write_bytes(program(0))
    for n in range(8, 16):
        cap = n*step
        result = run_build(compiler, folder, limit=cap)
        if result.get('incremental', {}).get('cache') == 'written':
            assert int(invoke([folder/'out', '5'], folder).stdout) == answer(5, 0)
            (folder/'out').unlink()
            (folder/'state.gic').unlink()
            return cap + step
        assert result.get('code') == 'S501' or result['incremental']['cache'] == 'bypass', result
        (folder/'out').unlink(missing_ok=True)
    raise AssertionError('could not calibrate the address quota')


def gap_compiler(compiler, folder, position):
    # In an isolated host, request an additional alignment gap only after
    # a main body larger than one page. This changes no cache operations.
    copy_compiler(folder)
    host = folder/'host/linux.gya'
    source = host.read_text('ascii')
    assert source.count(GATE) == 1
    adapter = f"""frame gate:packed_end 0 3 r12 r13 r14
  getrip r14 ctx
  mov r12 rcx
  call fn:packed_end
  test rax
  jl stream-end
  test r12
  jne stream-end
  ld r13 r14 40
  addi r13 {PAGE}
  cmp rax r13
  jbe stream-end
  imm r13 {position}
  cmp rax r13
  jae stream-end
  imm rcx {position+PAGE}
  ld rdx r14 0
  call code-space
  test rax
  je stream-failed
  st r13 r14 0
  mov rax r13
  jmp stream-end
label stream-failed
  imm rax -1
label stream-end
end 1"""
    host.write_text(source.replace(GATE, adapter), 'ascii')
    probe = folder/'probe'
    invoke([compiler, 'rebuild', '-o', probe], folder, timeout=180)
    return probe


def header(cache):
    with cache.open('rb') as f:
        q = HEADER.unpack(f.read(HEADER.size))
    assert q[1] == cache.stat().st_size and q[4] == 2 and q[14] == 3
    table = HEADER.size+q[6]+q[8]+q[9]+16*q[10]+q[11]
    assert table + q[15] + q[16] == q[1]
    return q, table


# Linux task I/O accounting includes waited children. The harness
# reads /proc/self/io on each side of the build only, excluding its
# own validation reads. Page-cache hits count toward rchar.
def character_count():
    try:
        rows = Path('/proc/self/io').read_text().splitlines()
    except OSError:
        return None
    return int(dict(line.split(': ') for line in rows)['rchar'])


def producer_trial(compiler, folder):
    # A producer overlay larger than the *entire* child's quota cannot
    # be mapped or duplicated into the writer, even as a private view.
    from shutil import copyfile

    cap = address_limit(compiler, folder)
    src, out, cache = [folder/p for p in ('unit.gy', 'out', 'state.gic')]
    producer = folder/'overlay'
    copyfile(compiler, producer)
    producer.chmod(0o700)
    marker = sha256(src.read_bytes()).digest()[:-1]
    with producer.open('r+b') as f:
        f.seek(cap+PAGE)
        f.write(marker)
    extent = producer.stat().st_size
    assert extent > cap
    full = run_build(compiler, folder, False, cap)
    assert full['ok']
    baseline = digest(out)
    out.unlink()

    def run(state):
        result = run_build(producer, folder, True, cap)
        assert result['ok'] and result['incremental']['cache'] == state, result
        assert digest(out) == baseline
        out.unlink()

    run('written')
    with cache.open('rb') as f:
        fields = HEADER.unpack(f.read(HEADER.size))
        assert fields[6] == extent and fields[1] == cache.stat().st_size > extent
        f.seek(HEADER.size+extent-len(marker))
        assert f.read(len(marker)) == marker
    before = digest(cache)
    first = character_count()
    result = run_build(producer, folder, True, cap)
    last = character_count()
    assert result['ok'] and result['incremental']['cache'] == 'hit',result
    reads = None if first is None or last is None else last-first
    assert digest(cache) == before and digest(out) == baseline
    out.unlink()
    # Read the snapshot once, the running producer once, and only the
    # small non-producer ranges again. An extra producer pass exceeds
    # this budget. A system without task I/O accounting omits the metric.
    if reads is not None:
        assert fields[1]+extent <= reads < fields[1]+2*extent, reads
    with producer.open('r+b') as f:
        f.seek(extent-1)
        f.write(bytes([marker[-1]^1]))
    run('written')
    assert digest(cache) != before
    run('hit')
    with cache.open('r+b') as f:
        f.seek(HEADER.size+extent-1)
        f.write(marker[-1:])
    broken = digest(cache)
    run('bypass')
    assert digest(cache) == broken
    return dict(addressLimit=cap,producerBytes=extent,cacheBytes=fields[1],
                hitReadBytes=reads,passed=5)


def trial(compiler, folder, expect_contiguous):
    cap = address_limit(compiler, folder)
    probe = gap_compiler(compiler, folder, cap+PAGE)
    src, out, cache = [folder/name for name in ('unit.gy', 'out', 'state.gic')]
    checks = []

    def build(label, steps, mode, limit=None, account=None):
        first = character_count() if account is not None else None
        result = run_build(probe, folder, mode is not None, limit)
        if first is not None:
            account['hitReadBytes'] = character_count() - first
        assert result['ok'], (label, result)
        stats = result.get('incremental', {})
        assert stats.get('cache') == mode, (label, result)
        for x in (0, 7, 91):
            assert int(invoke([out, str(x)], folder).stdout) == answer(x, steps)
        sha = digest(out)
        out.unlink()
        checks.append(label)
        return sha, stats

    # Move the first i64 row field across a page boundary. The test does
    # not require a particular reader window width.
    build('calibration', 0, 'written', cap)
    q, start = header(cache)
    prefix = start-q[11]
    cache.unlink()
    steps = PAGE // 8
    large = program(steps)
    boundary = 32*PAGE
    pad = b' '*((-3-prefix-len(large)) % boundary)
    src.write_bytes(large+pad)
    expected, _ = build('fresh', steps, None)
    cold, _ = build('stored', steps, 'written', None if expect_contiguous else cap)
    q, table = header(cache)
    assert cold == expected and q[16] > cap and table % boundary == boundary-3
    with cache.open('rb') as f:
        f.seek(table)
        rows = [ROW.unpack(f.read(ROW.size)) for _ in range(q[14])]
    # Prove that retained bodies and leaf proof evidence occupy bytes
    # beyond the quota, not just the padding at the end of an image.
    leaf, body = rows[1][14], rows[2][11]
    assert cap < leaf < q[16] and rows[1][15] > 0 and rows[1][16] > 0, rows
    assert cap < body < q[16] and rows[2][12] > 0, rows
    before = digest(cache)
    stat = cache.stat()
    report = dict(compiler=digest(compiler), compilerLoadQuota=cap, artifactBytes=q[16],
                  cacheBytes=q[1], artifactHash=expected, tableOffset=table,
                  leafOffset=leaf, bodyOffset=body, checks=checks)
    if expect_contiguous:
        failure = run_build(probe, folder, cache=False, limit=cap)
        assert failure.get('code') == 'S501' and not out.exists(), failure
        checks.append('freshTooLarge')
        failure = run_build(probe, folder, limit=cap)
        assert failure.get('code') == 'S501' and not out.exists(), failure
        assert digest(cache) == before
        return dict(report, oldReaderFailure=failure, passed=len(checks)+1)
    assert build('boundedFresh',steps,None,cap)[0] == expected
    hit, _ = build('boundedHit', steps, 'hit', cap, report)
    if 'hitReadBytes' in report:
        # Reads include the original source and repeated boundary windows.
        # A second artifact pass would exceed the upper bound.
        minimum = q[1] + q[6]
        assert minimum <= report['hitReadBytes'] < minimum + q[16], report
    assert hit == expected and digest(cache) == before
    assert (cache.stat().st_ino, cache.stat().st_mtime_ns) == (stat.st_ino, stat.st_mtime_ns)
    # Damage after the last function cannot be caught by comparing just
    # the key, the graph or even all recorded function bodies. Keep this
    # candidate private until both whole-generation checks have passed.
    with cache.open('r+b') as f:
        f.seek(-1, os.SEEK_END)
        original = f.read(1)
        f.seek(-1, os.SEEK_END)
        f.write(bytes([original[0] ^ 1]))
    bad = digest(cache)
    assert bad != before
    # The fresh build now fits in RAM. Reject publication one byte
    # short of the required output and preserve the damaged snapshot.
    failure = run_build(probe, folder, limit=cap, file_limit=q[16]-1)
    assert failure.get('code') == 'S501' and not out.exists(), failure
    assert digest(cache) == bad
    checks.append('damagedHitNoOutput')
    rebuilt, stats = build('damagedHitBypass', steps, 'bypass', cap)
    assert rebuilt == expected and digest(cache) == bad
    assert stats['reusedBodies'] == stats['reusedProofs'] == 0
    with cache.open('r+b') as f:
        f.seek(-1, os.SEEK_END)
        f.write(original)
    assert digest(cache) == before
    src.write_bytes(program(0)+pad)
    changed, _ = build('editedReference', 0, None, cap)
    assert changed != expected
    # Reject damage in a late leaf before reading any cached code or
    # proof. Preserve the corrupted file until the caller repairs it.
    at = table + q[15] + leaf
    with cache.open('r+b') as f:
        f.seek(at)
        original = f.read(1)
        f.seek(at)
        f.write(bytes([original[0] ^ 1]))
    damaged = digest(cache)
    bad, stats = build('lateCorruption', 0, 'bypass', cap)
    assert bad == changed and digest(cache) == damaged != before
    assert stats['reusedBodies'] == stats['reusedProofs'] == 0
    with cache.open('r+b') as f:
        f.seek(at)
        f.write(original)
    assert digest(cache) == before
    edited, stats = build('boundedEdit', 0, 'written', cap)
    assert edited == changed and cache.stat().st_size < cap
    assert stats['invalidated'] == stats['reusedBodies'] == stats['reusedProofs'] == 1, stats
    assert build('editedHit', 0, 'hit', cap)[0] == edited
    return dict(report, edit=stats, passed=len(checks))


def pe_trial(compiler, folder):
    """Publish PE with code, .pdata and .reloc beyond the loader quota."""
    cap = address_limit(compiler, folder)
    probe = gap_compiler(compiler, folder, cap+PAGE)
    # The worker exchange still has a flat code store. Route this
    # otherwise identical, isolated build through that allocator.
    host = folder/'host/linux.gya'
    code = host.read_text('ascii')
    assert code.count('  call code-grow\n') == 1
    host.write_text(code.replace('  call code-grow\n','  jmp flat-code\n'),'ascii')
    flat = folder/'flat'
    invoke([compiler,'rebuild','-o',flat],folder,timeout=180)
    src, out, cache = [folder/name for name in ('unit.gy', 'out.exe', 'state.gic')]
    src.write_bytes(program(PAGE//8))
    target = ['build', src, '-o', out, '--target', 'windows-x64']
    invoke([flat,*target],folder)
    expected = digest(out)
    size = out.stat().st_size
    assert size > cap
    out.unlink()
    import resource
    def restricted(tool,extra=()):
        def apply_limit():
            resource.setrlimit(resource.RLIMIT_AS, (cap,cap))
        p = subprocess.run([tool,*target,*extra],cwd=folder,env={'PATH':''},
                           capture_output=True,timeout=100,preexec_fn=apply_limit)
        assert p.returncode in (0,1) and not p.stderr, p
        result = json.loads(p.stdout)
        assert result['ok'] == (p.returncode == 0), p
        return result

    failure = restricted(flat)
    assert failure.get('code') == 'S501' and not out.exists(), failure
    fresh = restricted(probe)
    assert fresh['ok'] and out.stat().st_size == size and digest(out) == expected, fresh
    # Read offsets from the PE header itself and check real section bytes.
    with out.open('rb') as f:
        head = f.read(PAGE)
        pe, = struct.unpack_from('<I',head,60)
        assert head[pe:pe+4] == b'PE\x00\x00'
        machine,count,width = struct.unpack_from('<HH12xH',head,pe+4)
        assert machine == 0x8664
        sections = {}
        for i in range(count):
            at = pe+24+width+40*i
            name, length, off = struct.unpack_from('<8s8xII',head,at)
            if length:
                assert 0 < off <= size-length
                sections[name.rstrip(b'\0').decode()] = (off,length)
        for label in ('.pdata','.reloc'):
            pos, length = sections[label]
            assert pos > cap, sections
            f.seek(pos)
            assert any(f.read(length)), label
    out.unlink()
    for mode in ('written','hit'):
        stats = restricted(probe,['--incremental',cache])
        assert stats['incremental']['cache'] == mode and digest(out)==expected,stats
        out.unlink()
    return dict(quota=cap,bytes=size,sections=sections,sha256=expected,passed=6)


def wide_text(compiler, folder, bits):
    """Place actual checked code beyond 32-bit raw offsets on a sparse filesystem."""
    cap = address_limit(compiler,folder)
    boundary = 1 << bits
    assert boundary > cap
    unit, out = folder/'unit.gy', folder/'out'
    probe = gap_compiler(compiler,folder,boundary+PAGE)
    steps = PAGE // 8
    unit.write_bytes(program(steps))
    result = run_build(probe,folder,False,cap)
    assert result['ok'], result
    info = out.stat()
    with out.open('rb') as f:
        assert f.read(6) == b'\x7fELF\x02\x01'
        f.seek(64+56)
        text = struct.unpack('<II6Q',f.read(56))
        assert text[0] == 1 and text[1] & 1
        end = text[2]+text[5]
        assert boundary < end < info.st_size, text
        f.seek(64+3*56)
        data = struct.unpack('<II6Q',f.read(56))
        assert data[2] >= end and data[2]+data[5] == info.st_size, data
        f.seek(boundary-PAGE)
        assert f.read(PAGE) == bytes(PAGE)
        f.seek(boundary)
        assert any(f.read(end-boundary))
    blocks = info.st_blocks*512
    assert blocks < cap, (blocks,cap)
    for x in (0, 7, 91):
        assert int(invoke([out,str(x)],folder).stdout) == answer(x,steps)
    return dict(compilerQuota=cap,bytes=info.st_size,allocated=blocks,
                textEnd=end,dataOffset=data[2],executions=3,passed=7)


if __name__ == '__main__':
    if sys.platform != 'linux' or not __debug__:
        raise SystemExit('Linux x64 and enabled assertions are required.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--work', type=Path, default=root/'build')
    parser.add_argument('--expect-contiguous', action='store_true')
    parser.add_argument('--pe', action='store_true',
                        help='also compare paged PE output with a flat compiler under an address quota')
    parser.add_argument('--wide-text', action='store_true',
                        help='also place a real ELF text body beyond 4 GiB on a sparse filesystem')
    args = parser.parse_args()
    with TemporaryDirectory(prefix='ic-stream-', dir=args.work.resolve()) as tmp:
        result = trial(args.compiler.resolve(), Path(tmp), args.expect_contiguous)
    if not args.expect_contiguous:
        with TemporaryDirectory(prefix='ic-producer-', dir=args.work.resolve()) as tmp:
            result['producer'] = producer_trial(args.compiler.resolve(), Path(tmp))
            result['passed'] += result['producer']['passed']
    if args.pe:
        with TemporaryDirectory(prefix='ic-pe-', dir=args.work.resolve()) as tmp:
            result['pe'] = pe_trial(args.compiler.resolve(), Path(tmp))
            result['passed'] += result['pe']['passed']
    if args.wide_text:
        with TemporaryDirectory(prefix='ic-wide-', dir=args.work.resolve()) as tmp:
            result['wideText'] = wide_text(args.compiler.resolve(),Path(tmp),32)
            result['passed'] += result['wideText']['passed']
    print(json.dumps(result))
