"""Rebuild data.js for the playground by running a released compiler.

    python3 docs/play/build.py path/to/gyeol-linux-x64 [--check]

Every reply, byte and program output on the page comes from this script.
It needs Linux x64, llvm-objdump, llvm-objcopy and the unicorn package,
which executes the bare images. --check compares without writing.
"""
from itertools import product
from pathlib import Path
import argparse, hashlib, json, re, subprocess, tempfile

OUT = Path(__file__).with_name('data.js')

EXAMPLES = [
    dict(id='clamp', name='0~255로 자르기', show='clamp',
         intro='본문을 한 가지씩 바꿔 보세요. 결은 입력 768개를 모두 넣어 기준식과 비교합니다.',
         knobs=[('본문', ['min(max(x, 0), 255)', 'max(min(x, 255), 0)', 'min(max(x, 0), 256)',
                          'max(min(x, 0), 255)', 'x & 255']),
                ('넣을 값', ['300', '-20', '128'])],
         source='''@spec { range0: -256 511
    result: min(max(x0, 0), 255) }
@machine_contract { target: x86_64
    max_bytes: 48 max_branches: 0 }
fn clamp(x:i64)->i64 {
    return {{0}};
}

fn main()->i64 {
    return clamp({{1}});
}
'''),
    dict(id='affine', name='곱하고 더하기', show='affine',
         intro='크기 상한을 11에서 10으로 내리면, 계산이 맞아도 빌드가 멈춥니다.',
         knobs=[('연산', ['+', '-']), ('크기 상한', ['32', '11', '10'])],
         source='''@spec { range0: 0 31 range1: 0 31
    range2: 0 63
    result: add(mul(x0, x1), x2) }
@machine_contract { target: x86_64
    max_bytes: {{1}} }
fn affine(x:i64, y:i64, bias:i64)->i64 {
    let product = x * y;
    return product {{0}} bias;
}

fn main()->i64 {
    return affine(12, 3, 5);
}
'''),
    dict(id='sum', name='1부터 n까지 더하기', show='sum',
         intro='같은 합을 네 가지로 썼습니다. 답은 같고 기계어는 다릅니다.',
         knobs=[('쓰는 방법', [
             ('for', '''fn sum(n:i64)->i64 {
    var total = 0;
    for i in 1..n + 1 { total = total + i; }
    return total;
}'''), ('while', '''fn sum(n:i64)->i64 {
    var total = 0;
    var i = n;
    while i > 0 { total = total + i; i = i - 1; }
    return total;
}'''), ('재귀', '''fn sum(n:i64)->i64 {
    if n <= 0 { return 0; }
    return n + sum(n - 1);
}'''), ('공식', '''fn sum(n:i64)->i64 {
    return n * (n + 1) / 2;
}''')]), ('n', ['10', '100', '1000'])],
         source='''{{0}}

fn main()->i64 {
    return sum({{1}});
}
'''),
    dict(id='cpu', name='CPU 세 가지', show='main', args=[6, 7, 2],
         intro='같은 소스에서 CPU마다 다른 기계어가 나옵니다. 운영체제 없이 도는 이미지에서는 중간값을 매번 메모리에 썼다가 읽어서 코드가 깁니다.',
         knobs=[('계산식', ['a * b + c', '(a + b) * c', 'max(a, b) - c'])],
         targets=[('x86-64', 'bare-x64'), ('ARM64', 'bare-arm64'), ('RISC-V', 'bare-rv64')],
         source='''fn main(a:i64, b:i64, c:i64)->i64 {
    return {{0}};
}
'''),
    dict(id='simd', name='여덟 칸 한꺼번에', show='damage',
         intro='피해량 a에서 방어 b와 c를 여덟 칸 동시에 뺍니다. sub_sat는 0에서 멈추고, sub_wrap은 0보다 작아지면 65,535 쪽으로 넘어갑니다.',
         knobs=[('뺄셈', [('sub_sat', 'sub_sat(sub_sat(a, b), c)'), ('sub_wrap', 'sub_wrap(sub_wrap(a, b), c)')]),
                ('크기 상한', ['9', '8'])],
         source='''@machine_contract { target: x86_64
    max_bytes: {{1}} require_simd: true }
fn damage(a:[i64;8], b:[i64;8], c:[i64;8])->[i64;8] {
    kernel u16x8 { return {{0}}; }
}

fn main()->unit {
    let hit = damage(
        [0, 1, 20, 100, 65535, 40000, 50000, 9],
        [1, 1, 13,  30,     0, 39999, 40000, 4],
        [0, 1,  8,  10,     1,     0,  5000, 3]);
    for i in 0..8 { print(hit[i]); }
}
'''),
    dict(id='bounds', name='배열 밖 읽기', show='main',
         intro='점수는 세 개입니다. 네 번째를 읽으면 빌드는 되지만 실행하다가 그 자리에서 멈춥니다.',
         knobs=[('반복 범위', ['0..3', '1..3', '0..4'])],
         source='''fn main()->unit {
    let scores = [90, 72, 85];
    for i in {{0}} {
        print(scores[i]);
    }
}
'''),
    dict(id='typo', name='흔한 실수', show='main',
         intro='실수를 하나씩 넣어 보세요. 컴파일러가 어디를 가리키는지 볼 수 있습니다.',
         knobs=[('실수', [
             ('없음', 'let price = 1200;\n    return price * 3;'),
             ('세미콜론 빠뜨림', 'let price = 1200\n    return price * 3;'),
             ('따옴표 붙임', 'let price = "1200";\n    return price * 3;'),
             ('이름 오타', 'let price = 1200;\n    return prise * 3;'),
             ('let에 다시 대입', 'let price = 1200;\n    price = 900;\n    return price * 3;')])],
         source='''fn main()->i64 {
    {{0}}
}
'''),
]
ARCH = {'linux-x64': ('elf64-x86-64', 'x86_64'), 'bare-x64': ('elf64-x86-64', 'x86_64'),
        'bare-arm64': ('elf64-littleaarch64', 'aarch64'), 'bare-rv64': ('elf64-littleriscv', 'riscv64')}


def run(*cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, timeout=30, **kw)


def fill(source, values):
    """Substitute the choices and return the text with their character ranges."""
    text, spans = '', []
    for part in re.split(r'(\{\{\d\}\})', source):
        if re.fullmatch(r'\{\{\d\}\}', part):
            k = int(part[2])
            spans.append([len(text), len(text) + len(values[k]), k])
            part = values[k]
        text += part
    return text, spans


def disassemble(code, target, tmp, names):
    fmt, triple = ARCH[target]
    raw, obj = tmp / 'code.bin', tmp / 'code.o'
    raw.write_bytes(code)
    p = run('llvm-objcopy', '-I', 'binary', '-O', fmt, '--rename-section', '.data=.text,code', raw, obj)
    assert not p.returncode, p.stderr
    p = run('llvm-objdump', '-d', f'--triple={triple}', '--mattr=+m' if triple == 'riscv64' else '--mattr=',
            '-M', 'intel', obj)
    rows, at = [], 0
    for line in p.stdout.decode().splitlines():
        m = re.match(r'\s*([0-9a-f]+): ([0-9a-f]+(?: [0-9a-f]+)*)\s*\t(.*)', line)
        if not m:
            continue
        start = int(m[1], 16)
        assert start == at, line
        # AArch64 prints a little-endian word. Take the bytes from the image.
        size = sum(len(x) for x in m[2].split()) // 2
        text = re.sub(r'\s+(//|# ).*$', '', m[3])
        text = re.sub(r'\s*<[^>]*>', '', text).replace('\t', ' ').strip()
        text = re.sub(r'\bqword ptr |\bxmmword ptr ', '', re.sub(r'\s+', ' ', text))
        note = ''
        j = re.fullmatch(r'(call|jmp) (0x[0-9a-f]+)', text)
        if j:
            to = int(j[2], 16)
            to -= (to >> 63) << 64
            if not 0 <= to < len(code):
                note = names.get(to, '정리 코드로' if to == len(code) else '실행 지원 코드로')
                text = j[1]
        rows.append([code[start:start + size].hex(' '), text, note])
        at += size
    assert at == len(code), (at, len(code))
    return rows


def emulate(target, code, args):
    from unicorn import Uc, arm64_const as A, riscv_const as R, unicorn_const as U, x86_const as X
    base, stack, stop = 0x100000, 0x300000, 0x200000
    if target == 'bare-x64':
        uc, regs, sp, ret = Uc(U.UC_ARCH_X86, U.UC_MODE_64), [X.UC_X86_REG_RDI, X.UC_X86_REG_RSI, X.UC_X86_REG_RDX], X.UC_X86_REG_RSP, X.UC_X86_REG_RAX
    elif target == 'bare-arm64':
        uc, regs, sp, ret = Uc(U.UC_ARCH_ARM64, U.UC_MODE_ARM), [A.UC_ARM64_REG_X0, A.UC_ARM64_REG_X1, A.UC_ARM64_REG_X2], A.UC_ARM64_REG_SP, A.UC_ARM64_REG_X0
    else:
        uc, regs, sp, ret = Uc(U.UC_ARCH_RISCV, U.UC_MODE_RISCV64), [R.UC_RISCV_REG_A0, R.UC_RISCV_REG_A1, R.UC_RISCV_REG_A2], R.UC_RISCV_REG_SP, R.UC_RISCV_REG_A0
    uc.mem_map(base, 0x10000); uc.mem_map(stop, 0x1000); uc.mem_map(stack, 0x10000)
    uc.mem_write(base, code)
    top = stack + 0x8000
    if target == 'bare-x64':
        top -= 8
        uc.mem_write(top, stop.to_bytes(8, 'little'))
    elif target == 'bare-arm64':
        uc.reg_write(A.UC_ARM64_REG_X30, stop)
    else:
        uc.reg_write(R.UC_RISCV_REG_RA, stop)
    uc.reg_write(sp, top)
    for r, v in zip(regs, args):
        uc.reg_write(r, v)
    uc.emu_start(base, stop, count=10000)
    value = uc.reg_read(ret)
    return str(value - (value >> 63 << 64)) + '\n'


def machine(cc, tmp, path, target, name):
    """Return the bytes of one function in the program the compiler wrote."""
    exe = tmp / 'program'
    exe.unlink(missing_ok=True)
    p = run(cc, 'build', path, '-o', exe, '--target', target)
    assert json.loads(p.stdout)['ok'], p.stdout
    image = exe.read_bytes()
    if target != 'linux-x64':
        return image, {}, exe
    table = json.loads(run(cc, 'inspect', path, '--symbols', '--json').stdout)
    at = {f['name']: f['machine']['body'] for f in table['functions']}
    # A contract covers the leaf. The ordinary body only forwards arguments.
    leaf = next(f['machine']['leaf'] for f in table['functions'] if f['name'] == name)
    start, end = (leaf or at[name])['start'], (leaf or at[name])['end']
    return image[start:end], {b['start'] - start: n + ' 함수로' for n, b in at.items() if n != name}, exe


def record(cc, tmp, ex, picks, target):
    values = [k[1][i] if isinstance(k[1][i], str) else k[1][i][1] for k, i in zip(ex['knobs'], picks)]
    text, spans = fill(ex['source'], values)
    path = tmp / (ex['id'] + '.gy')
    path.write_text(text, encoding='utf8')
    hosted = target == 'linux-x64'
    p = run(cc, 'check', path, '--json', '--fix-suggestions', *([] if hosted else ['--target', target]))
    reply = json.loads(p.stdout)
    row = dict(text=text, spans=spans, reply=p.stdout.decode().strip())
    chars = lambda byte: len(text.encode()[:byte].decode())
    if reply['ok']:
        code, names, exe = machine(cc, tmp, path, target, ex['show'])
        row['code'] = disassemble(code, target, tmp, names)
        if '@machine_contract' in text:
            out = tmp / 'proof.json'
            out.unlink(missing_ok=True)
            assert json.loads(run(cc, 'proof', path, '-o', out).stdout)['ok']
            export, = json.loads(out.read_text())['exports']
            assert export['hex'] == code.hex()
            if 'spec' in export:
                assert export['arithmetic'] == 'exhaustive'
                row['cases'] = export['spec']['cases']
        if hosted:
            r = run(exe)
            row['run'] = (r.stdout + r.stderr).decode()
            row['exit'] = r.returncode
            m = re.match(r'R\d+ (\d+):(\d+) ', r.stderr.decode())
            if m:
                start = sum(len(l) + 1 for l in text.split('\n')[:int(m[1]) - 1]) + int(m[2]) - 1
                row['error'] = [start, start + 1]
        else:
            row['run'], row['exit'] = emulate(target, code, ex['args']), 0
        return row
    d, = reply['diagnostics']
    row['error'] = [chars(d['span']['start']), chars(d['span']['end'])]
    fail = d.get('contractFailure')
    if fail:
        # The compiler writes nothing here. Build the same body without its
        # contracts and require the bytes the diagnostic quoted.
        bare = re.sub(r'@(spec|machine_contract) \{[^}]*\}\n', '', text)
        if 'kernel' in bare:
            bare = '@machine_contract { target: x86_64 }\n' + bare
        else:
            bare = '@machine_contract { target: x86_64 max_bytes: 64 }\n' + bare
        path.write_text(bare, encoding='utf8')
        code, names, _ = machine(cc, tmp, path, target, ex['show'])
        row['code'] = disassemble(code, target, tmp, names)
        at = fail['objectOffset'] - 64
        window = bytes(fail['byteWindow'])
        assert code[at:at + len(window)] == window, (text, code.hex(), fail)
        n = 0
        for i, r in enumerate(row['code']):
            if n == at:
                row['bad'] = i
            n += len(r[0].split())
        assert 'bad' in row
        row['rejected'] = True
    return row


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument('compiler', type=Path)
    cli.add_argument('--check', action='store_true')
    args = cli.parse_args()
    cc = args.compiler.resolve()
    version = run(cc, '--version').stdout.decode().strip().splitlines()[0]
    data = dict(version=version, sha256=hashlib.sha256(cc.read_bytes()).hexdigest(), examples=[])
    with tempfile.TemporaryDirectory() as d:
        for ex in EXAMPLES:
            targets = ex.get('targets', [('', 'linux-x64')])
            rows = {}
            for t, (_, target) in enumerate(targets):
                for picks in product(*[range(len(k[1])) for k in ex['knobs']]):
                    key = '/'.join(map(str, ([t] if len(targets) > 1 else []) + list(picks)))
                    rows[key] = record(cc, Path(d), ex, picks, target)
            knobs = [dict(name=n, options=[o if isinstance(o, str) else o[0] for o in opts],
                          at=None if any(not isinstance(o, str) and '\n' in o[1] for o in opts) else i)
                     for i, (n, opts) in enumerate(ex['knobs'])]
            if len(targets) > 1:
                knobs.insert(0, dict(name='CPU', options=[n for n, _ in targets], at=None))
            data['examples'].append(dict(id=ex['id'], name=ex['name'], intro=ex['intro'], show=ex['show'],
                                         args=ex.get('args'), targets=[x for _, x in targets], knobs=knobs, rows=rows))
    text = 'const DATA = ' + json.dumps(data, ensure_ascii=False, separators=(',', ':')) + ';\n'
    if args.check:
        same = OUT.read_text(encoding='utf8') == text
        print('same' if same else 'different')
        return int(not same)
    OUT.write_text(text, encoding='utf8')
    print(len(text), 'characters,', sum(len(e['rows']) for e in data['examples']), 'results')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
