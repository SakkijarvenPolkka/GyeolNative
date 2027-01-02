"""Check four device targets against hosted FP controls and independent word arithmetic.

From native/ run python -I -B -S tests/fp_target_isolation.py. Add --unicorn-dir
DIR (the directory containing unicorn/) to execute device code and --reference
PATH to compare integer images to a previous compiler. Both are optional.
"""
from hashlib import sha256
from pathlib import Path
from struct import pack, unpack
from tempfile import TemporaryDirectory
import argparse
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from boot import CALCULATE, expected, word
from freestanding import efi, examples, targets
from variants import cc, host, invoke, root, suffix, dev_success


def entry(body):
    return 'fn main(a:i64,b:i64)->i64{'+body+'}\n'


def bits(x):
    return unpack('<q', pack('<d', x))[0]


def recurrence(a, b):
    x = float(a)
    for _ in range(b):
        x = x * 0.5 + 1.0
    return bits(x)


# Inputs use the valid two-word EFI entry shape. Hosted positives ensure that
# a syntax or type error cannot masquerade as a target restriction.
floating = {
    'literal': ([entry('let ignored=2.5;return a-b;')], lambda a, b: a-b),
    'constant': (['const Rate=0.5;\n'+entry('let x=Rate;return b;')], lambda a, b: b),
    'dead': ([entry('if false { let x=to_f64(b); }return a;')], lambda a, b: a),
    'compare': ([entry('if to_f64(a)<0.5{return a;}return b;')], lambda a, b: a if a < 0.5 else b),
    'loop': ([entry('var x=to_f64(a);for i in 0..b{x=x*0.5+1.0;}return f64_bits(x);')], recurrence),
    'bits': ([entry('return f64_bits(f64_from_bits(a));')], lambda a, b: a),
    'root': ([entry('return f64_bits(sqrt_f64(to_f64(b)));')], lambda a, b: bits(b**0.5)),
    'sum': ([entry('let xs=[to_f64(a);8];return f64_bits(array_sum(xs));')], lambda a, b: bits(8.0*a)),
    'argument': ([entry('return b;'), 'fn unused(x:f64)->i64{return 1;}'], lambda a, b: b),
    'result': ([entry('return a;'), 'fn unused(x:i64)->f64{return to_f64(x);}'], lambda a, b: a),
    'helper': ([entry('return scale(a,b);'),
                'fn scale(a:i64,b:i64)->i64{return trunc_i64((to_f64(a)*0.25+to_f64(b))/2.0);}'],
               lambda a, b: int((a*0.25+b)/2.0)),
}


def compile_for(compiler, work, label, target, units, error=None, *, historical=False):
    files = []
    for i, unit in enumerate(units):
        if isinstance(unit, Path):
            files.append(unit)
        else:
            file = work/f'{label}-{i}.gy'
            file.write_bytes(('// 결\n'+unit+'\n').encode())
            files.append(file)
    many = len(files) > 1
    extension = suffix if target == host else '.efi' if target == 'uefi-x64' else '.bin'
    out = work/(label+'-'+target+extension)
    check = ['check-many' if many else 'check', *files, '--json']
    build = ['build-many', '-o', out, *files] if many else ['build', *files, '-o', out]
    diagnostics = []
    for command in (check, build):
        args = [compiler, *([] if historical else ['dev']), *command, '--target', target]
        info = json.loads(invoke(args, work, int(bool(error))).stdout)
        if not error:
            assert info == ({'ok': True} if historical else dev_success()), (args, info)
            continue
        assert info['ok'] is False and info['code'] == error and not out.exists(), (args, info)
        assert info.get('message') and info.get('hint'), info
        index = info.get('fileIndex', 1)
        assert index == len(files), (label, target, info)
        start, end = (info['span'][key] for key in ('start', 'end'))
        raw = files[index-1].read_bytes()
        assert 0 <= start < end <= len(raw) and start == info['offset'], (info, raw)
        token = raw[start:end].decode('utf8')
        diagnostics.append((index, start, end, token))
    if error:
        assert diagnostics[0] == diagnostics[1], (label, target, diagnostics)
        return diagnostics[0]
    assert out.stat().st_size, (label, target)
    return out


def execute(target, code, a, b, payload):
    # Enter only the flat integer function or the import-free EFI .text.
    # No firmware calls. Seed the caller's return location and saved GPRs.
    import unicorn as u
    from unicorn import arm64_const as arm, riscv_const as rv, x86_const as x
    base, stop, stack, data = 0x100000, 0x200000, 0x300000, 0x400000
    top = stack+65536-64
    if target == 'bare-arm64':
        cpu = u.Uc(u.UC_ARCH_ARM64, u.UC_MODE_ARM)
        pc, sp, link = arm.UC_ARM64_REG_PC, arm.UC_ARM64_REG_SP, arm.UC_ARM64_REG_LR
        first, second = arm.UC_ARM64_REG_X0, arm.UC_ARM64_REG_X1
        result = first
        saved = [getattr(arm, f'UC_ARM64_REG_X{i}') for i in range(19, 30)]
    elif target == 'bare-rv64':
        cpu = u.Uc(u.UC_ARCH_RISCV, u.UC_MODE_RISCV64)
        pc, sp, link = rv.UC_RISCV_REG_PC, rv.UC_RISCV_REG_SP, rv.UC_RISCV_REG_RA
        first, second = rv.UC_RISCV_REG_A0, rv.UC_RISCV_REG_A1
        result = first
        saved = [getattr(rv, f'UC_RISCV_REG_S{i}') for i in range(12)]
    else:
        cpu = u.Uc(u.UC_ARCH_X86, u.UC_MODE_64)
        pc, sp, link = x.UC_X86_REG_RIP, x.UC_X86_REG_RSP, None
        first, second = x.UC_X86_REG_RDI, x.UC_X86_REG_RSI
        result = x.UC_X86_REG_RAX
        saved = [getattr(x, 'UC_X86_REG_R'+s) for s in ('BX','BP','12','13','14','15')]
        if target == 'uefi-x64':
            saved.extend([first, second])
            saved.extend(getattr(x, f'UC_X86_REG_XMM{i}') for i in range(6, 16))
            first, second = x.UC_X86_REG_RCX, x.UC_X86_REG_RDX
    cpu.mem_map(base, (len(code)+4095)&-4096, u.UC_PROT_READ | u.UC_PROT_EXEC)
    cpu.mem_write(base, code)
    # Some backends fetch the return page before checking the stop address.
    cpu.mem_map(stop, 4096, u.UC_PROT_READ | u.UC_PROT_EXEC)
    cpu.mem_map(stack, 65536, u.UC_PROT_READ | u.UC_PROT_WRITE)
    cpu.mem_map(data, 4096, u.UC_PROT_READ | u.UC_PROT_WRITE)
    cpu.mem_write(data, payload)
    if link is None:
        cpu.mem_write(top-8, pack('<Q', stop))
        cpu.reg_write(sp, top-8)
    else:
        cpu.reg_write(link, stop)
        cpu.reg_write(sp, top)
    cpu.reg_write(first, data+16 if a is None else a & ((1 << 64)-1))
    cpu.reg_write(second, b & ((1 << 64)-1))
    markers = {reg: (i+1)*0x0101010101010101 for i, reg in enumerate(saved)}
    for reg, value in markers.items():
        cpu.reg_write(reg, value)
    try:
        cpu.emu_start(base, stop, count=100000)
    except u.UcError as error:
        raise AssertionError((target, a, b, hex(cpu.reg_read(pc)), str(error))) from error
    assert cpu.reg_read(pc) == stop and cpu.reg_read(sp) == top, (target, a, b, 'return')
    for reg, value in markers.items():
        assert cpu.reg_read(reg) == value, (target, a, b, 'clobber', reg)
    return word(cpu.reg_read(result)), bytes(cpu.mem_read(data, len(payload)))


def integer_cases():
    # A declaration alone needs no FP operation. These raw integers include
    # binary64 bit patterns but must retain full-width integer semantics.
    preface = 'const Rate=0.5; struct Unused{value:f64}\n'
    entry_text = entry('return calc(a,b);')
    yield 'integer', [entry_text, CALCULATE], expected
    yield 'declarations', [preface+entry_text, CALCULATE], expected
    yield 'memory', [examples/'samples.gy',
                     '@unsafe fn main(p:i64,n:i64)->i64{return changes(ptr(*mut u16,p),n);}'], None


def inputs(oracle):
    guard = b'\xa5'*16
    if oracle:
        edges = [-(1 << 63), -7, -1, 0, 1, 63, 64, 0x3ff0000000000000, 0x7ff8000000000001, (1 << 63)-1]
        for a in edges:
            for b in edges:
                yield a, b, guard, (oracle(a, b), guard)
    else:
        for samples in [[], [65535], [0, 65535, 1, 1, 32768], [3, 10, 2, 26]]:
            differences = [abs(x-y) for x, y in zip(samples, [0]+samples)]
            def buffer(values):
                return guard+pack(f'<{len(values)}H', *values)+guard
            yield None, len(samples), buffer(samples), (sum(differences), buffer(differences))


def run(work, compiler, reference, emulate):
    report = {}
    for label, (units, oracle) in floating.items():
        exe = compile_for(compiler, work, label, host, units)
        for a, b in [(-7, 0), (7, 4)]:
            got = invoke([exe, str(a), str(b)], work).stdout.splitlines()
            assert got == [str(oracle(a, b)).encode()], (label, a, b, got)
    for target in targets:
        row = report[target] = dict(rejected={}, images={})
        for label, (units, _) in floating.items():
            row['rejected'][label] = compile_for(compiler, work, label, target, units, 'S362')
        for label, text in [('main_arg', 'fn main(a:f64,b:i64)->i64{return b;}'),
                            ('main_result', 'fn main(a:i64,b:i64)->f64{return 1.0;}')]:
            row['rejected'][label] = compile_for(compiler, work, label, target, [text], 'S362')
        for label, units, oracle in integer_cases():
            image = compile_for(compiler, work, label, target, units).read_bytes()
            if target == 'uefi-x64':
                code = efi(image)
            else:
                assert not image.startswith((b'MZ', b'\x7fELF')), target
                code = image
            info = row['images'][label] = dict(sha256=sha256(image).hexdigest(), executed=0)
            if reference:
                old = compile_for(reference, work, 'ref-'+label, target, units, historical=True).read_bytes()
                info.update(reference=sha256(old).hexdigest(), identical=old == image)
            if emulate:
                for a, b, data, want in inputs(oracle):
                    got = execute(target, code, a, b, data)
                    assert got == want, (target, label, a, b, got, want)
                    info['executed'] += 1
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--compiler', type=Path, default=cc)
    cli.add_argument('--reference', type=Path, help='previous compiler for a separate byte comparison')
    cli.add_argument('--unicorn-dir', type=Path, help='run with a local Unicorn 2 installation')
    args = cli.parse_args()
    if not __debug__:
        cli.error('run with assertions enabled')
    emulator = None
    if args.unicorn_dir:
        sys.path.insert(0, str(args.unicorn_dir.resolve()))
        import unicorn
        emulator = unicorn.__version__
    compiler = args.compiler.resolve()
    reference = args.reference.resolve() if args.reference else None
    with TemporaryDirectory(prefix='fp-targets-', dir=root/'build') as tmp:
        data = run(Path(tmp), compiler, reference, emulator is not None)
    print(json.dumps(dict(host=host, compiler=sha256(compiler.read_bytes()).hexdigest(),
                          reference=sha256(reference.read_bytes()).hexdigest() if reference else None,
                          emulator=emulator, expectedError='S362', targets=data)))


if __name__ == '__main__':
    main()
