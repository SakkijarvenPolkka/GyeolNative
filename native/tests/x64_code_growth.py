"""Exercise hosted x64 code growth and the actual checked layout arithmetic.

The default case stays small. --baseline PATH compares whole files and
executable regions to an independent release. --stress 4 or --stress 64 builds and runs
both immediate neighbours and the 4 MiB endpoint. PE unwind entries measure live
code before section padding. Use --keep NEW_DIRECTORY to retain evidence.
"""
import argparse
from contextlib import nullcontext
from hashlib import sha256
import json
from mmap import mmap, ACCESS_READ
from pathlib import Path
import re
from struct import unpack_from
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, win


def check(ok, detail):
    if not ok:
        raise AssertionError(detail)


def digest(data):
    return sha256(data).hexdigest()


def align(n, step):
    return (n + step - 1) // step * step


def pe(data):
    """Locate the actual sections via the PE headers, including .pdata."""
    def u32(pos):
        return unpack_from('<I', data, pos)[0]

    pe_at = u32(60)
    check(data[pe_at:pe_at+4] == b'PE\0\0', 'PE signature')
    fields = pe_at + 24
    check(unpack_from('<H', data, fields)[0] == 0x20b, 'PE32+')
    first = fields + unpack_from('<H', data, pe_at+20)[0]
    sections = {}
    for i in range(unpack_from('<H', data, pe_at+6)[0]):
        at = first + 40*i
        name = data[at:at+8].rstrip(b'\0')
        size, rva, raw, start = unpack_from('<4I', data, at+8)
        check(start+raw <= len(data), (name, start, raw, len(data)))
        sections[name] = (size, rva, raw, start)
    size, base, raw, start = sections[b'.text']
    check(0 < raw <= size and raw == u32(fields+4), ('SizeOfCode', raw, size))
    total, rva, capacity, pos = sections[b'.pdata']
    table, length = unpack_from('<II', data, fields+112+3*8)
    check(table == rva and 0 < length <= min(total, capacity) and not length % 12,
          ('exception directory', table, length, rva, total, capacity))
    rows = []
    last = 0
    for offset in range(pos, pos+length, 12):
        a, b, info = unpack_from('<III', data, offset)
        check(last <= a < b <= base+raw and a >= base, (a, b, base, raw, last))
        last = b
        rows.append((a-base, b-base))
    return [(start, raw)], rows


def elf(data):
    """Use executable PT_LOAD segments, independent of section names."""
    check(data[:6] == b'\x7fELF\x02\x01', 'ELF64')
    ph = unpack_from('<Q', data, 32)[0]
    step, count = unpack_from('<HH', data, 54)
    regions = []
    for i in range(count):
        kind, flags, offset, _, _, size = unpack_from('<II4Q', data, ph+step*i)
        if kind == 1 and flags & 1:
            check(0 < size and offset+size <= len(data), ('PT_LOAD', offset, size))
            regions.append((offset, size))
    check(regions, 'no executable LOAD')
    return regions, []


def inspect(path):
    with path.open('rb') as f, mmap(f.fileno(), 0, access=ACCESS_READ) as data:
        regions, rows = pe(data) if data[:2] == b'MZ' else elf(data)
        signatures = []
        for at, n in regions:
            with memoryview(data)[at:at+n] as block:
                signatures.append(dict(bytes=n, sha256=digest(block)))
        return dict(machine=signatures, fileSHA256=digest(data), fileBytes=len(data)), rows


def executable_bytes(path):
    data = path.read_bytes()
    regions, _ = pe(data) if data[:2] == b'MZ' else elf(data)
    return tuple(data[start:start+length] for start, length in regions)


def build(compiler, source, directory, name, target, timeout=90):
    output = directory / (name + ('.exe' if target == 'windows-x64' else '.elf'))
    args = [compiler, 'build', source, '-o', output, '--target', target]
    result = invoke(args, directory, timeout=timeout)
    check(json.loads(result.stdout) == {'ok': True} and output.is_file(), (args, result.stdout))
    return output


def value(directory, cmd, expected):
    out = invoke(cmd, directory).stdout.strip()
    check(out == str(expected).encode(), (cmd, out, expected))
    return expected


def production(parts):
    """Compile unmodified production function bodies with a public entry."""
    items = []
    for filename, symbols in parts.items():
        text = (root/'src'/filename).read_text(encoding='utf8')
        for symbol in symbols.split():
            if symbol.isupper():
                match = re.search(r'^const ' + symbol + r'\s*=[^;]+;', text, re.M)
                check(match, symbol)
                items.append(match.group())
                continue
            start = text.index('fn '+symbol+'(')
            braces = 0
            for pos in range(text.index('{', start), len(text)):
                braces += (text[pos] == '{') - (text[pos] == '}')
                if not braces:
                    items.append(text[start:pos+1])
                    break
            else:
                raise ValueError(symbol)
    return '\n'.join(items)+'\n'


def limits(compiler, directory):
    unit = production({
        'arena.gy': 'K_CODE_BYTES K_LAYOUT_BYTES arena_fits arena_end',
        'host_scan.gy': 'hs_round',
        'host_data.gy': 'APP_TEXT_SIZE APP_WORK_RVA app_text_bytes app_text_delta app_layout_delta',
        'link.gy': 'link_status',
        'word_x64.gy': 'x64_wide x64_rel32',
        'host_frame.gy': 'x64_stack_end x64_frame_size',
        'gir_read.gy': 'G_ARG_REGISTERS',
        'gir_x64.gy': 'gx_arguments_fit',
    })
    unit += '''fn main(i:i64,a:i64,b:i64,c:i64)->i64{
    if i==0{return app_text_bytes(a);}
    if i==1{return app_text_delta(a);}
    if i==2{return app_layout_delta(a,b);}
    if i==3{return link_status(a,b,c);}
    if i==4{if x64_rel32(a,b){return 1;}return 0;}
    if i==5{return x64_stack_end(a,b);}
    if i==6{return x64_frame_size(a,b);}
    if i==7{if gx_arguments_fit(a,b){return 1;}return 0;}
    return -99;
}'''
    src = directory/'sizes.gy'
    src.write_text(unit, encoding='utf8')
    exe = build(compiler, src, directory, 'sizes', host)
    cases = []

    def case(index, expected, a, b=0, c=0):
        cmd = [exe, str(index), str(a), str(b), str(c)]
        value(directory, cmd, expected)
        cases.append([index, a, b, c, expected])

    code, extent, maximum = 1 << 30, 1 << 31, (1 << 63)-1
    for end in (-maximum-1, -1, 1023, 1024, 1025, 1024+(4 << 20),
                1025+(4 << 20), 1023+code, 1024+code, 1025+code, 1 << 32, maximum):
        n = end - 1024
        ok = 0 <= n <= code
        case(0, align(n, 512) if ok else -1, end)
        case(1, max(0, align(n, 4096)-(4 << 20)) if ok else -1, end)
    # The baseline PE reserves 193 pages between .rdata and .reloc.
    for count in (-1, 0, 65536, 65537, (193*4096)//12, (193*4096)//12+1,
                  extent//12+1, 1 << 32, maximum):
        extra = align(count*12, 4096)-193*4096
        case(2, 4096+max(0, extra) if 0 <= count*12 <= extent else -1,
             (4 << 20)+1025, count)
    for a, b, c in ((code, code-4096, 4095), (code, code-4096, 4096),
                    (code, code-4096, 4097), (code+1, 0, 0), (0, extent, 0),
                    (0, extent, 1), (0, 0, 1 << 32), (0, maximum, maximum),
                    (-1, 0, 0), (0, -1, 0), (0, 0, -1)):
        case(3, 0 if 0 <= a <= code and min(b, c) >= 0 and a+b+c <= extent else 411, a, b, c)
    for site in (0, extent, 1 << 32, maximum-extent):
        for diff in (-extent-1, -extent, -1, 0, extent-1, extent):
            to = site+diff
            case(4, int(to >= 0 and -extent <= diff < extent), site, to)
    for site, to in ((-1, 0), (maximum, 0), (0, maximum), (maximum, maximum-extent)):
        case(4, int(site >= 0 and -extent <= to-site < extent), site, to)
    for words in (-1, 0, 65536, (extent-72)//8, (extent-64)//8, 1 << 32, maximum):
        end = 64 + 8*words
        case(5, end if 0 <= words and end < extent else -1, 64, words)
        count = min(maximum, words+4) if words >= 0 else -1
        case(7, int(count >= 0 and 64+max(0, count-4)*8 < extent), 64, count)
    for n, saved in ((0, 0), (32, 0), (32, 1), (4096, 6), (extent-8, 0),
                     (extent-8, 1), (extent, 0), (33, 0), (32, 9), (-8, 0), (maximum, 1)):
        size = n + (8 if n and (n+8*saved) % 16 != 8 else 0)
        case(6, size if n >= 0 and n % 8 == 0 and size < extent and 0 <= saved <= 8 else -1, n, saved)
    return cases


def program(counts, tails=None):
    """All generated operations are live. T.find maps 0,1,2 to 2,0,1."""
    calls = ''.join(f't=part{i}(t);' for i in range(len(counts)))
    parts = ['const T=[1,2,0];',
             'fn main(x:i64)->i64{let a=[x,1];var t=a[0];'+calls+'return t+40;}']
    for i, n in enumerate(counts):
        body = 't=array_find(T,t);'*n + (tails or {}).get(i, '')
        parts.append('fn part%d(x:i64)->i64{var t=x;'%i + body + 'return t;}')
    return '\n'.join(parts)


def check_source(compiler, src, directory):
    result = json.loads(invoke([compiler, 'check', src, '--json'], directory).stdout)
    check(result == {'ok': True}, (src, result))
    return result


def small(compiler, baseline, directory):
    cases = {
        'scalar': ('fn main(x:i64)->i64{return x+41;}', 1, 42),
        'branch': ('''fn main(x:i64)->i64{
    var t=0;
    while x>t { t=t+1; }
    if t<5 {return t-1;}
    return twice(t);
}
fn twice(y:i64)->i64{return y*2;}''', 23, 46),
        'real': ('fn main(x:i64)->i64{return f64_bits(to_f64(x)*0.5-0.5);}', 3, 0x3ff0000000000000),
        'real_loop': ('''fn main(x:i64)->i64{
    var t=to_f64(x);
    var i=0;
    while i<5 {t=t*2.0+1.0;i=i+1;}
    return f64_bits(t);
}''', 1, 0x404f800000000000),
        'tables': (program([7, 2, 5]), 2, 40),
        'body': (program([1024]), 1, 40),
    }
    report = {}
    for name, (unit, arg, expected) in cases.items():
        src = directory/(name+'.gy')
        src.write_text(unit, encoding='utf8')
        pair = {'check': check_source(compiler, src, directory)}
        for target in ('windows-x64', 'linux-x64'):
            exe = build(compiler, src, directory, name, target)
            actual, rows = inspect(exe)
            if target == host:
                actual['result'] = value(directory, [exe, str(arg)], expected)
            if name == 'body' and rows:
                size = rows[-1][1]-rows[-1][0]
                check(size > 65536, (name, size))
                actual['functionBytes'] = size
            if baseline and name != 'body':
                actual['baseline'] = same_release(baseline, directory, src, name, target, exe)
            pair[target] = actual
        # Both hosts execute the artifact above. The additional run verb
        # is only part of the Windows CLI in Preview 37.
        if win:
            pair['run'] = value(directory, [compiler, 'run', src, str(arg)], expected)
        report[name] = pair
    return report


def calibrate(compiler, directory, n):
    # Measure two independent, live integer operations through unwind
    # records. Negation doesn't depend on immediate selection in large IR.
    source = directory/'measure.gy'
    source.write_bytes(program([2, 3]+[2]*(n-2), {2: 't=-t;', 3: 't=-t;'*3}).encode())
    out = build(compiler, source, directory, 'measure', 'windows-x64')
    _, rows = inspect(out)
    rows = rows[-n:]
    sizes = [b-a for a, b in rows]
    lookup, negate = (sizes[i]-sizes[0] for i in (1, 2))
    check(min(lookup, negate) > 0 and sizes[3]-sizes[0] == 3*negate,
          ('calibration', sizes[:4]))
    return rows[0][0], sizes[0]-2*lookup, lookup, negate


def finish_length(remaining, lookup, negate):
    for flips in range(lookup):
        count, rest = divmod(remaining-flips*negate, lookup)
        if count > 0 and rest == 0:
            return count, flips
    raise AssertionError(('no exact legal tail', remaining, lookup, negate))


def generated(directory, stem, counts, flips):
    src = directory/(stem+'.gy')
    data = program(counts, {len(counts)-1: 't=-t;'*flips}).encode()
    check(src.write_bytes(data) == len(data), src)
    return src, digest(data)


def outputs(directory, exe, counts, flips):
    sign = -1 if flips % 2 else 1
    return [value(directory, [exe, str(x)], 40+sign*((x-sum(counts)) % 3)) for x in (0, 1, 2)]


def same_release(compiler, directory, src, name, target, exe):
    peer = build(compiler, src, directory, name+'-baseline', target, timeout=600)
    before, _ = inspect(peer)
    check(executable_bytes(exe) == executable_bytes(peer), (name, target, 'machine bytes'))
    check(exe.read_bytes() == peer.read_bytes(), (name, target, 'file bytes'))
    return before


def functions(compiler, baseline, directory):
    # The unwind span includes entry and return, excluding inter-function
    # alignment. Also record the old body-only measure for comparison.
    _, overhead, lookup, negate = calibrate(compiler, directory, 4)
    report = []
    for limit in (65536, 131072):
        for delta in (-1, 0, 1):
            target = limit+delta
            count, flips = finish_length(target-overhead, lookup, negate)
            name = 'function-'+str(target)
            src, checksum = generated(directory, name, [count], flips)
            item = dict(target=target, sourceSHA256=checksum, lookups=count, negations=flips)
            if target > 131072:
                pe_out = directory/(name+'.exe')
                elf_out = directory/(name+'.elf')
                commands = [['check', src, '--json']]
                if win:
                    commands.append(['run', src, '1'])
                other = 'linux-x64' if win else 'windows-x64'
                commands.extend([['check', src, '--json', '--target', other],
                                 ['build', src, '-o', pe_out, '--target', 'windows-x64'],
                                 ['build', src, '-o', elf_out, '--target', 'linux-x64']])
                failures = []
                for args in commands:
                    reply = json.loads(invoke([compiler, *args], directory, 1).stdout)
                    check(reply.get('ok') is False and reply.get('code') == 'S405', (args, reply))
                    check(not pe_out.exists() and not elf_out.exists(), (args, reply))
                    check(re.search('128 ?KiB|131072', reply['message']), reply)
                    failures.append(reply)
                item['failures'] = failures
            else:
                item['check'] = check_source(compiler, src, directory)
                for os in ('windows-x64', 'linux-x64'):
                    exe = build(compiler, src, directory, name, os)
                    image, rows = inspect(exe)
                    if rows:
                        size = rows[-1][1]-rows[-1][0]
                        check(size == target, (name, size, target))
                        item['functionBytes'] = size
                        item['bodyBytes'] = size-29-18
                    if baseline and target <= 65536:
                        image['baseline'] = same_release(baseline, directory, src, name, os, exe)
                    item[os] = image
                    if os == host:
                        item['results'] = outputs(directory, exe, [count], flips)
                if win:
                    item['run'] = value(directory, [compiler, 'run', src, '1'], item['results'][1])
            report.append(item)
    return report


def selected_body(compiler, directory):
    # The initial division sequence is longer than 128 KiB. Only one
    # selected body fits after optimization. Both use live table reads.
    table = (5, 11, 17, 23, 31, 41, 59)

    def source(stem, reads, adds):
        path = directory/(stem+'.gy')
        unit = ('const A=[5,11,17,23,31,41,59];\nfn main(x:i64)->i64{var y=x;\n' +
                'y=y+A[y%7];\n'*reads + 'y=y+503;\n'*adds + 'return y;}\n')
        path.write_bytes(unit.encode())
        return path

    # Independent pre-cap PE measurements include prologue and epilogue.
    # 800/1152 produces 129885 bytes. 896/768 produces 136893 bytes.
    reads, adds = 800, 1152
    src = source('selected', reads, adds)
    record = dict(check=check_source(compiler, src, directory), sourceSHA256=digest(src.read_bytes()))
    for target in ('windows-x64', 'linux-x64'):
        path = build(compiler, src, directory, 'selected', target)
        image, rows = inspect(path)
        if rows:
            length = rows[-1][1]-rows[-1][0]
            check(65536 < length <= 131072, ('selected span', length))
            record['functionBytes'] = length
        if target == host:
            results = []
            for x in (0, 19, 127):
                y = x
                for _ in range(reads):
                    y += table[y % len(table)]
                results.append(value(directory, [path, str(x)], y+adds*503))
            if win:
                value(directory, [compiler, 'run', src, '19'], results[1])
            record['results'] = results
        record[target] = image
    bad = source('selected-over', 896, 768)
    start = bad.read_bytes().index(b'main')
    failures = []
    for target, ext in (('windows-x64', 'exe'), ('linux-x64', 'elf')):
        out = directory/('selected-over.'+ext)
        for args in (['check', bad, '--json'], ['build', bad, '-o', out]):
            cmd = [compiler, *args, '--target', target]
            reply = json.loads(invoke(cmd, directory, 1).stdout)
            check(reply.get('ok') is False and reply.get('code') == 'S405', (cmd, reply))
            # A retry must not leave an unrelated speculative token span.
            check(reply['offset'] == start and reply['span'] == dict(start=start, end=start+4), reply)
            check(not out.exists(), out)
            failures.append(reply)
    record['failures'] = failures
    return record


def stress(compiler, baseline, directory, mib):
    # Scale the number of functions, keeping each one below the original
    # 64 KiB threshold. The only crossed limit is the combined code size.
    n = 20*mib
    start, overhead, step, negate = calibrate(compiler, directory, n)
    report = []
    for delta in ((-1, 0, 1) if mib == 4 else (-1, 1)):
        target = (mib << 20)+delta
        # Choose adjacent repeat counts to fill whole aligned functions.
        # Leave the exact residue to the final short arithmetic function.
        budget = target-start-overhead-32*step
        count = ((budget//(n-1))//32*32-overhead)//step
        width = align(overhead+count*step, 32)
        gap = align(overhead+(count+1)*step, 32)-width
        check(gap > 0 and count > 0, (step, width, gap))
        larger = (budget-(n-1)*width)//gap
        check(0 <= larger < n-1, (n, larger))
        last, flips = finish_length(target-start-(n-1)*width-larger*gap-overhead, step, negate)
        counts = [count+1]*larger+[count]*(n-1-larger)+[last]
        stem = f'text-{mib}-{target}'
        src, checksum = generated(directory, stem, counts, flips)
        exe = build(compiler, src, directory, stem, 'windows-x64', timeout=3600)
        result, rows = inspect(exe)
        live = rows[-1][1]
        check(live == target, ('live bytes', target, live))
        check(result['machine'][0]['bytes'] == align(live, 512), ('raw bytes', result))
        lengths = [b-a for a, b in rows[-n-1:]]
        expected = [overhead+step*c for c in counts]
        expected[-1] += flips*negate
        check(lengths[1:] == expected and max(lengths) <= 65536, ('function spans', max(lengths)))
        if baseline and target <= 4 << 20:
            result['baseline'] = same_release(baseline, directory, src, stem, 'windows-x64', exe)
        if not win:
            exe = build(compiler, src, directory, stem, host, timeout=3600)
            result['native'] = inspect(exe)[0]
            if baseline and target <= 4 << 20:
                result['native']['baseline'] = same_release(baseline, directory, src, stem, host, exe)
        result.update(liveBytes=live, delta=delta, sourceSHA256=checksum,
                      lookups=sum(counts), negations=flips, maxFunctionBytes=max(lengths),
                      results=outputs(directory, exe, counts, flips), host=host)
        report.append(result)
        print(json.dumps(result), flush=True)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--stress', type=int, choices=(4, 64))
    parser.add_argument('--keep', type=Path)
    args = parser.parse_args()
    compiler = args.compiler.resolve()
    baseline = args.baseline.resolve() if args.baseline else None
    if args.keep:
        args.keep.mkdir()
        work = nullcontext(args.keep.resolve())
    else:
        work = TemporaryDirectory(dir=root/'build', prefix='x64-growth-')
    with work as tmp:
        directory = Path(tmp)
        report = dict(compilerSHA256=digest(compiler.read_bytes()), host=host)
        if args.stress:
            report['stress'] = stress(compiler, baseline, directory, args.stress)
            report['passed'] = len(report['stress'])
        else:
            report['arithmetic'] = limits(compiler, directory)
            report['programs'] = small(compiler, baseline, directory)
            report['functions'] = functions(compiler, baseline, directory)
            report['selected'] = selected_body(compiler, directory)
            report['passed'] = sum(len(report[k]) for k in ('arithmetic', 'programs', 'functions')) + 1
        if args.keep:
            (directory/'report.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf8')
        print(json.dumps(dict(passed=report['passed'], host=host, stressMiB=args.stress)))


if __name__ == '__main__':
    main()
