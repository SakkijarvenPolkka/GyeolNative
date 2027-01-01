"""Regression tests for source coordinates, storage and parser budgets.

Use --large to build and execute inputs around 4 MiB and 64 MiB. These
sizes refer to source text. --host-probe exercises the real size helpers
without allocating the virtual lengths in the arithmetic cases.
"""
import argparse
from functools import partial
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, copy_compiler, host, invoke, root, suffix

MAX = (1 << 63) - 1
BOM = b'\xef\xbb\xbf'


def definition(text, name):
    start = text.index('fn ' + name + '(')
    return text[start:text.index('\n}', start) + 2]


def virtual_source(n, lines, units, argument):
    # Real lookup code against a virtual, already indexed prefix. The first
    # lines-1 bytes are newlines. A second unit starts at byte 3, with a BOM.
    src = (root/'src/source.gy').read_text('ascii')
    diag = (root/'src/diagnostics.gy').read_text('ascii')
    names = ('C_SCANNED_BYTES C_LINE_COUNT C_UNIT_COUNT C_DIAGNOSTIC_COLUMN '
             'C_DIAGNOSTIC_OFFSET C_ERROR_WIDTH C_ERROR_NAME C_EXPECTED_TYPE '
             'C_ACTUAL_TYPE C_ARG_NUMBER C_SPAN_START C_SPAN_END C_ERROR_FORM '
             'A_SOURCE_LINES').split()
    code = ['const ' + name + ' = -' + str(i+1) + ';' for i, name in enumerate(names)]
    code += [re.search(r'^struct SourceLocation .+$', src, re.M)[0],
             re.search(r'^const LOCATED_ERROR .+$', src, re.M)[0]]
    code += [definition(src, name) for name in
             ('source_bytes', 'source_index', 'local_offset', 'locate', 'local_location',
              'diagnostic_status', 'diagnostic_coordinates')]
    code += [definition(diag, name) for name in ('result_error', 'argument_mismatch')]
    code.append(f"""
fn peek(i:i64)->i64{{if i<0 || i>={n}{{return -1;}}return 120;}}
fn get(key:i64)->i64{{
    if key==C_SCANNED_BYTES{{return {n};}}
    if key==C_LINE_COUNT{{return {lines};}}
    if key==C_UNIT_COUNT{{return {units};}}
    if key==-50 || key==-49{{return 0;}}
    if key==-48 || key==-47{{return 3;}}
    return key;
}}
fn put(k:i64,x:i64)->i64{{
    if k==C_DIAGNOSTIC_COLUMN || k==C_DIAGNOSTIC_OFFSET || k==C_ERROR_WIDTH ||
       k==C_ERROR_NAME || k==C_ARG_NUMBER || k==C_SPAN_START || k==C_SPAN_END{{print(x);}}
    return x;
}}
fn line_cell(i:i64)->i64{{return i;}}
fn file_cell(i:i64)->i64{{return i*2-52;}}
fn pos(i:i64)->i64{{return i;}}
fn token_end(i:i64)->i64{{return i+1;}}
fn here()->i64{{return {n};}}
fn fail_at(c:i64,t:i64)->i64{{return diagnostic_status(c,pos(t));}}
fn main()->i64{{
    print(source_bytes());
    let point:SourceLocation=local_location({n});
    print(point.line);print(point.column);print(local_offset({n}));
    print(diagnostic_coordinates({n}));
    return argument_mismatch({n-1},1,2,{n-2},{argument});
}}
""")
    line = lines - 3 * (units-1)
    col = n - lines + 2
    # The artificial name token and the one-based argument are independent.
    expected = [n, line, col, n, col, line, 1, n-2, argument, n-1, n, n-1, -1305]
    return '\n'.join(code).encode(), expected


def check_virtual(compiler, work):
    cases = [(n, 1, 1, n-1) for bits in (31, 32)
             for n in ((1 << bits)-1, 1 << bits, (1 << bits)+1)]
    cases += [((1 << 33)+77, (1 << 32)+13, 2, (1 << 32)+91),
              (MAX-1, 1, 1, MAX), (MAX-1, MAX, 1, MAX-1),
              (MAX-1, MAX-1, 2, (1 << 32)+2)]
    for i, args in enumerate(cases):
        body, expected = virtual_source(*args)
        file = work/'virtual.gy'
        file.write_bytes(body)
        out = work/(f'virtual-{i}'+suffix)
        invoke([compiler, 'build', file, '-o', out], work)
        got = list(map(int, invoke([out], work).stdout.splitlines()))
        assert got == expected, (args, got, expected)
    return len(cases)


def check_cli(compiler, work):
    path, lib = work/'case.gy', work/'lib.gy'
    count = 0

    def run_case():
        if host == 'windows-x64':
            return invoke([compiler, 'run', path], work).stdout
        out = work/('run-case'+suffix)
        invoke([compiler, 'build', path, '-o', out], work)
        try:
            return invoke([out], work).stdout
        finally:
            out.unlink()

    def error(data, code, start, end, line, col, extra=None, library=None):
        nonlocal count
        path.write_bytes(data)
        out = work/(f'failure-{count}'+suffix)
        cmds = [['check', path, '--json'], ['build', path, '-o', out]]
        if library is not None:
            lib.write_bytes(library)
            cmds = [['check-many', lib, path, '--json'], ['build-many', '-o', out, lib, path]]
        for argv in cmds:
            result = json.loads(invoke([compiler, *argv], work, 1).stdout)
            assert not out.exists() and result['ok'] is False and result['code'] == code, result
            assert result['span'] == dict(start=start, end=end), result
            assert (result['offset'], result['line'], result['column']) == (start, line, col), result
            if library is not None:
                assert result['fileIndex'] == 2, result
            for key, value in (extra or {}).items():
                assert result[key] == value, (key, result)
        count += 1

    for newline in (b'\r', b'\n', b'\r\n'):
        prefix = BOM + b'// ' + '\uacb0'.encode() + newline
        lead = 'fn main()->i64{let t="\U0001f331";return '.encode()
        for bad, delta in ((b'\x80', 0), (b'\xc0\x80', 0), (b'\xe0\x9f\x80', 1),
                           (b'\xed\xa0\x80', 1), (b'\xf4\x90\x80\x80', 1),
                           (b'\xf0\x90\x80A', 3), (b'\xf0\x90', 0)):
            start = len(prefix) + len(lead) + delta
            error(prefix+lead+bad, 'S105', start, start+1, 2, len(lead)+delta+1,
                  library=b'// separate unit\r')
        start = len(prefix) + len(lead)
        error(prefix+lead+'\U0001f331;}'.encode(), 'S101', start, start+4, 2, len(lead)+1)
    error(BOM+'@id("\uacb0") fn main()->unit{}'.encode(), 'S332', 8, 11, 1, 6)
    error(b'fn main()->i64{return ', 'S201', 22, 22, 1, 23)
    for sign, digits in ((b'', b'9223372036854775808'), (b'-', b'9223372036854775809'),
                         (b'', b'0x8000000000000000'), (b'', b'18446744073709551615')):
        prefix = b'fn main()->i64{return ' + sign
        error(prefix+digits+b';}', 'S104', len(prefix), len(prefix)+len(digits), 1, len(prefix)+1)
    for n in (127, 128):
        name = 'a'*n
        fn = f'fn {name}(x:i64,y:i64)->i64{{return x+y;}}'.encode()
        prefix = b'fn main()->i64{return ' + name.encode() + b'(1,'
        error(BOM+prefix+b'true);}', 'S305', len(prefix)+3, len(prefix)+7, 1,
              len(prefix)+1, dict(symbol=name, argIndex=2), fn)
        path.write_bytes(fn+prefix+b'41);}')
        assert run_case().splitlines() == [b'42']
    # A synthetic separator is EOF inside a truncated UTF-8 sequence.
    for lead in (b'\xc2', b'\xe2\x82', b'\xf0\x90\x80'):
        prefix = BOM + b'// '
        lib.write_bytes(prefix+lead)
        path.write_bytes(BOM+b'fn main()->unit{}')
        row = json.loads(invoke([compiler, 'check-many', lib, path, '--json'], work, 1).stdout)
        assert (row['code'], row['fileIndex'], row['offset'], row['line'], row['column']) == (
            'S105', 1, len(prefix), 1, 4), row
        assert row['span'] == dict(start=len(prefix), end=len(prefix)+1), row
        count += 1
    # Preserve the P37 acceptance boundary while covering every possible
    # split inside a validated scalar. The span is the whole scalar.
    for scalar in ('\u00e9', '\uacb0', '\U0001f331'):
        enc = scalar.encode()
        for split in range(1, len(enc)):
            lead = b'@intent("' + b'a'*(2048-split)
            start = len(lead)
            error(lead+enc+b'") fn main()->unit{}', 'S332', start, start+len(enc), 1, start+1)
        lead = b'@intent("' + b'a'*(2048-len(enc))
        path.write_bytes(lead+enc+b'") fn main()->i64{return 42;}')
        assert run_case().splitlines() == [b'42']
    error(b'fn '+b'a'*129+b'()->unit{}', 'S102', 3, 132, 1, 4)
    intent = '\uacb0\U0001f331'*292
    label = 'entry.' + 'q'*122
    tagged = f'@id("{label}") @intent("{intent}") fn main()->i64{{return 42;}}'
    path.write_bytes(tagged.encode())
    argv = [path, '--function', '@'+label]
    selected = json.loads(invoke([compiler, 'query', *argv], work).stdout)['symbol']
    assert selected['id'] == label and selected['intent'] == intent
    assert invoke([compiler, 'extract', *argv], work).stdout == tagged.encode()
    for value in (-(1 << 63), -(1 << 32), (1 << 31)-1, 1 << 31, (1 << 32)-1, 1 << 32, MAX):
        path.write_bytes(f'fn main()->i64{{return {value};}}'.encode())
        assert int(run_case()) == value
    path.write_bytes(('fn main()->i64{return '+'('*60+'42'+')'*60+';}').encode())
    assert int(run_case()) == 42
    for body in ('if true{'*512+'}'*512, 'let x='+'('*512+'42'+')'*512+';'):
        path.write_bytes(('fn main()->unit{'+body+'}').encode())
        out = work/('exhausted'+suffix)
        data = json.loads(invoke([compiler, 'build', path, '-o', out], work, 1).stdout)
        assert data['code']=='S402' and not out.exists(), data
        span = data['span']
        assert path.read_bytes()[span['start']:span['end']] in (b'true', b'(', b'{'), data
    return count


def check_exports(compiler, work):
    def check(ok, detail):
        if not ok:
            raise AssertionError(detail)

    make = partial(ModuleBuilder(work, check), compiler=compiler)
    name = 'w'*128
    text = (root/'examples/affine.gy').read_text('ascii').replace('affine', name)
    images = {}
    for target in ('linux-x64', 'windows-x64'):
        make(text, 'check', target=target)
        exe = make(text, 'build', target=target)
        obj = make(text, 'object', target=target)
        header = make(text, 'header', target=target)
        proof, = make(text, 'proof', target=target)['exports']
        body = bytes.fromhex(proof['hex'])
        at = proof['offset']
        assert body and obj[at:at+len(body)] == body and exe.read_bytes().count(body) == 1
        assert name.encode() in obj and name.encode() in header
        if target == host:
            assert int(invoke([exe], work).stdout) == 41
        wrong = text.replace('return product + bias;', 'return product - bias;')
        assert wrong != text
        rejected = make(wrong, 'proof', 'S324', target)
        assert rejected['contractFailure']['reason'] == 'spec_mismatch'
        images[target] = dict(offset=at, code=body.hex())
    return images


def check_host(compiler, work):
    # The isolated compiler copy has a probe at process entry. The
    # production helpers are assembled unchanged. No huge allocation occurs.
    probe = work/'host-probe'
    copy_compiler(probe)
    windows = host == 'windows-x64'
    path = probe/'host'/('windows.gya' if windows else 'linux.gya')
    code = path.read_text('ascii')
    cases = []
    high = [x+d for x in (1 << 31, 1 << 32) for d in (-1, 0, 1)]
    for prior, size in [(0, 0), (-1, 1), (0, -1), (MAX, 0), (MAX-1, 0), (MAX-2, 1),
                        (MAX-1, 1), (MAX-1, MAX-1), (1 << 62, 1 << 62),
                        *((p, n) for n in high for p in (0, MAX-n-1, MAX-n))]:
        ok = min(prior, size) >= 0 and prior+size <= MAX-1
        cases.append(('source-extent', prior, size, prior+size if ok else -1))
    for size, cap in [(0, 1), (-1, 2), (3, -1), (1, 0), (MAX, 1), (MAX-1, 1 << 62),
                      (MAX, MAX), (MAX-1, MAX-2), *((n, 1 << 22) for n in high)]:
        target = -1
        if 0 <= size <= MAX and 0 < cap <= MAX:
            target = cap << (max(0, size-1)//cap).bit_length()
            if target > MAX:
                target = size
        cases.append(('buffer-target', size, cap, target))
    lines = []
    for i, (fn, left, right, expected) in enumerate(cases, 1):
        lines += [f'  imm rcx {left}', f'  imm rdx {right}', f'  call {fn}',
                  f'  imm r10 {expected}', f'  imm r11 {i}', '  cmp rax r10', '  jne probe-fail']
    # Exercise the actual unit-index mapper at both ends of the sparse
    # continuation and verify that its caller's live registers survive.
    arena = (root/'src/arena.gy').read_text('ascii')
    fields = {k: int(v) for k, v in re.findall(r'^const (\w+) = (\d+);$', arena, re.M)}
    direct, width = fields['N_UNITS'], fields['W_UNITS']
    limit = direct + (1 << 37)//width
    for i in (-1, 0, direct-1, direct, direct+1, limit-1, limit, limit+1, MAX):
        expected = -1
        if 0 <= i < direct:
            expected = fields['A_UNITS'] + i*width
        elif direct <= i < limit:
            expected = (fields['K_PAGE_UNITS'] << 37) + (i-direct)*width
        cases.append(('source-row', i, 0, expected))
        lines += [f'  imm rcx {i}', '  imm rax 11', '  imm rdx 17', '  call source-row',
                  f'  imm r11 {len(cases)}', f'  imm r10 {expected}', '  cmp rcx r10',
                  '  jne probe-fail', '  cmpi rax 11', '  jne probe-fail',
                  '  cmpi rdx 17', '  jne probe-fail']
    if windows:
        # The simulated OS consumes a short prefix on each successful read.
        # RCX is the exclusive end, RDX the cursor. Test early EOF and failure.
        frame_start = code.index('frame read-exact ')
        frame_end = code.index('\nend 1', frame_start)
        frame = code[frame_start:frame_end]
        assert frame.count('  invoke iat:ReadFile') == 1
        code = code.replace(frame, frame.replace('  invoke iat:ReadFile', '  call probe-read'))
        code = code.replace('frame read-exact ', '''frame probe-read 0 0
  cmpi rcx -1
  je probe-read-error
  test rcx
  je probe-read-eof
  sub rcx rdx
  imm rax 4294967295
  cmp rcx rax
  ja probe-read-cap
  mov rax rcx
label probe-read-cap
  cmp rax r8
  jne probe-read-error
  cmpi rax 1
  jbe probe-read-result
  shr rax 1
  jmp probe-read-result
label probe-read-eof
  imm rax 0
label probe-read-result
  st32 rax r9 0
  imm rax 1
  jmp probe-read-end
label probe-read-error
  imm rax 0
label probe-read-end
end 1

frame read-exact ''')
        for end, n, answer in [(0, 1, 0), (-1, 1, 0), (7, 0, 1), *((7+n, n, 1) for n in high)]:
            cases.append(('read-exact', end, n, answer))
            lines += [f'  imm rcx {end}', '  imm rdx 7', f'  imm r8 {n}', '  call read-exact',
                      f'  imm r11 {len(cases)}', f'  cmpi rax {answer}', '  jne probe-fail']
    lines += ['  imm r11 0', 'label probe-fail']
    if windows:
        lines += ['  mov rcx r11', '  invoke iat:ExitProcess', '  int3']
    else:
        lines += ['  mov rdi r11', '  imm rax 60', '  syscall', '  int3']
    entry = re.search(r'^  lea r15 rsp -[0-9]+$', code, re.M)
    assert entry
    path.write_bytes((code[:entry.end()]+'\n'+'\n'.join(lines)+code[entry.end():]).encode('ascii'))
    exe = probe/('probe'+suffix)
    invoke([compiler, 'rebuild', '-o', exe], probe, timeout=180)
    result = invoke([exe], probe)
    assert result.stdout == b'', result.stdout
    return len(cases)


def large_sources(compiler, work, peer):
    path = work/'large.gy'
    chunk = b' ' * (1 << 20)
    rows = []
    for size in (base + delta for base in (4 << 20, 64 << 20) for delta in (-1, 0, 1)):
        # A single long line exercises the ordinary code path and the physical
        # UTF-8 byte column. The executable must still produce the exact value.
        body = b'fn main(x:i64)->i64{assert(x>0);return x+7;}'
        left = size - len(body) - len(BOM)
        with path.open('wb') as f:
            f.write(BOM)
            while left:
                f.write(chunk[:min(left, len(chunk))])
                left -= min(left, len(chunk))
            f.write(body)
        assert path.stat().st_size == size
        out = work/(f'large-{size}'+suffix)
        invoke([compiler, 'build', path, '-o', out], work, timeout=180)
        assert invoke([out, '35'], work).stdout.splitlines() == [b'42']
        trap = invoke([out, '0'], work, 2)
        assertion = size-len(body)+body.index(b'assert')-len(BOM)+1
        assert not trap.stdout and trap.stderr.startswith(f'R008 1:{assertion} '.encode()), trap.stderr
        if peer is not None:
            old = work/(f'peer-{size}'+suffix)
            invoke([peer, 'build', path, '-o', old], work, timeout=180)
            assert old.read_bytes() == out.read_bytes(), ('image mismatch', size)
            assert invoke([old, '35'], work).stdout.splitlines() == [b'42']
            assert invoke([old, '0'], work, 2).stderr == trap.stderr
        bad = size-3
        with path.open('r+b') as f:
            f.seek(bad)
            f.write(b'\xff')
        obj = json.loads(invoke([compiler, 'check', path, '--json'], work, 1, timeout=180).stdout)
        assert obj['code'] == 'S105' and obj['span'] == dict(start=bad, end=bad+1), obj
        assert (obj['offset'], obj['line'], obj['column']) == (bad, 1, bad-2), obj
        rows.append(dict(sourceBytes=size, sha256=sha256(out.read_bytes()).hexdigest(),
                         value=42, trapColumn=assertion, offset=bad, column=obj['column']))
    return rows


def main():
    if not __debug__:
        raise RuntimeError('verification requires assertions')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--large', action='store_true')
    parser.add_argument('--peer', type=Path, help='compare large-source output bytes with a released compiler')
    parser.add_argument('--host-probe', action='store_true')
    args = parser.parse_args()
    compiler = args.compiler.resolve(strict=True)
    peer = args.peer.resolve(strict=True) if args.peer else None
    if peer and not args.large:
        parser.error('--peer requires --large')
    result = dict(host=host, compiler=sha256(compiler.read_bytes()).hexdigest())
    if peer:
        result['peer'] = sha256(peer.read_bytes()).hexdigest()
        if result['peer'] == result['compiler']:
            parser.error('expected two distinct compiler images')
    with TemporaryDirectory(dir=root/'build', prefix='source-g02-') as tmp:
        work = Path(tmp)
        result['virtual'] = check_virtual(compiler, work)
        result['diagnostics'] = check_cli(compiler, work)
        result['exports'] = check_exports(compiler, work)
        if args.host_probe:
            result['hostCases'] = check_host(compiler, work)
        if args.large:
            result['large'] = large_sources(compiler, work, peer)
    # Count only independent virtual, diagnostic, export, host arithmetic and large cases.
    result['passed'] = (result['virtual'] + result['diagnostics'] + len(result['exports']) +
                        result.get('hostCases', 0) + len(result.get('large', [])))
    print(json.dumps(result))


if __name__ == '__main__':
    main()
