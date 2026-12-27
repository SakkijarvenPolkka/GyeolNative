"""Compare public ABI outputs against an unmodified Preview 37 reference, byte for byte.

Run --reference once with the released compiler. Use --against and a fresh --out
for each candidate. This optional developer check does not replace tests/run.py.
"""
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from struct import unpack_from
from time import perf_counter_ns
import argparse
import ctypes
import json
import os
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import epilogue, host, prologue, root, win
from foreign import integer_capacity, mixed, wide_declaration


@dataclass(frozen=True)
class Probe:
    name: str
    source: str
    expected: tuple = ()
    export: bool = False
    error: str = ''
    token: str = ''
    # Imported dummy libraries can be checked and built on either target.
    # Only applications with a real runtime oracle are executed.


def cases(target):
    yield Probe('scalar', 'fn main()->i64{return 42;}', (42,))
    offsets = [2**k+d for k in (31, 32) for d in (-1, 0, 1)]+[2**63-2]
    layout, statements, answers = [], [], []
    for i, off in enumerate(offsets):
        name = f'Sparse{i}'
        layout.append(f'struct {name} @layout({off+1},1){{p:u8 @offset({off})}}')
        statements += [f'print(sizeof({name}));print(alignof({name}));print(offsetof({name},p));']
        answers += [off+1, 1, off]
    yield Probe('sparse', '\n'.join(layout+['fn main()->unit{', *statements, '}']), tuple(answers))
    fields = ','.join(f'v{i}:'+('u8', 'u16', 'u32', 'i64')[i%4] for i in range(16))
    reads = ''.join(f'print(offsetof(Frame,v{i}));' for i in range(16))
    wire = 'struct Frame @layout(64,8){'+fields+'}\nfn main()->unit{'+reads+'}'
    yield Probe('padding', wire, tuple(i//4*16 + (0,2,4,8)[i%4] for i in range(16)))
    rows = ''.join(f'struct Row{i}{{x:i64}}\n' for i in range(128))
    use = ('fn test(v:[Row127;1],b:[bool;1])->i64{if b[0]{return v[0].x;}return 0;}\n'
           'fn main()->i64{return test([Row127(39)],[true]);}')
    yield Probe('nominal', rows+use, (39,))
    yield Probe('mismatch', rows+'fn main()->unit{let b:[bool;1]=[Row127(39)];}', error='S305')
    yield Probe('overflow', '// 결\nstruct O @layout{v:i64 @offset(9223372036854775800)}\nfn main()->unit{}',
                error='S330', token='9223372036854775800')
    yield Probe('unsigned', 'struct O @layout{v:u8 @offset(0xffffffffffffffff)}\nfn main()->unit{}',
                error='S104', token='0xffffffffffffffff')
    yield Probe('mixed', mixed[target], (42,))
    thread = root/'examples/ffi'
    parts = [(thread/p).read_text('utf8') for p in ('thread.gy', 'thread-'+target.split('-')[0]+'.gy')]
    yield Probe('callback', '\n'.join(parts), (42,))
    limit = integer_capacity(target)
    for n in (limit, limit+1):
        args = ','.join(map(str, range(n)))
        src = wide_declaration(n, 'g10-probe.dll')+'@unsafe fn main()->i64{return wide('+args+');}'
        yield Probe('stack'+str(n), src, error='S363' if n > limit else '',
                    token=f'x{limit}' if n > limit else '')
    kernel = ('@spec {range0:0 31 result:add(x0,1)}\n'
              'fn NAME(x:i64)->i64{return x+1;}\nfn main()->i64{return NAME(7);}')
    # The current language permits this spelling. This comparison does not
    # claim a C compiler will dispatch a direct call to a libc builtin name.
    for name in ('labs', 'app_labs'):
        yield Probe('export-'+name, kernel.replace('NAME', name), (8,), True)
    collision = ('// 결\n@extern("KERNEL32.dll","GetCurrentProcessId") fn proc1()->u32;\n'
                 '@extern("KERNELBASE.dll","GetCurrentProcessId") fn proc2()->u32;\n')
    reject = target == 'linux-x64'
    yield Probe('namespace', collision+kernel.replace('NAME', 'app_id'), (8,), True,
                'S363' if reject else '', '"GetCurrentProcessId"' if reject else '')


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def peak_bytes(proc):
    if not win:
        return None
    # Query the retained process handle before Popen closes it. No
    # machine-wide counters or memory readings from unrelated processes.
    class Counters(ctypes.Structure):
        _fields_ = [('size', ctypes.c_uint32), ('faults', ctypes.c_uint32),
                    ('peak', ctypes.c_size_t), ('rest', ctypes.c_size_t * 7)]
    data = Counters()
    data.size = ctypes.sizeof(data)
    ok = ctypes.windll.psapi.GetProcessMemoryInfo(
        ctypes.c_void_p(int(proc._handle)), ctypes.byref(data), data.size)
    return int(data.peak) if ok and data.peak else None


def execute(cwd, program, args, verb):
    env = {'PATH': ''}
    if win:
        env.update({k: os.environ[k] for k in ('SystemRoot', 'windir') if k in os.environ})
    start = perf_counter_ns()
    flags = subprocess.IDLE_PRIORITY_CLASS if win else 0
    with subprocess.Popen([program, *args], cwd=cwd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
                          creationflags=flags) as proc:
        try:
            stdout, stderr = proc.communicate(timeout=120)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        wall = perf_counter_ns()-start
        peak = peak_bytes(proc)
    (cwd/(verb+'.stdout')).write_bytes(stdout)
    (cwd/(verb+'.stderr')).write_bytes(stderr)
    return {'command': list(map(str, args)), 'exit': proc.returncode,
            'timeNs': wall, 'peakWorkingSetBytes': peak}, stdout, stderr


def commands(test, target):
    source = 'input.gy'
    app = 'program.exe' if target == 'windows-x64' else 'program.elf'
    yield 'check', ['check', source, '--json'], None
    yield 'build', ['build', source, '-o', app], app
    if not test.error:
        yield 'inspect', ['inspect', source, '--json'], None
    if test.export:
        yield 'export', ['check', '--export', source, '--json'], None
        for name, dest in [('header', 'module.h'), ('object', 'module.o'), ('proof', 'module.json')]:
            yield name, [name, source, '-o', dest], dest


def function_spans(raw, target, info):
    # The packed function covers the prologue and epilogue, excluding
    # inter-function padding. Inspect reports only the body in the middle.
    spans = {}
    for f in info['functions']:
        body = f['machine']['body']
        start = body['start']-len(prologue)
        end = body['end']+len(epilogue)
        assert 0 <= start < end <= len(raw)
        assert raw[start:body['start']] == prologue
        assert raw[body['end']:end] == epilogue
        spans[f['name']] = (start, end)
    if target == 'windows-x64':
        def read(fmt, p):
            return unpack_from('<'+fmt, raw, p)
        pe, = read('I', 60)
        assert raw[pe:pe+4] == b'PE\0\0' and read('H', pe+24) == (0x20b,)
        p = pe+24+read('H', pe+20)[0]
        sections = [read('8sIIII12xI', p+40*i) for i in range(read('H', pe+6)[0])]

        def offset(rva, n):
            match, = [pos+rva-base for _, _, base, size, pos, _ in sections
                      if base <= rva and rva+n <= base+size]
            assert 0 <= match and match+n <= len(raw)
            return match
        rva, size = read('II', pe+24+112+3*8)
        assert size and size % 12 == 0
        first = offset(rva, size)
        native = {}
        for at in range(first, first+size, 12):
            begin, end, unwind = read('III', at)
            start = offset(begin, end-begin)
            native[start] = start+end-begin
            assert raw[offset(unwind, 4)] & 7 == 1
        assert all(native[a] == b for a, b in spans.values())
    else:
        assert raw[:7] == b'\x7fELF\x02\x01\x01'
        start, = unpack_from('<Q', raw, 32)
        size, count = unpack_from('<HH', raw, 54)
        headers = [unpack_from('<IIQQQQQQ', raw, start+size*i) for i in range(count)]
        executable = [(h[2], h[2]+h[5]) for h in headers if h[0] == 1 and h[1] & 1]
        assert all(any(lo <= a <= b <= hi for lo, hi in executable) for a, b in spans.values())
    return spans


def verified_leaf(cwd, app, info):
    proof = json.loads((cwd/'module.json').read_bytes())
    obj = (cwd/'module.o').read_bytes()
    assert proof['objectBytes'] == len(obj)
    header = (cwd/'module.h').read_bytes()
    symbol, = proof['exports']
    body = bytes.fromhex(symbol['hex'])
    assert body and symbol['linkSymbol'].encode() in header
    p = symbol['offset']
    assert obj[p:p+len(body)] == body
    fn, = [f for f in info['functions'] if f['name'] == symbol['symbol']]
    leaf = fn['machine']['leaf']
    assert app[leaf['start']:leaf['end']] == body
    assert symbol['proof']['bytes'] == len(body)
    return body.hex()


def check_case(compiler, cwd, test, target, row):
    cwd.mkdir(parents=True)
    source = test.source.encode('utf8')
    (cwd/'input.gy').write_bytes(source)
    for verb, command, dest in commands(test, target):
        cmd = [*command, '--target', target]
        status, stdout, stderr = execute(cwd, compiler, cmd, verb)
        row['commands'][verb] = status
        assert not stderr and status['exit'] == int(bool(test.error)), (cmd, status, stderr[:180], stdout[:250])
        data = json.loads(stdout)
        assert data['ok'] == (not test.error), (cmd, data)
        if dest:
            assert (cwd/dest).exists() == (not test.error)
            if not test.error:
                assert (cwd/dest).stat().st_size > 0
        if test.error:
            assert data['code'] == test.error, (cmd, data)
            if test.token:
                token = test.token.encode()
                start = source.rindex(token)
                assert data['span'] == dict(start=start, end=start+len(token)), data
        elif verb == 'build':
            executable = cwd/dest
            app = executable.read_bytes()
        elif verb == 'inspect':
            assert data['target'] == target
            info = data
            bodies = [f['machine']['body'] for f in data['functions'] if f['machine']['body']]
            assert all(0 <= b['start'] <= b['end'] <= len(app) for b in bodies)
            row['maxBody'] = max(b['end']-b['start'] for b in bodies)
            spans = function_spans(app, target, data)
            row['maxFunctionBytes'] = max(b-a for a, b in spans.values())
            assert row['maxFunctionBytes'] <= 65536 and len(app) < 4194304
    if test.export and not test.error:
        row['leafHex'] = verified_leaf(cwd, app, info)
    if test.expected and not test.error and target == host:
        status, stdout, stderr = execute(cwd, executable, [], 'run')
        row['commands']['run'] = status
        assert not status['exit'] and not stderr and tuple(map(int, stdout.splitlines())) == test.expected, (
            status, stderr, stdout, test.expected)


def compare(reference, cwd, row, previous):
    assert previous['ok']
    ours = {key: (v['exit'], v['command']) for key, v in row['commands'].items()}
    theirs = {key: (v['exit'], v['command']) for key, v in previous['commands'].items()}
    assert ours == theirs, (ours, theirs)
    assert row['files'].keys() == previous['files'].keys()
    for name, original in previous['files'].items():
        before = reference/name
        assert before.is_file() and digest(before) == original, ('changed reference', before)
        a, b = before.read_bytes(), (cwd/name).read_bytes()
        if a != b:
            index = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
            raise AssertionError((name, 'first unequal byte', index, len(a), len(b)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--reference', action='store_true')
    mode.add_argument('--against', type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    cc = args.compiler.resolve(strict=True)
    result = dict(host=host, compiler=digest(cc), test=digest(Path(__file__)), reference=args.reference,
                  cases={}, failures=[])
    if args.against:
        baseline = args.against.resolve(strict=True)
        reference = json.loads((baseline/'report.json').read_bytes())
        assert reference['reference'] and reference['ok'] and reference['host'] == host
        assert result['test'] == reference['test'], 're-record the reference with this test'
        result['referenceCompiler'] = reference['compiler']
    out = args.out.resolve()
    out.mkdir()
    for target in ('windows-x64', 'linux-x64'):
        for test in cases(target):
            key = target+'/'+test.name
            cwd = out/key
            row = result['cases'][key] = dict(commands={}, ok=False)
            try:
                check_case(cc, cwd, test, target, row)
                row['files'] = {f.name: digest(f) for f in sorted(cwd.iterdir()) if f.is_file()}
                if args.against:
                    compare(baseline/key, cwd, row, reference['cases'][key])
                row['ok'] = True
            except (AssertionError, KeyError, TypeError, OSError, ValueError, subprocess.SubprocessError) as error:
                row['problem'] = repr(error)[:1200]
                result['failures'].append(key)
                print(key, row['problem'][:360], file=sys.stderr, flush=True)
            (out/'report.json').write_bytes((json.dumps(result, indent=2)+'\n').encode())
    assert digest(cc) == result['compiler']
    if args.against:
        assert result['cases'].keys() == reference['cases'].keys()
    result['ok'] = not result['failures']
    (out/'report.json').write_bytes((json.dumps(result, indent=2)+'\n').encode())
    print(json.dumps(dict(host=host, cases=len(result['cases']), failures=result['failures'],
                          compiler=result['compiler'], reference=args.reference)))
    return int(not result['ok'])


if __name__ == '__main__':
    raise SystemExit(main())
