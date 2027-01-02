"""Static x64 audit of Gyeol loop bodies. Generated binaries are never run.

Use GNU objdump on the emitted bytes. inspect supplies candidate file intervals
and advisory IR counts only. Counts describe instruction sites, never frequency.
The dataflow model covers the low binary64 lane of scalar SSE2 in these fixtures.
Unsupported operations in audited kernels, unknown jumps and nested loops fail.
Each path is syntactic. An XMM path is a live cyclic dependency containing FP
arithmetic without a GPR or stack hop on that chain. Other operands may spill.
"""
import argparse
from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory


def require(ok, problem):
    if not ok:
        raise ValueError(problem)


def run(*args, cwd=None):
    p = subprocess.run(args, cwd=cwd, capture_output=True, timeout=90)
    require(p.returncode == 0 and not p.stderr, (args, p.returncode, p.stdout[:400], p.stderr[:400]))
    return p.stdout.decode('utf8').replace('\r', '')


def executable_ranges(raw, target):
    def read(fmt, at):
        return struct.unpack_from('<' + fmt, raw, at)
    if target == 'windows-x64':
        pe, = read('I', 60)
        magic, arch, count, size = read('4sHH12xH', pe)
        require(raw[:2] == b'MZ' and magic == b'PE\0\0' and arch == 0x8664 and
                read('H', pe+24) == (0x20b,), 'expected PE32+ AMD64')
        for i in range(count):
            n, pos, flags = read('II12xI', pe+24+size+40*i+16)
            if flags & 0x20000000:
                yield pos, pos+n
    else:
        require(raw[:6] == b'\x7fELF\x02\x01' and read('H', 18) == (62,), 'expected ELF64 AMD64')
        table, = read('Q', 32)
        width, count = read('HH', 54)
        for i in range(count):
            kind, flags, pos, n = read('IIQ16xQ', table+i*width)
            if kind == 1 and flags & 1:
                yield pos, pos+n


@dataclass(frozen=True)
class Ins:
    pc: int
    encoded: bytes
    op: str
    args: tuple


def disassembly(tool, path, raw, lo, hi):
    args = ('-D', '-z', '-w', '-b', 'binary', '-m', 'i386:x86-64', '-M', 'intel',
            '--start-address='+str(lo), '--stop-address='+str(hi))
    path = Path(path)
    if str(path).isascii():
        return run(tool, *args, path)

    # Some objdump builds use the local code page both to open the operand
    # and to echo it. Let the OS set the Unicode working directory and pass
    # only an ASCII operand. Keep the same decoder and strict output checks.
    program = Path(shutil.which(tool) or tool).resolve(strict=True)
    require(path.read_bytes() == raw, 'image changed before disassembly')
    if path.name.isascii():
        text = run(program, *args, './'+path.name, cwd=path.parent)
    else:
        with TemporaryDirectory(prefix='gyeol-decode-') as tmp:
            image = Path(tmp)/'image.bin'
            image.write_bytes(raw)
            require(image.read_bytes() == raw, 'incomplete disassembly copy')
            text = run(program, *args, image.name, cwd=tmp)
            require(image.read_bytes() == raw, 'disassembly copy changed')
    require(path.read_bytes() == raw, 'image changed during disassembly')
    return text


def decode(tool, path, raw, lo, hi):
    # Binary mode makes all addresses file offsets, including relative branches
    # within the same mapped code range. Decode zeros and require full coverage.
    text = disassembly(tool, path, raw, lo, hi)
    rows, cursor = {}, lo
    for line in text.splitlines():
        match = re.match(r'^\s*([0-9a-f]+):\s+((?:[0-9a-f]{2}\s+)+)(\S+)\s*(.*)$', line.lower())
        if not match:
            continue
        addr, data, op, operands = match.groups()
        pc, encoded = int(addr, 16), bytes.fromhex(data)
        require(pc == cursor and encoded == raw[pc:pc+len(encoded)], ('incomplete decode', line))
        require(op not in ('.byte', '(bad)', 'rex', 'data16'), ('unsupported decode', line))
        operands = operands.split('#')[0].strip()
        args = tuple(x.strip() for x in operands.split(',')) if operands else ()
        rows[pc] = Ins(pc, encoded, op, args)
        cursor += len(encoded)
    require(cursor == hi and rows, ('missing bytes', cursor, hi))
    return rows, text


def graph(rows):
    end = max(rows) + len(rows[max(rows)].encoded)
    edges, pred = {}, defaultdict(set)
    for pc, ins in rows.items():
        targets = set()
        if ins.op not in ('jmp', 'ret', 'ud2', 'int3'):
            targets.add(pc + len(ins.encoded))
        if ins.op.startswith('j'):
            require(re.fullmatch(r'0x[0-9a-f]+', ins.args[0]), ('indirect branch', ins))
            targets.add(int(ins.args[0], 16))
        for dst in targets:
            require(dst in rows or dst == end, ('branch outside body or inside instruction', ins, dst))
            pred[dst].add(pc)
        edges[pc] = targets
    start, seen = min(rows), set()
    todo = [start]
    while todo:
        pc = todo.pop()
        if pc != end and pc not in seen:
            seen.add(pc)
            todo.extend(edges[pc])
    require(end in pred, 'missing function exit')
    return edges, pred, seen, end


def natural_loops(edges, pred, seen):
    # A backward jump can enter a rotated loop. Find dominance backedges
    # before walking the actual taken branches in each natural loop.
    start = min(seen)
    dom = {p: ({p} if p == start else seen.copy()) for p in seen}
    changed = True
    while changed:
        changed = False
        for p in sorted(seen - {start}):
            new = {p} | set.intersection(*(dom[q] for q in pred[p] & seen))
            if new != dom[p]:
                dom[p], changed = new, True
    loops = defaultdict(set)
    for latch in sorted(seen):
        for header in edges[latch] & dom[latch]:
            nodes = loops[header]
            nodes.add(header)
            todo = [latch]
            while todo:
                p = todo.pop()
                if p not in nodes:
                    nodes.add(p)
                    todo.extend(pred[p] & seen)
    # Reject an irreducible residual cycle instead of reporting no loops.
    remaining = {p: {q for q in pred[p] & seen if p not in dom[q]} for p in seen}
    while remaining:
        ready = {p for p in remaining if not remaining[p]}
        require(ready, 'irreducible cycle')
        remaining = {p: ps-ready for p, ps in remaining.items() if p not in ready}
    return loops


def paths(header, nodes, edges):
    todo = [(header, [])]
    while todo:
        pc, prefix = todo.pop()
        require(pc not in prefix, 'nested cycle needs a separate analysis')
        chain = prefix + [pc]
        for dst in sorted(edges[pc] & nodes):
            if dst == header:
                yield chain
            else:
                todo.append((dst, chain))


FP = {'addsd', 'subsd', 'mulsd', 'divsd', 'sqrtsd', 'minsd', 'maxsd'}
COPY = {'mov', 'movq', 'movsd', 'movapd', 'movaps', 'movupd', 'movups', 'movdqa', 'movdqu'}
CONVERT = {'cvtsi2sd', 'cvttsd2si', 'cvtsd2si'}
COMPARE = {'cmp', 'test', 'ucomisd', 'comisd'}
INTEGER = {'add', 'sub', 'inc', 'dec', 'imul', 'and', 'or', 'xor', 'neg', 'shl', 'shr', 'sar'}
PARTS = {alias: 'r'+base for base in ('ax', 'bx', 'cx', 'dx', 'di', 'si', 'bp', 'sp')
         for alias in ('e'+base, base, base[0]+'l' if base.endswith('x') else base+'l')}


def loc(operand):
    if '[' in operand:
        return operand[operand.index('['):]
    return PARTS.get(operand, re.sub(r'^(r[0-9]+)[bdw]$', r'\1', operand))


def kind(place):
    if re.fullmatch(r'xmm[0-9]+', place):
        return 'xmm'
    if re.fullmatch(r'r(ax|bx|cx|dx|si|di|bp|sp|[0-9]+)', place):
        return 'gpr'
    if re.fullmatch(r'\[rsp(?:[+-]0x[0-9a-f]+)?\]', place):
        return 'stack'
    return 'other'


def access(ins):
    """Return written location and input locations for a low-lane transfer."""
    op = ins.op
    args = tuple(map(loc, ins.args))
    if op.startswith('j') or op in ('nop', 'call', 'int3', 'ud2', 'ret'):
        return '', ()
    if op in COMPARE:
        return '', args
    if op in COPY | CONVERT | {'movabs', 'movd', 'movzx', 'movsx', 'movsxd', 'sqrtsd'}:
        return args[0], args[1:]
    if op == 'imul' and len(args) == 3:
        return args[0], args[1:]
    if op == 'lea' or op.startswith('set'):
        return args[0], ()
    if op in {'pxor', 'xorpd', 'xorps', 'xor'} and args[0] == args[1]:
        return args[0], ()
    if op in FP | INTEGER | {'pxor', 'xorpd', 'xorps'}:
        return args[0], args
    raise ValueError(('unmodelled instruction', ins))


def demand(rows, edges, seen, end):
    # The Gyeol scalar ABI returns a word in RAX. Also retain dependencies
    # of comparisons and externally visible stores. No facts cross a call.
    need = {p: set() for p in seen}
    need[end] = {'rax'}
    changed = True
    while changed:
        changed = False
        for pc in sorted(seen, reverse=True):
            ins = rows[pc]
            dst, src = access(ins)
            after = set().union(*(need[q] for q in edges[pc]))
            before = after - {dst}
            if dst in after or ins.op in COMPARE or (dst.startswith('[') and kind(dst) == 'other'):
                before.update(s for s in src if kind(s) != 'other')
            if ins.op == 'call':
                before.clear()
            if before != need[pc]:
                need[pc], changed = before, True
    return need


def counts(instructions):
    result = dict(gprToXmm=0, xmmToGpr=0, conversions=0, fpArithmetic=0,
                  stackReads=0, stackWrites=0, calls=0, xmmCopies=0, xmmSelfCopies=0,
                  instructions=0, arithmeticOps={})
    for ins in instructions:
        result['instructions'] += 1
        dst, src = access(ins)
        if ins.op in COPY and kind(dst) == kind(src[0]) == 'xmm':
            result['xmmCopies'] += 1
            result['xmmSelfCopies'] += dst == src[0]
        if ins.op in FP:
            ops = result['arithmeticOps']
            ops[ins.op] = ops.get(ins.op, 0) + 1
        if ins.op in ('movq', 'movd'):
            pair = kind(dst), kind(src[0])
            result['gprToXmm'] += pair == ('xmm', 'gpr')
            result['xmmToGpr'] += pair == ('gpr', 'xmm')
        result['conversions'] += ins.op in CONVERT
        result['fpArithmetic'] += ins.op in FP
        result['stackReads'] += sum(kind(s) == 'stack' for s in src)
        result['stackWrites'] += kind(dst) == 'stack'
        result['calls'] += ins.op == 'call'
    return result


def trace(rows, path, need):
    # Propagate incoming low-word dependencies along one syntactic cycle.
    # Flags record arithmetic, passing through a GPR, and direct stack access.
    fp, via_gpr, via_stack = 1, 2, 4
    state, stores = {}, {}
    carried, incoming, pairs, read_first = set(), set(), set(), set()
    for pc in path:
        ins = rows[pc]
        dst, src = access(ins)
        if ins.op == 'call':
            return {'opaqueCall': pc, 'cycles': None}
        require(dst != 'rsp' and not any('rsp' in v and kind(v) == 'other' for v in (dst, *src)),
                ('variable frame or indexed stack', ins))
        dependencies = set()
        for s in src:
            if kind(s) == 'other':
                continue
            if s not in state and kind(s) == 'xmm':
                incoming.add(s)
            if kind(s) == 'stack':
                if s in stores:
                    pairs.add((s, stores[s], pc))
                else:
                    read_first.add(s)
            dependencies.update(state.get(s, {(s, 0)}))
        if kind(dst) == 'other':
            continue
        if kind(dst) == 'stack':
            stores[dst] = pc
        # Truncating writes and integer arithmetic are not binary64 copies.
        copy = ins.op in COPY and all(loc(x) == x or '[' in x for x in ins.args)
        if not copy and ins.op not in FP | {'pxor', 'xorps', 'xorpd'}:
            dependencies.clear()
        flags = (fp if ins.op in FP else 0)
        flags |= {'gpr': via_gpr, 'stack': via_stack}.get(kind(dst), 0)
        state[dst] = {(s, mask | flags) for s, mask in dependencies}

    # A pure copy or a loop-invariant coefficient is not an updated value.
    # Follow cycles of more than one location as well as in-place recurrences.
    pure = set()
    for start in state:
        todo, visited = list(state[start]), set()
        while todo:
            item = todo.pop()
            if item in visited:
                continue
            visited.add(item)
            name, flags = item
            if name == start and flags & fp:
                carried.add(start)
                if flags == fp and kind(start) == 'xmm':
                    pure.add(start)
            else:
                todo.extend((p, mask | flags) for p, mask in state.get(name, ()))
    relevant = carried & need[path[0]]
    return dict(incomingXmm=sorted(incoming), invariantXmm=sorted(incoming-state.keys()),
                cycles=sorted(carried), returnOrCompareCycles=sorted(relevant),
                xmmPathCycles=sorted(pure & relevant), storeReload=sorted(pairs),
                readBeforeNextStore=sorted(read_first & stores.keys()))


def xmm_read_warnings(rows, edges, seen):
    # Fixture inputs use the scalar word ABI. XMM registers are initially
    # unknown. Also forget them on opaque calls. Report any syntactic path
    # with a low-lane read that lacks a preceding write, including the first
    # iteration. This is independent of the recurrence classification.
    all_xmm = {loc(a) for p in seen for a in rows[p].args if kind(loc(a)) == 'xmm'}
    before, warnings = {}, set()
    work = [(min(seen), all_xmm)]
    while work:
        pc, unknown = work.pop()
        if pc in before and unknown <= before[pc]:
            continue
        unknown = before[pc] = before.get(pc, set()) | unknown
        dst, src = access(rows[pc])
        warnings.update((pc, x) for x in unknown.intersection(src))
        after = all_xmm if rows[pc].op == 'call' else unknown - {dst}
        work.extend((q, after) for q in edges[pc] & seen)
    return sorted(warnings)


def analyze(rows):
    edges, pred, seen, end = graph(rows)
    need = demand(rows, edges, seen, end)
    result = []
    for h, nodes in natural_loops(edges, pred, seen).items():
        cycles = []
        for path in paths(h, nodes, edges):
            backward = []
            for i, pc in enumerate(path):
                dst = path[(i+1) % len(path)]
                if dst <= pc:
                    rotated = path[i+1:] + path[:i+1]
                    backward.append(dict(edge=[pc, dst], **trace(rows, rotated, need)))
            require(backward, ('missing machine backedge', h))
            cycles.append(dict(latch=path[-1], sites=path, counts=counts(rows[p] for p in path),
                               calls=[p for p in path if rows[p].op == 'call'], backward=backward))
        require(cycles, ('no path to latch', h))
        result.append(dict(header=h, sites=sorted(nodes), counts=counts(rows[p] for p in nodes),
                           paths=cycles))
    return dict(bodyCounts=counts(rows[p] for p in seen), loops=result,
                possibleUninitializedXmmReads=xmm_read_warnings(rows, edges, seen))


def controls(tool, folder):
    """Independent decode controls, not required register assignments for Gyeol."""
    def cycle(name, hex_bytes):
        raw = bytes.fromhex(hex_bytes)
        path = folder/(name+'.bin')
        path.write_bytes(raw)
        rows, _ = decode(tool, path, raw, 0, len(raw))
        return analyze(rows)

    # Distinguish a live update from a coefficient, a reset and a dead update.
    step = 'f2 0f 58 da '
    result = '66 48 0f 7e d8'
    def first(name, data):
        return cycle(name, data)['loops'][0]['paths'][0]

    uninitialized = cycle('unset', step+'75 fa '+result)
    require(uninitialized['possibleUninitializedXmmReads'], uninitialized)
    init = cycle('defined', '66 48 0f 6e d8 66 48 0f 6e d1 '+step+'75 fa '+result)
    require(not init['possibleUninitializedXmmReads'], init)
    plain = init['loops'][0]['paths'][0]
    live = plain['backward'][0]
    require(len(live['xmmPathCycles']) == len(live['invariantXmm']) == 1 and
            set(live['invariantXmm']).isdisjoint(live['xmmPathCycles']), plain)
    high = first('high', 'f2 45 0f 58 c1 75 f9 66 4c 0f 7e c0')
    require(high['backward'][0]['xmmPathCycles'], high)
    reset = first('reset', '66 0f ef db '+step+'75 f6 '+result)
    require(not reset['backward'][0]['cycles'], reset)
    dead = first('dead', step+'75 fa 31 c0')
    require(dead['backward'][0]['cycles'] and not dead['backward'][0]['xmmPathCycles'], dead)
    bounce = first('bounce', result+' 66 48 0f 6e d8 '+step+'75 f0 '+result)
    require(bounce['counts']['xmmToGpr'] == bounce['counts']['gprToXmm'] == 1 and
            not bounce['backward'][0]['xmmPathCycles'], bounce)
    saved = first('saved', 'f2 0f 11 5c 24 20 f2 0f 10 5c 24 20 '+step+'75 ee '+result)
    require(saved['backward'][0]['storeReload'] and not saved['backward'][0]['xmmPathCycles'], saved)
    home = first('home', 'f2 0f 10 5c 24 20 '+step+'f2 0f 11 5c 24 20 75 ee 48 8b 44 24 20')
    edge = home['backward'][0]
    require(edge['readBeforeNextStore'] == edge['returnOrCompareCycles'] and
            edge['cycles'] and not edge['xmmPathCycles'], home)
    copies = first('copies', '66 0f 28 db 66 0f 28 cb 66 0f 28 d9 '+step+'75 ee '+result)
    require(copies['counts']['xmmCopies'] == 3 and copies['counts']['xmmSelfCopies'] == 1 and
            copies['backward'][0]['xmmPathCycles'], copies)
    literal = first('literal', '48 b8 66 48 0f 7e d8 75 fa 00 '+step+'75 f0 '+result)
    require(literal['counts']['xmmToGpr'] == 0 and literal['backward'][0]['xmmPathCycles'], literal)
    opaque = first('call', 'e8 00 00 00 00 '+step+'75 f5 '+result)
    require(opaque['calls'] and opaque['backward'][0]['cycles'] is None, opaque)
    try:
        cycle('misaligned', step+'75 fb '+result)
    except ValueError as error:
        if 'inside instruction' not in str(error):
            raise
    else:
        raise ValueError('accepted a branch into an instruction')


def sha(raw):
    return sha256(raw).hexdigest()


def save(path, data):
    path.write_text(json.dumps(data, indent=2, sort_keys=True)+'\n', encoding='utf8', newline='\n')


def driver_entries(tool, image, raw, driver, functions, spans, assembly):
    """Follow direct calls from the driver into each audited loop kernel."""
    _, _, reachable, _ = graph(driver)
    calls = defaultdict(list)
    for pc in sorted(reachable):
        ins = driver[pc]
        if ins.op == 'call' and ins.encoded[0] == 0xe8:
            target = pc + 5 + struct.unpack('<i', ins.encoded[1:])[0]
            require(target == int(ins.args[0], 16), ('call target mismatch', ins))
            calls[target].append(pc)
    for name, fun in functions.items():
        if not fun['loops']:
            continue
        start, _ = fun['fileRange']
        previous = max((end for _, end in spans if end <= start), default=0)
        entries = [p for p in calls if previous <= p <= start]
        require(len(entries) == 1, ('expected a direct driver call into this kernel', name, entries))
        entry = entries[0]
        if entry != start:
            prefix, asm = decode(tool, image, raw, entry, start)
            require(all(i.op in {'push', 'mov', 'sub', 'lea', 'nop'} for i in prefix.values()),
                    ('unrecognised kernel prologue', name))
            assembly.append(f'\n# {name} prologue [{entry:#x},{start:#x})\n'+asm)
        fun.update(entry=entry, mainCallSites=calls[entry])


def audit(compiler, source, tool, folder):
    folder.mkdir()
    digest = sha(compiler.read_bytes())
    report = dict(sha256=digest, version=run(compiler, '--version').strip(), targets={})
    for target in ('windows-x64', 'linux-x64'):
        args = ('--target', target)
        image = folder/(target + ('.exe' if target == 'windows-x64' else '.elf'))
        for command in [('check', source, '--json'), ('build', source, '-o', image)]:
            status = json.loads(run(compiler, *command, *args))
            require(status['ok'], status)
        meta = json.loads(run(compiler, 'inspect', source, '--symbols', '--json', *args))
        require(meta['ok'] and meta['target'] == target and meta['schema'] == 1, 'wrong target or schema')
        save(folder/(target+'.inspect.json'), meta)
        raw = image.read_bytes()
        sections = list(executable_ranges(raw, target))
        names, spans, assembly, driver = {}, [], [], {}
        declared = set(re.findall(r'^fn\s+(\w+)\s*\(', source.read_text(encoding='utf8'), re.M))
        for fun in meta['functions']:
            name, machine = fun['name'], fun['machine']
            lo, hi = machine['body']['start'], machine['body']['end']
            require(name in declared, ('missing or duplicate declaration', name))
            declared.remove(name)
            require(any(a <= lo < hi <= b <= len(raw) for a, b in sections)
                    and all(hi <= x or lo >= y for x, y in spans), ('bad body', name, lo, hi))
            spans.append((lo, hi))
            rows, text = decode(tool, image, raw, lo, hi)
            assembly.append(f'\n# {name} file bytes [{lo:#x},{hi:#x})\n'+text)
            # main is just the CLI input and output driver.
            if name == 'main':
                driver = rows
                continue
            try:
                details = analyze(rows)
            except ValueError as error:
                raise ValueError((target, name, str(error))) from error
            names[name] = dict(fileRange=[lo, hi], sha256=sha(raw[lo:hi]), ir=machine['ir'], **details)
        require(names and any(row['loops'] for row in names.values()), 'no audited loop in the fixture')
        require(driver and not declared, ('incomplete inspection', declared))
        driver_entries(tool, image, raw, driver, names, spans, assembly)
        (folder/(target+'.asm')).write_text(''.join(assembly), encoding='utf8', newline='\n')
        report['targets'][target] = dict(sha256=sha(raw), functions=names)
        save(folder/(target+'.audit.json'), report['targets'][target])
    require(sha(compiler.read_bytes()) == digest, 'compiler changed during audit')
    return report


def overview(label, target, records):
    for name, row in records['functions'].items():
        for idx, loop in enumerate(row['loops'] or [None]):
            data = loop['counts'] if loop else row['bodyCounts']
            edges = [e for path in loop['paths'] for e in path['backward']] if loop else []
            carriers = ','.join('?' if e['cycles'] is None else '/'.join(e['xmmPathCycles']) or '-'
                                for e in edges)
            yield [label, target, name, idx if loop else 'body', data['fpArithmetic'],
                   data['gprToXmm'], data['xmmToGpr'], data['conversions'], data['stackReads'],
                   data['stackWrites'], data['calls'], row['ir']['spillSlots'], data['xmmCopies'],
                   data['xmmSelfCopies'], data['instructions'], len(row['possibleUninitializedXmmReads']),
                   carriers]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--compiler', required=True, type=Path)
    ap.add_argument('--candidate', type=Path, help='optional separate compiler for the same sources and targets')
    ap.add_argument('--source', type=Path, default=Path(__file__).with_name('fp_loop_cases.gy'))
    ap.add_argument('--objdump', default='objdump', help='GNU objdump with x86-64 and binary input support')
    ap.add_argument('--out', type=Path, required=True, help='new directory for evidence')
    args = ap.parse_args()
    tool = shutil.which(args.objdump)
    require(tool, 'GNU objdump not found')
    tool = Path(tool).resolve()
    source = args.source.resolve()
    out = args.out.resolve()
    out.mkdir(parents=True)
    related = dict(objdump=run(tool, '--version').splitlines()[0], toolSHA256=sha(tool.read_bytes()),
                   sourceSHA256=sha(source.read_bytes()), scriptSHA256=sha(Path(__file__).read_bytes()))
    control = out/'controls'
    control.mkdir()
    controls(tool, control)
    builds = [('base', args.compiler.resolve())]
    if args.candidate:
        builds.append(('candidate', args.candidate.resolve()))
    rows = [['compiler', 'target', 'function', 'loop', 'fp', 'gprToXmm', 'xmmToGpr', 'convert',
             'rspRead', 'rspWrite', 'callSites', 'irSpillSlotsPerFunction', 'xmmCopies',
             'xmmSelfCopies', 'instructions', 'xmmReadWarningsPerFunction', 'xmmPathBySyntacticCycle']]
    for label, cc in builds:
        results = audit(cc, source, tool, out/label)
        related[label] = dict(sha256=results['sha256'], version=results['version'])
        for target, info in results['targets'].items():
            rows.extend(overview(label, target, info))
        require(sha(source.read_bytes()) == related['sourceSHA256'], 'fixture changed during audit')
        save(out/'identity.json', related)
        table = ''.join('\t'.join(map(str, row))+'\n' for row in rows)
        (out/'summary.tsv').write_text(table, encoding='utf8', newline='\n')
    print(table, end='')


if __name__ == '__main__':
    main()
