"""Run the native bootstrap seed and host assembler across old size boundaries."""
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack_from
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from branch_seed_probe import stage_inputs
from variants import cc, host, invoke, root, suffix, win, dev_success


def rebuild(tool, tree, out, verb='rebuild-seed', reject=None, target=None):
    assert not out.exists(), out
    extra = ['--target', target] if target else []
    result = invoke([tool, verb, '-o', out, *extra], tree, int(bool(reject)), timeout=120)
    row = json.loads(result.stdout)
    if reject:
        assert row['code'] == reject and not out.exists(), (row, out)
    else:
        assert row == {'ok': True} and out.is_file(), (row, out)
    return out


def fixture(wrong):
    # Run through the seed itself. Decimal and hexadecimal spellings of
    # the lowest signed word both require a sign-aware integer reader.
    probe = -9223372036854775807 if wrong else -9223372036854775808
    return f"""fn probe_results()->bool {{
    let lo:i64={probe};
    let hi:i64=9223372036854775807;
    if lo!=(1<<63) || lo!=-0x8000000000000000 {{return false;}}
    if ~hi!=lo || hi+lo!=-1 {{return false;}}
    if 4294967296!=(1<<32) || 2147483648!=(1<<31) {{return false;}}
    return -4294967296+4294967295==-1 && -2147483648+2147483647==-1;
}}
""".encode()


def budget_cases(w):
    # Accepted UTF-8 output sizes keep the existing public CLI contract.
    # Large option strings must not wrap to small legal values.
    values = [str(2**n+delta) for n in (31, 32, 63) for delta in (-1, 0, 1)]
    values.extend((str(-(2**63)), str(2**64+32), str(2**64+1_000_000)))
    for value in values:
        p = invoke([cc, 'context', '--budget', value], w, 1)
        assert json.loads(p.stdout)['code'] == 'S500', (value, p.stdout)
    return len(values)


def manifest_case(seed, src, baseline):
    # Additional empty source units change the size of the manifest,
    # without changing any function or generated instruction.
    path = src/'seed/sources.txt'
    original = path.read_bytes()
    extra = 'src/pad_'+'m'*110+'.gy'
    (src/extra).write_bytes(b'')
    line = extra.encode()+b'\n'
    listing = original.rstrip(b'\n')+b'\n'+line*((1 << 22)//len(line)+1)
    assert len(listing) > (1 << 22)
    path.write_bytes(listing.rstrip(b'\n'))
    out = rebuild(seed, src, src/('expanded'+suffix))
    assert out.read_bytes() == baseline.read_bytes()
    path.write_bytes(listing+b'src/../invalid.gy')
    rebuild(seed, src, src/('invalid-list'+suffix), reject='S507')
    path.write_bytes(original)


def seed_cases(w):
    first = rebuild(cc, root, w/('first'+suffix))
    seed = rebuild(first, root, w/('seed'+suffix))
    src = w/'seed-input'
    src.mkdir()
    unit = stage_inputs(src, root)
    baseline = seed.read_bytes()
    for wrong in (False, True):
        unit.write_bytes(fixture(wrong))
        changed = rebuild(seed, src, w/(f'probe-{wrong}'+suffix))
        assert changed.read_bytes() != baseline
        # Execute the changed seed. A wrong bound must stop the rebuild.
        out = rebuild(changed, root, w/(f'observed-{wrong}'+suffix),
                      reject='S507' if wrong else None)
        if not wrong:
            assert out.read_bytes() == baseline
            manifest_case(seed, src, changed)
    for i, literal in enumerate(('9223372036854775808', '-9223372036854775809',
                                 '0x8000000000000000', '-0x8000000000000001')):
        unit.write_bytes(f'fn probe_results()->bool {{return {literal}==0;}}'.encode())
        for issuer, label in [(seed, 'seed'), (cc, 'full')]:
            rebuild(issuer, src, w/(f'{label}-invalid-{i}'+suffix), reject='S104')
    # A leading minus still counts towards the seed expression depth.
    for n in (88, 89):
        expression = '('*n+'-1'+')'*n
        unit.write_bytes(f'fn probe_results()->bool {{return {expression}!=0;}}'.encode())
        rebuild(seed, src, w/(f'depth-{n}'+suffix), reject='S404' if n == 89 else None)
    return sha256(baseline).hexdigest()


def host_cases(w):
    source = w/'host'
    source.mkdir()
    for name in ('windows.gya', 'history.gya'):
        (source/name).write_bytes((root/'host'/name).read_bytes())
    history = source/'history.gya'
    original = history.read_bytes()
    marker = b'  invoke iat:GetCommandLineW\n'
    assert original.count(marker) == 1
    verb = 'rebuild-history'
    clean = rebuild(cc, w, w/'clean.exe', verb)
    # Independent rel32 bytes include both directions. The first jump
    # skips all of the synthetic labels when the tool is executed.
    count = 8220
    long_name = 'extended_'+'q'*200
    labels = ''.join(f'  jmp g{i}\nlabel g{i}\n' for i in range(count))
    block = f'  jmp {long_name}\nlabel begin_rows\n'+labels+'  jmp begin_rows\n'
    body = b'\xe9\x00\x00\x00\x00'*count+b'\xe9'+pack('<i', -5*(count+1))
    expected = b'\xe9'+pack('<i', len(body))+body
    block += f'label {long_name}\n'
    for value in (-(1 << 63), (1 << 63)-1, (1 << 31)-1, 1 << 31, (1 << 32)-1, 1 << 32):
        block += f'  imm rax {value}\n'
        if 0 <= value < 1 << 32:
            expected += b'\xb8'+pack('<I', value)
        else:
            expected += b'\x48\xb8'+pack('<q', value)
    block += '  imm rax 00000000000000000000000004294967296\n'
    expected += b'\x48\xb8'+pack('<q', 1 << 32)
    frames = ''.join(f'frame f{i} 1 1 rbx\n  imm rax {i}\nend 1\n' for i in range(1030))
    text = original.replace(b'frame entry ', frames.encode()+b'frame entry ', 1)
    history.write_bytes(text.replace(marker, block.encode()+marker))
    wide = rebuild(cc, w, w/'wide.exe', verb)
    data = wide.read_bytes()
    assert data.count(expected) == 1, 'incorrect rel32 or immediate bytes'
    pe, = unpack_from('<I', data, 60)
    directory = pe+24+112+3*8
    records = unpack_from('<I', data, directory+4)[0]//12
    assert records > 1030, records
    if win:
        assert invoke([clean, '--help'], w).stdout == invoke([wide, '--help'], w).stdout
    assert b'g11_unbound' not in original+(source/'windows.gya').read_bytes()
    errors = ('  jmp g11_unbound\n', 'label x\nlabel x\n',
              '  imm rax -9223372036854775809\n', '  imm rax 9223372036854775808\n',
              '  imm rax 18446744073709551616\n', '  imm rax -\n')
    for i, part in enumerate(errors):
        history.write_bytes(original.replace(marker, part.encode()+marker))
        rebuild(cc, w, w/f'invalid-host-{i}.exe', verb, 'S508')
    return records


def linux_workspace(w):
    # All hosts emit ELF. An idle extension cannot cost the process one
    # virtual word per logical cell. Exercise a constrained loader on Linux.
    elf = rebuild(cc, root, w/'compiler-linux', 'rebuild', target='linux-x64') if win else cc
    image = elf.read_bytes()
    assert image[:7] == b'\x7fELF\x02\x01\x01'
    offset, = unpack_from('<Q', image, 32)
    width, count = unpack_from('<HH', image, 54)
    segments = [unpack_from('<IIQQQQQQ', image, offset+i*width) for i in range(count)]
    writable, = [row for row in segments if row[:2] == (1, 6)]
    ceiling = 384 << 20
    assert 0 < writable[6] < ceiling and writable[5] <= writable[6], writable
    if sys.platform == 'linux':
        import resource
        import subprocess

        def limit():
            resource.setrlimit(resource.RLIMIT_AS, (ceiling, ceiling))

        def run(*args):
            p = subprocess.run(args, cwd=w, env={'PATH': ''}, preexec_fn=limit,
                               input=b'', capture_output=True, timeout=60)
            assert p.returncode == 0 and not p.stderr and p.stdout, (args, p)
            return p.stdout

        for binary in (elf, w/('seed'+suffix)):
            for flag in ('--version', '--help'):
                assert run(binary, flag) == invoke([binary, flag], w).stdout
        (w/'small.gy').write_bytes(b'fn main()->i64{return 6*7;}')
        assert json.loads(run(elf, 'dev', 'build', 'small.gy', '-o', 'app')) == dev_success()
        assert run(w/'app') == b'42\n'
    return writable[6]


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('verification requires assertions')
    with TemporaryDirectory(dir=root/'build', prefix='seed-widths-') as folder:
        work = Path(folder)
        options = budget_cases(work)
        digest = seed_cases(work)
        frames = host_cases(work)
        size = linux_workspace(work)
        print(json.dumps(dict(passed=4, host=host, seed=digest, rejectedOptions=options, unwindRows=frames, linuxRW=size)))
