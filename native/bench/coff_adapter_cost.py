r"""Measure the fixed Windows COFF entry independently of its verified leaf.

From native/ on Windows x64 with build/gyeol.exe and a local Zig C driver:
  python -B bench/coff_adapter_cost.py --zig C:\tools\zig.exe --out build\cost-run1
Use a fresh directory. Run outside other builds for publishable measurements.
The DLL, side-by-side records and unfiltered raw timings stay in that directory.
No private entry or test shim is part of the exported ABI.
"""
import argparse
import ctypes as ct
from hashlib import sha256
import json
import os
from pathlib import Path
import platform
from statistics import median, quantiles
import struct
import subprocess
import sys
from time import perf_counter_ns

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tests'))
from variants import root, cc, invoke
from exports import validate_elf
from coff import windows_artifacts, validate_pe, start_code, end_code

MODES = ('public', 'leaf', 'inline', 'full', 'no_xmm')
CASES = {'affine': MODES, 'premul': MODES + ('no_gpr', 'no_saves'),
         'swap_components': ('public', 'leaf')}
BATCHES = [(k, v) for k, modes in CASES.items() for v in modes]
MASK = (1 << 64) - 1


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def prepare(work, zig, phase):
    # Keep the public byte-pipeline main and its independent expected output.
    source = work / 'profiles.gy'
    source.write_bytes(b'\n'.join(
        (root / 'examples' / (name + '.gy')).read_bytes().split(b'fn main(')[0]
        for name in ('affine', 'premul', 'premultiply_rgba8_asm')) +
        b'\n' + (root / 'examples/byte_pipeline.gy').read_bytes())
    for target in ('windows-x64', 'linux-x64'):
        invoke([cc, 'check', '--export', source, '--json', '--target', target], work)
    image = work / 'profiles.exe'
    invoke([cc, 'build', source, '-o', image, '--target', 'windows-x64'], work)
    assert invoke([image], work).stdout.strip() == b'181'
    for verb, ext in (('object', 'o'), ('proof', 'json')):
        invoke([cc, verb, source, '-o', work / ('reference.' + ext),
                '--target', 'linux-x64'], work)
    reference = json.loads((work / 'reference.json').read_bytes())
    validate_elf((work / 'reference.o').read_bytes(), reference,
                 verified={'premultiply_rgba8'}, results={'affine': 65536},
                 lanes={'swap_components': ('u8x4', 8)})
    obj, entries = windows_artifacts(cc, source, work, reference)
    report = json.loads(obj.with_suffix('.json').read_bytes())
    rows = {f['symbol']: (f, entry) for f, entry in zip(report['exports'], entries)}
    assert set(rows) == set(CASES) | {'premultiply_rgba8'}
    defines = [f'#define MODEL_PHASE {phase}',
               '#define EACH_BATCH(X) ' + ' '.join(f'X({k},{v})' for k, v in BATCHES)]
    for name, (f, (_, body)) in rows.items():
        assert image.read_bytes().count(body) == 1
        # Carry the verified external name separately from the benchmark label.
        defines.append(f"#define ENTRY_{name} {f['linkSymbol']}")
        defines.append(f"#define LEAF_{name} {f['entryOffset'] - f['offset']}")
        if name in ('affine', 'premul'):
            assert not f['proof']['branches'] and body[-1] == 0xc3
            defines.append(f'#define INLINE_{name} ' + ','.join(map(str, body[:-1])))
    (work / 'distances.h').write_bytes(('\n'.join(defines) + '\n').encode('ascii'))
    dll = work / 'cost.dll'
    driver = [zig, 'cc', '-O2', '-msse2', '-mno-avx', '-fno-lto', '-I.']
    units = []
    for ext in ('c', 'S'):
        unit = work / ('caller-' + ext + '.obj')
        subprocess.run([*driver, '-c', Path(__file__).with_suffix('.' + ext), '-o', unit],
                       cwd=work, check=True, timeout=300)
        units.append(unit)
    subprocess.run([*driver, '-shared', *units, obj, '-o', dll],
                   cwd=work, check=True, timeout=300)
    assert validate_pe(dll, entries) == len(rows)
    return dll, rows


Batch = ct.CFUNCTYPE(ct.c_uint64, ct.c_uint64, ct.c_void_p, ct.c_uint64)


class Probe(ct.Structure):
    _fields_ = [('run', Batch), ('site', ct.c_void_p), ('entry', ct.c_void_p)]


def destination(site):
    op, disp = struct.unpack('<Bi', ct.string_at(site, 5))
    assert op == 0xe8, ('expected a direct call', op)
    return site + 5 + disp


def inspect_link(lib, rows, phase):
    # Bind every timed path to the linked code. The private reference uses
    # the very same address reached by the public adapter's relative CALL.
    probes = (Probe * len(BATCHES)).in_dll(lib, 'probes')
    table = dict(zip(BATCHES, probes))
    masks, rgba = (ct.c_uint * 2)(), ct.c_void_p()
    err = lib.check_examples(masks, ct.byref(rgba))
    assert err == 0 and list(masks) == [0, 15], (err, list(masks))
    lib.frame_depth.argtypes = [ct.c_void_p, ct.c_uint, ct.c_uint]
    facts = {}
    for name, (f, (adapter, body)) in rows.items():
        entry = rgba.value if name == 'premultiply_rgba8' else table[name, 'public'].entry
        assert ct.string_at(entry, len(adapter)) == adapter
        at = len(adapter) - len(end_code) - 5
        leaf = destination(entry + at)
        assert entry - leaf == f['entryOffset'] - f['offset']
        assert ct.string_at(leaf, len(body)) == body
        frame = lib.frame_depth(entry, len(adapter), at)
        assert frame == 88, (name, frame)
        facts[name] = dict(leaf=f['proof'], arithmetic=f['arithmetic'],
                           adapterBytes=len(adapter), entryFrameBytes=frame,
                           bytesBelowEntryRspInLeaf=frame + 8,
                           adapterHex=adapter.hex(), leafHex=body.hex(),
                           entryMod64=entry % 64, leafMod64=leaf % 64, sitesMod64={})
        for mode in CASES.get(name, ()):
            probe = table[name, mode]
            assert probe.entry == entry
            facts[name]['sitesMod64'][mode] = probe.site % 64
            if mode == 'inline':
                assert ct.string_at(probe.site, len(body)-1) == body[:-1]
                continue
            address = destination(probe.site)
            if mode in ('public', 'leaf'):
                assert address == (entry if mode == 'public' else leaf)
                continue
            # The full model must match the actual entry modulo rel32.
            # Strip only the named save pairs, retaining frame depth.
            assert address % 64 == phase, (mode, address % 64, phase)
            setup = adapter[len(start_code):at]
            head, tail = start_code, end_code
            if mode in ('no_xmm', 'no_saves'):
                head, tail = head[:6], tail[12:]
            if mode in ('no_gpr', 'no_saves'):
                head = bytes.fromhex('4883ec58') + head[6:]
                tail = tail[:-7] + bytes.fromhex('4883c458c3')
            pc = address + len(head) + len(setup)
            assert ct.string_at(address, pc-address) == head + setup
            assert destination(pc) == leaf
            assert ct.string_at(pc+5, len(tail)) == tail
            assert lib.frame_depth(address, pc+5+len(tail)-address, pc-address) == frame
    return table, dict(exports=facts, clobberMask=dict(public=masks[0], privateLeaf=masks[1]),
                       maskOrder=['RDI', 'RSI', 'XMM6', 'XMM7'], affineCases=65536,
                       premulLaneCases=65536, programOutput=181)


def trial(fn, name, size, n):
    # Prepare input and check the entire output outside the timer.
    data = bytes((13*i+7) % 256 for i in range(size))
    answer = 0
    if name == 'affine':
        q, r = divmod(n, 32)
        answer = 3*(496*q + r*(r+1)//2) + 5*n
    elif name == 'premul':
        x = [0, 1, 2, 77, 128, 177, 205, 255]
        y = [3, 44, 85, 57, 149, 229, 211, 255]
        data = struct.pack('<24H', *x, *y, *([128]*8))
        result = struct.pack('<8H', *((a*b+127)//255 for a, b in zip(x, y)))
        answer = n*sum(struct.unpack('<QQ', result))
    expected = bytearray(data)
    if name == 'swap_components' and n % 2:
        expected[::4], expected[2::4] = data[2::4], data[::4]
    guard = b'\xa5'*16
    area = ct.create_string_buffer(len(data)+48)
    p = (ct.addressof(area)+31) & -16
    ct.memmove(p-16, guard+data+guard, len(data)+32)
    cpu = ct.windll.kernel32.GetCurrentProcessorNumber
    start_cpu = cpu()
    start_cycles = thread_cycles()
    t0 = perf_counter_ns()
    got = fn(n, p, size)
    elapsed = perf_counter_ns() - t0
    cycles = thread_cycles() - start_cycles
    end_cpu = cpu()
    assert got == answer & MASK, (name, n, got, answer & MASK)
    assert ct.string_at(p-16, len(data)+32) == guard+expected+guard, (name, n, size)
    return [elapsed, start_cpu, end_cpu, cycles]


def comparisons(iterations):
    for name in ('affine', 'premul'):
        for a, b in [('public', 'leaf'), ('leaf', 'inline'),
                     ('public', 'full'), ('full', 'no_xmm')]:
            yield name, 0, iterations, a, b
    for a, b in [('full', 'no_gpr'), ('no_xmm', 'no_saves'),
                 ('no_gpr', 'no_saves'), ('full', 'no_saves')]:
        yield 'premul', 0, iterations, a, b
    for size in (0, 4, 16, 256, 4096):
        n = iterations * 32 // max(32, size)
        yield 'swap_components', size, n, 'public', 'leaf'


def summary(record):
    n = record['iterations']
    xs = [a[0]/n for order, a, b in record['raw']]
    ys = [b[0]/n for order, a, b in record['raw']]
    diff = [x-y for x, y in zip(xs, ys)]
    cycles = [(a[3]-b[3])/n for _, a, b in record['raw']]
    def quartiles(data):
        return quantiles(data, n=4, method='inclusive')
    return dict(aNs=quartiles(xs), bNs=quartiles(ys), pairedDeltaNs=quartiles(diff),
                pairedDeltaThreadCycles=quartiles(cycles),
                abMedianNs=median(diff[::2]), baMedianNs=median(diff[1::2]),
                positivePairs=sum(d > 0 for d in diff),
                changedCpuEnds=sum(s[1] != s[2] for _, a, b in record['raw'] for s in (a, b)))


def thread_cycles():
    # Keep the Windows per-thread counter distinct from elapsed time.
    value = ct.c_uint64()
    k32 = ct.windll.kernel32
    if not k32.QueryThreadCycleTime(ct.c_void_p(k32.GetCurrentThread()), ct.byref(value)):
        raise ct.WinError()
    return value.value


def system_times():
    times = [ct.c_uint64() for _ in range(3)]
    if not ct.windll.kernel32.GetSystemTimes(*(ct.byref(x) for x in times)):
        raise ct.WinError()
    return [t.value for t in times]


def measure(table, args):
    records = [dict(name=k, bytes=size, iterations=n, a=a, b=b, raw=[])
               for k, size, n, a, b in comparisons(args.iterations)]
    for k, v in BATCHES:
        for n in (0, 1, 32, 65537):
            trial(table[k, v].run, k, 16 if k == 'swap_components' else 0, n)
    def run(row, tag):
        return trial(table[row['name'], tag].run, row['name'], row['bytes'], row['iterations'])
    for row in records:
        for tag in (row['a'], row['b']):
            run(row, tag)
    before = system_times()
    for i in range(args.rounds):
        # Rotate block position. Within each contrast alternate AB, BA and
        # retain both samples under their original names even in BA order.
        start = i % len(records)
        for row in records[start:] + records[:start]:
            a, b = row['a'], row['b']
            if i % 2:
                y, x = run(row, b), run(row, a)
            else:
                x, y = run(row, a), run(row, b)
            row['raw'].append(['BA' if i % 2 else 'AB', x, y])
    idle, kernel, user = [x-y for x, y in zip(system_times(), before)]
    for row in records:
        row.update(summary(row))
    return records, 100*(1-idle/(kernel+user)) if kernel+user else None


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--zig', type=Path, required=True)
    cli.add_argument('--out', type=Path, required=True)
    cli.add_argument('--iterations', type=int, default=1000003)
    cli.add_argument('--rounds', type=int, default=24)
    cli.add_argument('--phase', type=int, choices=(0, 16, 32, 48), default=0,
                     help='model entry offset modulo 64 for a layout sensitivity check')
    cli.add_argument('--cpu', type=int, help='optional Windows logical CPU for the measuring thread')
    args = cli.parse_args()
    if sys.platform != 'win32' or platform.machine().lower() not in ('amd64', 'x86_64') or not __debug__:
        cli.error('requires Windows x64 and enabled Python assertions')
    if not 4 <= args.rounds <= 256 or args.rounds % 2 or not 4096 <= args.iterations <= 100000000:
        cli.error('use an even 4..256 rounds and 4096..100000000 iterations')
    if args.cpu is not None and not 0 <= args.cpu < min(64, os.cpu_count()):
        cli.error('invalid logical CPU')
    zig, work = args.zig.resolve(strict=True), args.out.resolve()
    work.mkdir()
    dll, rows = prepare(work, zig, args.phase)
    lib = ct.WinDLL(str(dll))
    table, checks = inspect_link(lib, rows, args.phase)
    k32 = ct.windll.kernel32
    k32.GetCurrentThread.restype = ct.c_void_p
    if args.cpu is not None:
        affinity = k32.SetThreadAffinityMask
        affinity.argtypes = [ct.c_void_p, ct.c_size_t]
        affinity.restype = ct.c_size_t
        thread = k32.GetCurrentThread()
        original = affinity(thread, 1 << args.cpu)
        if not original:
            raise ct.WinError()
    try:
        pairs, busy = measure(table, args)
    finally:
        if args.cpu is not None and not affinity(thread, original):
            raise ct.WinError()
    report = dict(platform=platform.platform(), cpu=platform.processor(), logicalCpu=args.cpu,
                  compiler=invoke([cc, '--version'], work).stdout.decode().strip(),
                  zig=subprocess.check_output([zig, 'version'], text=True).strip(),
                  hashes={p.name: digest(p) for p in [cc, dll, work/'profiles.obj',
                                                      work/'profiles.exe', work/'profiles.gy']},
                  structure=checks, systemBusyPercent=busy, modelPhase=args.phase,
                  rawFormat='order, A [batch ns, start CPU, end CPU, thread cycles], B [same]',
                  statistic='Q1, median, Q3 per iteration. Paired delta = A minus B. '
                            'Thread cycles are separate from wall ns.',
                  pairs=pairs)
    with (work / 'adapter-cost.json').open('x', encoding='utf8') as out:
        json.dump(report, out, indent=2)
    print('System busy %', busy)
    for row in pairs:
        print(row['name'], row['bytes'], row['a'], row['b'],
              *(round(row[s][1], 4) for s in ('aNs', 'bNs', 'pairedDeltaNs')),
              f"{row['positivePairs']}/{args.rounds}")
    print(work / 'adapter-cost.json')


if __name__ == '__main__':
    main()
