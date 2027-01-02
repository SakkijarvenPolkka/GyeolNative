"""Exercise the opt-in memory boundary only on live, allocated storage."""
from pathlib import Path
from tempfile import TemporaryDirectory
from random import Random
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import root, cc, host, suffix, invoke, dev_success

checks = 0
serial = 0


def check(ok, details):
    global checks
    assert ok, details
    checks += 1


def build(source, error=None):
    global serial
    serial += 1
    unit = work/f'm{serial}.gy'
    unit.write_bytes(source.encode())
    exe = work/(unit.stem+suffix)
    for verb in ('check', 'build'):
        args = ['--json'] if verb == 'check' else ['-o', exe]
        cmd = [cc, 'dev', verb, unit, *args]
        info = json.loads(invoke(cmd, work, int(error is not None)).stdout)
        if error:
            check(info['code'] in error and not exe.exists(), (source, info))
        else:
            check(info == dev_success(), info)
    if error:
        return None, None
    result = json.loads(invoke([cc, 'inspect', unit, '--json'], work).stdout)
    for item in result['functions']:
        first = item['span']['start']
        marked = source.encode()[first:].startswith(b'@unsafe')
        check(item.get('unsafe', False) is marked, item)
        query = json.loads(invoke([cc,'query',unit,'--function',item['name']],work).stdout)
        check(query['symbol'].get('unsafe', False) is marked, query['symbol'])
    return exe, {f['name']: f for f in result['functions']}


def result(exe, args, expected):
    actual = invoke([exe, *map(str, args)], work).stdout.decode().splitlines()
    check(actual == list(map(str, expected)), (args, expected, actual))


def signed(x):
    return (x + 2**63) % 2**64 - 2**63


with TemporaryDirectory(prefix='raw-', dir=root/'build') as folder:
    work = Path(folder)
    rng = Random(320071)
    for bits, ty in ((8, 'u8'), (16, 'u16'), (32, 'u32'), (64, 'i64')):
        # Unaligned base, negative indices, a pointer result, another
        # allocation after the final addr, reads through a narrower view.
        src = f"""@unsafe fn write(p:*mut {ty},i:i64,x:i64)->*mut {ty} {{
    p[i]=x;
    return p;
}}
@unsafe fn read(p:*{ty},i:i64)->i64 {{return p[i];}}
@unsafe fn main(x:i64,i:i64)->i64 {{
    let a=bytes(80);
    let start=addr(a)+33;
    let b=bytes(80);
    let p=write(ptr(*mut {ty},start),i,x);
    let bytes_at=ptr(*u8,addr(p));
    print(bytes_at[i*{bits//8}]);
    print(bytes_at[i*{bits//8}+{bits//8-1}]);
    print(b[33+i*{bits//8}]);
    return read(ptr(*{ty},addr(p)),i);
}}"""
        exe, fns = build(src)
        check(fns['write']['result'] == '*mut '+ty, fns['write'])
        check(fns['read']['parameters'][0]['type'] == '*'+ty, fns['read'])
        for i in range(-4, 5):
            for x in (-2**63, 2**63-1, 0, -1, rng.randrange(-2**63, 2**63)):
                y = x if bits == 64 else x % 2**bits
                result(exe, [x, i], [x & 255, x >> (bits-8) & 255, 0, y])
    exe, _ = build("""fn mark(x:i64)->i64 { print(x); return x; }
@unsafe fn main(x:i64)->i64 {
    let y=asm(x86_64,mark(x),mark(7)) { mov r11 rax; mul r11 rcx; mov rax r11; };
    return asm(x86_64,y,0) { byte 0x90; bswap rax; };
}""")
    for x in [0, 1, -1, 42, -2**63, 2**63-1]:
        y = int.from_bytes(signed(7*x).to_bytes(8,'little',signed=True),'big',signed=True)
        result(exe,[x],[x,7,y])
    for code, fragment in [
        ('S360', 'fn main()->i64 {return addr(ptr(*u8,0));}'),
        ('S360', 'fn main()->i64 {return ptr(*u8,0)[0];}'),
        ('S360', 'fn f(p:*u8)->i64 {return p[0];} fn main()->i64{return 1;}'),
        ('S360', 'fn main()->i64{return asm(x86_64,1,2){add rax rcx;};}'),
        ('S360', 'fn main()->unit {helper();} @unsafe fn helper()->unit{}'),
        ('S360', 'fn main()->i64{return f(2);} @unsafe fn f(x:i64)->i64{return x;}'),
        ('S360', '@unsafe @spec {range0: 0 1 result: x0} fn f(x:i64)->i64{return x;} fn main()->unit{}'),
        ('S304', '@unsafe fn main()->unit {let p=ptr(*u8,0);p[0]=1;}'),
        ('S305', '@unsafe fn main()->unit {let p:*mut u8=ptr(*u8,0);}'),
        ('S305', '@unsafe fn main()->unit {let p:*u8=ptr(*u16,0);}'),
        ('S305', '@unsafe fn main()->unit {let p:*u8=1;}'),
    ]:
        build(fragment, {code})
    for text in ['mov rsp rax;', 'add rax rbx;', 'byte 256;', 'mov rax;', '', 'jmp 1;']:
        build('@unsafe fn main()->i64{return asm(x86_64,0,0){'+text+'};}', {'S361'})
    build('@unsafe fn main()->i64{return asm(riscv64,0,0){nop;};}', {'S361'})
    build('@unsafe fn main()->i64{return asm(x86_64,0,0){nop};}', {'S201'})

print(json.dumps(dict(passed=checks, host=host, programs=serial)))
