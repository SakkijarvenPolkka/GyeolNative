"""Optional large-image test. Exercise real calls across a reachable asm body."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from filecmp import cmp
from struct import pack, unpack_from
import argparse
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, invoke, root
from freestanding import efi, targets
from device_functions import architecture, function, instructions, step, SMALL


def emit(source, target, payloads):
    # A binary tree keeps every body reachable without a deep call chain.
    # Each decision consumes the next high bit of b. The other main path
    # calls the end of the image and returns via the first helper.
    count = len(payloads)
    with source.open('x', encoding='ascii', newline='\n') as f:
        f.write('@unsafe fn main(a:i64,b:i64)->i64 {\n'
                '    if a<0 { return part1(a,b); }\n'
                '    return last(a,b);\n}\n'
                'fn first(a:i64,b:i64)->i64 { return a+3*b; }\n')
        for i in range(1, count):
            f.write(f'@unsafe fn part{i}(a:i64,b:i64)->i64 {{\n'
                    f'    if b<0 {{ return part{2*i}(a,b<<1); }}\n'
                    f'    return part{2*i+1}(a,b<<1);\n}}\n')
        for i, size in enumerate(payloads, count):
            f.write(f'@unsafe fn part{i}(a:i64,b:i64)->i64 {{\n'
                    '    return asm('+architecture(target)+',a,b){\n')
            f.write(instructions(target, size))
            f.write('\n};\n}\n')
        f.write('fn last(a:i64,b:i64)->i64 { return first(a,b)-b; }\n')


def build(compiler, work, target, source, name):
    ext = '.efi' if target == 'uefi-x64' else '.bin'
    image = work/(name+ext)
    args = [compiler, 'build', source, '-o', image, '--target', target]
    result = invoke(args, work, timeout=1800)
    assert json.loads(result.stdout) == {'ok': True} and image.is_file(), (args, result.stdout)
    return image


def plan(compiler, work, target):
    # Derive all machine-code lengths from real target outputs. One more
    # leaf adds one dispatcher and one function, regardless of tree depth.
    unit = step(target)
    source = work/'body.gy'
    source.write_bytes(function(target, unit).encode())
    leaf = text_span(build(compiler, work, target, source, 'body'), target)[1]-unit
    lengths = []
    for count in (1, 2):
        name = 'sample-'+str(count)
        source = work/(name+'.gy')
        emit(source, target, [unit]*count)
        measured = text_span(build(compiler, work, target, source, name), target)[1]
        lengths.append(measured-unit*count)
    extra = lengths[1]-lengths[0]
    assert 0 < leaf < extra < lengths[1] < SMALL
    return leaf, lengths[0], extra


def split(goal, shape, target):
    leaf, initial, extra = shape
    unit = step(target)
    count = (goal+SMALL-1)//SMALL
    room = goal-initial-(count-1)*extra
    assert room > 0 and room % unit == 0
    each, more = divmod(room//unit, count)
    payloads = [(each+(i < more))*unit for i in range(count)]
    assert min(payloads) > 0 and max(payloads)+leaf <= SMALL
    return payloads


def file_hash(path):
    digest = sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def text_span(image, target):
    if target != 'uefi-x64':
        return 0, image.stat().st_size
    raw = image.read_bytes()
    code = efi(raw)
    opt = unpack_from('<I', raw, 60)[0]+24
    aligned = (len(code)+511) & -512
    assert unpack_from('<I', raw, opt+4)[0] == aligned
    assert unpack_from('<I', raw, opt+56)[0] == ((len(code)+4095) & -4096)+8192
    assert raw[1024:1024+len(code)] == code and len(raw) == aligned+1536
    return 1024, len(code)


def execute(image, target):
    import unicorn as u
    from unicorn import arm64_const as a, riscv_const as r, x86_const as intel
    if target == 'bare-arm64':
        cpu = u.Uc(u.UC_ARCH_ARM64, u.UC_MODE_ARM)
        pc, sp, ret = a.UC_ARM64_REG_PC, a.UC_ARM64_REG_SP, a.UC_ARM64_REG_LR
        x, y = a.UC_ARM64_REG_X0, a.UC_ARM64_REG_X1
    elif target == 'bare-rv64':
        cpu = u.Uc(u.UC_ARCH_RISCV, u.UC_MODE_RISCV64)
        pc, sp, ret = r.UC_RISCV_REG_PC, r.UC_RISCV_REG_SP, r.UC_RISCV_REG_RA
        x, y = r.UC_RISCV_REG_A0, r.UC_RISCV_REG_A1
    else:
        cpu = u.Uc(u.UC_ARCH_X86, u.UC_MODE_64)
        pc, sp, ret = intel.UC_X86_REG_RIP, intel.UC_X86_REG_RSP, None
        x, y = intel.UC_X86_REG_RDI, intel.UC_X86_REG_RSI
        if target == 'uefi-x64':
            x, y = intel.UC_X86_REG_RCX, intel.UC_X86_REG_RDX
    page, stop, stack = 0x1000000, 0x10000, 0x70000000
    start = page+(4096 if target == 'uefi-x64' else 0xffc)
    offset, size = text_span(image, target)
    cpu.mem_map(page, (size+start-page+4095) & -4096, u.UC_PROT_READ | u.UC_PROT_EXEC)
    cpu.mem_map(stop, 4096, u.UC_PROT_READ | u.UC_PROT_EXEC)
    cpu.mem_map(stack, 65536, u.UC_PROT_READ | u.UC_PROT_WRITE)
    digest = sha256()
    with image.open('rb') as f:
        f.seek(offset)
        pos = start
        while pos < start+size:
            block = f.read(min(1 << 20, start+size-pos))
            assert block
            digest.update(block)
            cpu.mem_write(pos, block)
            pos += len(block)
    sites = []

    def record(cpu, address, width, data):
        sites.append(address-start)

    cpu.hook_add(u.UC_HOOK_CODE, record)
    left, right = (1 << 32)+5, (1 << 31)-1
    top = stack+65536
    result = x
    if ret is None:
        top -= 64
        cpu.mem_write(top-8, pack('<Q', stop))
        cpu.reg_write(sp, top-8)
        result = intel.UC_X86_REG_RAX
    else:
        cpu.reg_write(sp, top)
        cpu.reg_write(ret, stop)
    cpu.reg_write(x, left)
    cpu.reg_write(y, right)
    cpu.emu_start(start, stop, count=512)
    assert cpu.reg_read(pc) == stop and cpu.reg_read(sp) == top
    assert cpu.reg_read(result) == left+2*right
    assert max(sites) >= size-512 and min(sites) == 0
    assert any(i >= size-512 and j < 512 for i, j in zip(sites, sites[1:])), sites
    row = dict(bytes=size, fileBytes=image.stat().st_size, sha256=digest.hexdigest(),
               image=file_hash(image), result=cpu.reg_read(result),
               lastOffset=max(sites), executed=len(sites), leafRuns=[])
    # Both signs exercise different leaves with actual padding instructions.
    for path in (0, 1 << 63):
        sites.clear()
        if ret is None:
            cpu.mem_write(top-8, pack('<Q', stop))
            cpu.reg_write(sp, top-8)
        else:
            cpu.reg_write(ret, stop)
        cpu.reg_write(x, (1 << 64)-9)
        cpu.reg_write(y, path)
        cpu.emu_start(start, stop, count=100000)
        assert cpu.reg_read(pc) == stop and cpu.reg_read(sp) == top
        assert cpu.reg_read(result) == (1 << 64)-9
        assert 0 < max(sites) < size-32 and len(sites) > 512
        row['leafRuns'].append(dict(lastOffset=max(sites), executed=len(sites)))
    assert row['leafRuns'][0]['lastOffset'] != row['leafRuns'][1]['lastOffset']
    return row


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--compiler', type=Path, default=cc)
    p.add_argument('--unicorn-dir', type=Path, required=True)
    p.add_argument('--reference', type=Path)
    p.add_argument('--target', choices=targets, default='bare-arm64')
    p.add_argument('--mib', type=int, choices=(4, 64), required=True)
    args = p.parse_args()
    if not __debug__:
        p.error('verification requires assertions')
    sys.path.insert(0, str(args.unicorn_dir.resolve()))
    import unicorn
    compiler = args.compiler.resolve()
    rows = []
    with TemporaryDirectory(dir=root/'build', prefix='device-span-') as td:
        work = Path(td)
        target = args.target
        shape = plan(compiler, work, target)
        unit = step(target)
        for side in ((-unit, 0, unit) if args.mib == 4 else (-unit, unit)):
            goal = (args.mib << 20)+side
            payloads = split(goal, shape, target)
            name = 'bytes-'+str(goal)
            source = work/(name+'.gy')
            emit(source, target, payloads)
            image = build(compiler, work, target, source, name)
            measured = text_span(image, target)[1]
            assert measured == goal, (measured, goal)
            row = execute(image, target)
            row.update(leafCount=len(payloads), largestLeaf=shape[0]+max(payloads),
                       source=file_hash(source))
            if args.reference and goal <= 4 << 20:
                prior = build(args.reference.resolve(), work, target, source, name+'-ref')
                assert cmp(image, prior, shallow=False), (target, goal, 'complete image differs')
                row.update(referenceImage=file_hash(prior))
            rows.append(row)
    report = dict(compiler=file_hash(compiler), target=args.target, emulator=unicorn.__version__,
                  shape=shape, results=rows)
    if args.reference:
        report['reference'] = file_hash(args.reference.resolve())
    print(json.dumps(report))


if __name__ == '__main__':
    main()
