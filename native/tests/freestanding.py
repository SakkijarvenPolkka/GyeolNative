"""Inspect the native byte streams and exercise every language/target boundary.

tests/boot.py additionally runs these streams on independent CPUs.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
from struct import unpack_from
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, root, host, suffix, invoke, dev_success

raw_targets = ('bare-x64', 'bare-arm64', 'bare-rv64')
targets = (*raw_targets, 'uefi-x64')
examples = root/'examples/device'
checks = serial = 0


def check(ok, details):
    global checks
    assert ok, details
    checks += 1


def compile_for(target, units, error=None, timed=False):
    global serial
    serial += 1
    if isinstance(units, str):
        src = work/f'case{serial}.gy'
        src.write_bytes(units.encode())
        units = [src]
    extension = '.efi' if target == 'uefi-x64' else '.bin'
    output = work/f'out{serial}{extension}'
    for verb in ('check', 'build'):
        if verb == 'check' and timed:
            continue
        single = len(units) == 1
        options = ['--json'] if verb == 'check' else ['-o', output]
        if timed:
            options.append('--timed')
        args = ([verb, *units, *options] if single or verb == 'check'
                else [verb, *options, *units])
        if not single:
            args[0] += '-many'
        cmd = [cc, 'dev', *args, '--target', target]
        result = invoke(cmd, work, int(bool(error)))
        info = json.loads(result.stdout)
        if error:
            check(info['code'] in error and not output.exists(), (args, info, units))
            if single and 'span' in info:
                src = units[0].read_bytes()
                a, b = (info['span'][k] for k in ('start', 'end'))
                check(0 <= a <= b <= len(src), (src[:100], info))
                src[:a].decode()
                src[:b].decode()
        else:
            check(info == dev_success(), (args, info))
    if not error:
        raw = output.read_bytes()
        check(len(raw) > 0, target)
        return raw


def efi(raw):
    def u32(p):
        return unpack_from('<I', raw, p)[0]
    pe = u32(60)
    opt = pe+24
    check(raw[:2] == b'MZ' and raw[pe:pe+6] == b'PE\0\0d\x86', pe)
    check(unpack_from('<H', raw, opt)[0] == 523, 'PE32+')
    check(unpack_from('<H', raw, opt+68)[0] == 10, 'EFI_APPLICATION')
    check(unpack_from('<H', raw, pe+6)[0] == 2, 'two sections')
    check(u32(opt+108) == 16, 'directory count')
    for i in range(16):
        if i != 5:
            check(unpack_from('<II', raw, opt+112+8*i) == (0, 0), ('unexpected directory', i))
    table = opt + unpack_from('<H', raw, pe+20)[0]
    check(raw[table:table+8].rstrip(b'\0') == b'.text', 'code')
    code, rva, size, start = unpack_from('<IIII', raw, table+8)
    check(rva == u32(opt+16) and 0 < code <= size, 'entry')
    check(u32(table+36) & 0xe0000000 == 0x60000000, 'read and execute')
    table += 40
    check(raw[table:table+8].rstrip(b'\0') == b'.reloc', 'relocations')
    n, addr, width, off = unpack_from('<IIII', raw, table+8)
    check((addr, n) == unpack_from('<II', raw, opt+152), 'relocation directory')
    check(start+size == off and len(raw) == off+width, 'raw extents')
    check(unpack_from('<III', raw, off) == (rva, 12, 0), 'absolute padding block')
    check(all(x == 0 for x in raw[start+code:off]+raw[off+n:]), 'padding')
    return raw[start:start+code]


def invalid(target):
    reject = {'S362'}
    for statement in ('print(3);', 'eprint("x");', 'exit(3);', 'assert(true);',
                      'let a=bytes(1);', 'let t="text";', 'let n=2.5;'):
        compile_for(target, 'fn main(a:i64,b:i64)->i64{'+statement+'return 0;}', reject)
    compile_for(target, 'fn main(a:i64,b:i64)->i64{return 0;}', reject, timed=True)
    compile_for(target, 'fn main(a:i64,b:i64)->i64{return 0;}\n'
                '@spec {range0:0 1 result:x0} fn f(x:i64)->i64{return x;}', reject)
    compile_for(target, 'fn main(a:i64,b:i64)->i64{return 0;}\n'
                'fn side()->unit{print(3);}', reject)
    compile_for(target, '@boot(15) fn main()->unit{}', reject)
    compile_for(target, '@boot(0) fn main()->unit{}', reject)
    for body in ('fn main(x:i64)->unit{}', 'fn main()->i64{return 0;}',
                 'fn main(a:i64,b:i64)->i64{return a+b;}'):
        compile_for(target, '@boot(4096) '+body, reject)
    compile_for(target, 'fn main(a:i64,b:i64)->i64{return 0;} @boot(4096) fn f()->unit{}', reject)
    compile_for(target, 'fn main(a:i64,b:i64)->i64{let p=ptr(*u8,a);return p[b];}', {'S360'})
    other = 'x86_64' if target in ('bare-rv64', 'bare-arm64') else 'riscv64'
    compile_for(target, '@unsafe fn main(a:i64,b:i64)->i64{return asm('+other+',a,b){nop;};}', {'S361'})
    if target == 'uefi-x64':
        compile_for(target, 'fn main()->unit{}', reject)
        compile_for(target, '@boot(4096) fn main(a:i64,b:i64)->i64{return 0;}', reject)
    arity = {'bare-rv64': 8, 'bare-arm64': 8, 'bare-x64': 6, 'uefi-x64': 4}[target]
    for n in (arity, arity+1):
        formals = ','.join('x'+str(i)+':i64' for i in range(n))
        args = ','.join(str(i) for i in range(n))
        compile_for(target, 'fn main(a:i64,b:i64)->i64{return sum('+args+');}'
                    'fn sum('+formals+')->i64{return x0+x'+str(n-1)+';}',
                    reject if n > arity else None)
    # Fill multiple banks of operations and blocks. A late unsupported
    # operation must still be diagnosed even after the first page.
    body = ('fn main(a:i64,b:i64)->i64{var t=a;'+'t=t+b;'*1040+
            'if t>b{t=t-b;}'*300+'while t<0{t=t+1;}')
    compile_for(target, body+'return t;}')
    compile_for(target, body+'print(t);return t;}', reject)
    compile_for(target, 'fn main(a:i64,b:i64)->i64{var t=a;'+'t=t+b;'*10000+
                'return t;}')


def main():
    global work
    with TemporaryDirectory(dir=root/'build') as folder:
        work = Path(folder)
        sample = examples/'samples.gy'
        app = work/('meter'+suffix)
        invoke([cc, 'dev', 'build-many', '-o', app, sample, examples/'host.gy'], work)
        check(invoke([app], work).stdout.strip() == b'42', 'hosted sample')
        entry = 'fn main(a:i64,b:i64)->i64{return a+2*b;}'
        if sys.platform == 'win32':
            invalid_path = work/'host.bin'
            result = invoke([cc,'dev','build-many','-o',invalid_path,sample,examples/'host.gy'],work,1)
            check(json.loads(result.stdout)['code']=='S500' and not invalid_path.exists(), 'host extension')
        hashes = {}
        for t in targets:
            raw = compile_for(t, entry)
            check(raw == compile_for(t, entry), 'determinism')
            hashes[t] = sha256(raw).hexdigest()
            if t == 'uefi-x64':
                code = efi(raw)
                check(code[:3] == b'\x48\x83\xec' and code[-1:] == b'\xc3', 'EFI body')
                efi(compile_for(t, [examples/'efi.gy']))
            else:
                check(not raw.startswith((b'MZ', b'\x7fELF')), t)
                check(raw.endswith({'bare-x64': b'\xc3', 'bare-rv64': b'\x67\x80\0\0',
                                    'bare-arm64': b'\xc0\x03\x5f\xd6'}[t]), t)
                if t != 'bare-x64':
                    check(len(raw) % 4 == 0, t)
                units = [sample, examples/'raw.gy']
                function = compile_for(t, units)
                joined = '\n'.join(p.read_text('utf8') for p in units)
                check(compile_for(t, joined) == function, 'multi-unit function')
                if t != 'bare-x64':
                    board = examples/('virt-'+t.split('-')[1]+'.gy')
                    boot = compile_for(t, [sample, board])
                    hashes[board.name] = sha256(boot).hexdigest()
                else:
                    boot = compile_for(t, '@boot(65536) fn main()->unit{}')
                    check(boot.startswith(b'\x48\xbc') and unpack_from('<Q',boot,2)[0] == 65536,
                          'board stack')
            invalid(t)
        check(len(hashes) == len(set(hashes.values())), 'distinct code')
    print(json.dumps(dict(passed=checks, host=host, images=hashes)))


if __name__ == '__main__':
    main()
