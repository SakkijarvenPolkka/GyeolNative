"""Optional hardware tests. Only local fixtures run in the emulators."""
from hashlib import sha256
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import argparse
import json
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, root, invoke


def word(x):
    return (x + (1 << 63)) % (1 << 64) - (1 << 63)


def divide(x, y):
    q = abs(x)//abs(y)
    return -q if (x < 0) != (y < 0) else q


def expected(x, y):
    u = x % (1 << 64)
    shift = y & 63
    mask = (x & y) ^ (x | y)
    v = word(~mask + (x << shift))
    v = word(v ^ (u >> shift) ^ (x >> shift))
    v = word(v + x*y + min(x, y) - max(x, y))
    if y != 0:
        q = divide(x, y)
        v = word(v + q*7 - (x - q*y))
    if x < y or (x != 0 and word(divide(y, x)) >= 3):
        v = word(-v)
    # Encode all six comparisons into observable bits.
    for bit, test in enumerate([x < y, x <= y, x == y, x != y, x >= y, x > y]):
        if test:
            v = word(v ^ (1 << bit))
    return v


CALCULATE = """
fn calc(x:i64,y:i64)->i64 {
    let mask=(x&y)^(x|y);
    var v=(~mask)+(x<<y);
    v=v^(x>>>y)^(x>>y);
    v=v+x*y+min(x,y)-max(x,y);
    if y!=0 { v=v+(x/y)*7-(x%y); }
    if x<y || (x!=0 && y/x>=3) { v= -v; }
    if x<y { v=v^1; }
    if x<=y { v=v^2; }
    if x==y { v=v^4; }
    if x!=y { v=v^8; }
    if x>=y { v=v^16; }
    if x>y { v=v^32; }
    return v;
}

fn gcd(a:i64,b:i64)->i64 {
    if b==0 { return a; }
    return gcd(b,a%b);
}

fn blend(x:i64,y:i64,z:i64,w:i64)->i64 {
    return x*3-y*5+z*7-w*11;
}

fn series(n:i64)->i64 {
    var total=0;
    for i in 1..n {
        var j=0;
        while j<i {
            j=j+1;
            if i+j==7 { continue; }
            if j>20 { break; }
            if j%2==1 { total=total+i*j; }
            else { total=total-j; }
        }
    }
    return total;
}

fn eval(a:bool,b:bool)->bool { return !a || (a && b); }
"""


def suite():
    rng = Random(320192)
    edges = [-(1<<63), -(1<<62), -2049, -2048, -65, -1, 0, 1, 63, 64,
             255, 2047, 2048, (1<<63)-1]
    pairs = [(a,b) for a in edges for b in edges]
    pairs.extend((word(rng.getrandbits(64)), word(rng.getrandbits(64))) for _ in range(128))
    tests = [f'calc({x},{y})!={expected(x,y)}' for x,y in pairs]
    for n in (0,1,3,11,37,64):
        total = sum(i*j if j%2 else -j for i in range(1,n)
                    for j in range(1,min(20,i)+1) if i+j != 7)
        tests.append(f'series({n})!={total}')
    tests.extend(['gcd(455,119)!=7', '!eval(false,true)', 'eval(true,false)',
                  'blend(gcd(4,2),blend(2,3,4,5),gcd(12,4),gcd(91,7))!=137'])
    # Cross the 12-bit stack displacement and frame-adjustment
    # thresholds. Every local stays live across the call to gcd.
    count = 540
    frame = ['fn frame(n:i64)->i64 {']
    frame.extend(f'let x{i}={i};' for i in range(count))
    frame.append('var s=gcd(91,7)+n;')
    frame.extend(f's=s+x{i};' for i in reversed(range(count)))
    frame.append('return s;}')
    for x in (-1, 42, (1<<63)-1):
        tests.append(f'frame({x})!={word(7+x+sum(range(count)))}')
    # Execute a loop with a header past the first block bank, and
    # test a jump that crosses the first instruction/value banks.
    body = ('fn banks(n:i64)->i64{var s=0;if n>0{'+'s=s+n;'*1040+'}'+
            'if s>0{s=s-1;}'*300+'for i in 0..5{s=s+i;}return s;}')
    for x in (-1, 1, 17):
        tests.append(f'banks({x})!={max(0,x*1040-300)+10}')
    text = [CALCULATE, '\n'.join(frame), body]
    driver = ['fn run()->i64 {']
    for offset in range(0,len(tests),32):
        name = 'part'+str(offset)
        text.append('fn '+name+'()->i64 {')
        for i, cond in enumerate(tests[offset:offset+32], offset+1):
            text.append(f'if {cond} {{ return {i}; }}')
        text.append('return 0;}')
        driver += [f'let v{offset}={name}();',
                   f'if v{offset}!=0 {{return v{offset};}}']
    # The driver is first to test forward calls. The part functions
    # call already emitted helpers, including a recursive one.
    return '\n'.join(driver+['return 0;}']+text)+'\n', len(tests)


def device_runner(source, expr, target):
    # Byte 0 carries a pass marker. The next two bytes encode the
    # first failing case number, including case numbers above 255.
    if target == 'bare-rv64':
        form='u8'
        uart='0x10000000'
        stack='0x87fff000'
        ram='0x84000000'
        finish='let stop=ptr(*mut u32,0x100000);_=asm(riscv64,0,0){fence;};stop[0]=0x5555;'
        add='asm(riscv64,20,22){mov t0 a0; add a0 t0 a1;}'
    else:
        form='u32'
        uart='0x09000000'
        stack='0x47fff000'
        ram='0x44000000'
        finish='_=asm(aarch64,0x84000008,0){dmb; word 0xd4000002;};'
        add='asm(aarch64,20,22){mov x9 x0; add x0 x9 x1;}'
    return source+f"""
@boot({stack}) @unsafe fn main()->unit {{
    let tx=ptr(*mut {form},{uart});
    var status={expr};
    if {add}!=42 {{ status=500; }}
    if widths({ram})!=0 {{status=501;}}
    if wide(1,2,3,4,5,6,7,gcd(40,32))!=204 {{status=502;}}
    tx[0]=42;
    tx[0]=status&255;
    tx[0]=(status>>>8)&255;
    {finish}
}}

fn wide(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64,g:i64,h:i64)->i64 {{
    return a+2*b+3*c+4*d+5*e+6*f+7*g+8*h;
}}

@unsafe fn widths(base:i64)->i64 {{
    let a=ptr(*mut u8,base);
    let b=ptr(*mut u16,base+16);
    let c=ptr(*mut u32,base+32);
    let d=ptr(*mut i64,base+48);
    a[1]= -3;
    b[2]= -3;
    c[3]= -3;
    d[0]= -3;
    let head=ptr(*mut u32,addr(c)+8);
    head[-2]=4294967297;
    if c[0]!=1 || head[1]!=4294967293 {{ return 2; }}
    if a[1]!=253 || b[2]!=65533 || c[3]!=4294967293 || d[0]!= -3 {{return 1;}}
    return 0;
}}
"""


def build(target, name, *units):
    out = work/name
    src = []
    for n, unit in enumerate(units):
        if isinstance(unit, Path):
            src.append(unit)
        else:
            path = work/f'{name}-{n}.gy'
            path.write_bytes(unit.encode('utf8'))
            src.append(path)
    invoke([cc, 'build-many', '-o', out, *src, '--target', target], work)
    hashes[name] = sha256(out.read_bytes()).hexdigest()
    return out


def virtual_board(arch, options, expected=None, *, work, share):
    cmd = ['qemu-system-'+arch, '-machine', 'q35' if arch=='x86_64' else 'virt',
           '-m', '128M', '-display', 'none', '-monitor', 'none', '-serial', 'stdio',
           '-net', 'none', '-no-reboot']
    if share:
        cmd += ['-L', share]
    p = subprocess.run([*cmd,*options], cwd=work, capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=35)
    if expected is None:
        assert p.returncode == 85, (arch,p.returncode,p.stdout[-700:],p.stderr[-500:])
    else:
        assert p.returncode==0 and p.stdout==expected, (arch,p.returncode,p.stdout[-300:],p.stderr[-500:])


def test_board(tag, arch, address, options):
    target = 'bare-'+tag
    for fixture, units, expected in [
            ('demo', [examples/'samples.gy', examples/f'virt-{tag}.gy'], b'*\n'),
            ('checks', [device_runner(program,'run()',target)], b'*\0\0')]:
        image=build(target,tag+'-'+fixture,*units)
        device=f'loader,file={image.name},addr={address},cpu-num=0,force-raw=on'
        virtual_board(arch,[*options,'-device',device],expected,work=work,share=args.share)


def efi():
    # The table validation sample normally returns to firmware.
    header=(examples/'efi.gy').read_text('utf8').replace('fn main(', 'fn validate(')
    app=build('uefi-x64','efi-test',program,header,"""
    @unsafe fn main(image:i64,system:i64)->i64 {
        var status=run();
        if validate(image,system)!=0 { status=999; }
        if status==0 {return asm(x86_64,42,0){byte 0xe7;byte 0xf4;};}
        return asm(x86_64,1,0){byte 0xe7;byte 0xf4;};
    }
    """)
    boot_efi(app,work,args.ovmf,args.share)


def boot_efi(app,work,ovmf,share,extra=()):
    disk=work/'drive'
    folder=disk/'EFI/BOOT'
    folder.mkdir(parents=True)
    (folder/'BOOTX64.EFI').write_bytes(app.read_bytes())
    variables=work/'vars.fd'
    variables.write_bytes((ovmf/'OVMF_VARS_4M.fd').read_bytes())
    code=ovmf/'OVMF_CODE_4M.fd'
    virtual_board('x86_64',[
        '-vga','none','-drive',f'if=pflash,format=raw,readonly=on,file={code.resolve()}',
        '-drive',f'if=pflash,format=raw,file={variables.name}',
        '-drive',f'format=raw,file=fat:rw:{disk.name}',
        '-device','isa-debug-exit,iobase=0xf4,iosize=0x04',*extra],work=work,share=share)


def sysv():
    # A native test caller links the exact raw body at a function symbol.
    build('bare-x64','sysv-test',program,'fn main()->i64{return run();}')
    build('bare-x64','sysv-samples',examples/'samples.gy',examples/'raw.gy')
    (work/'code.S').write_bytes(b""".text
.p2align 4
.globl test
test: .incbin "sysv-test"
.p2align 4
.globl changes
changes: .incbin "sysv-samples"
.section .note.GNU-stack,"",@progbits
""")
    (work/'caller.c').write_bytes(b"""#include <stdint.h>
#include <stdio.h>
extern int64_t changes(uint16_t*, int64_t);
extern int64_t test(void);
int main(void) {
    uint16_t input[] = {3,10,2,26};
    if (changes(input, 4)!=42 || input[1]!=7 || input[2]!=8 || input[3]!=24) return 1;
    printf("%lld\\n", (long long)test());
    return 0;
}
""")
    subprocess.run(['cc','-o','trial','caller.c','code.S'],cwd=work,check=True)
    assert invoke([work/'trial'],work).stdout==b'0\n'


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--share',type=Path,help='QEMU data directory')
    parser.add_argument('--ovmf',type=Path,default=Path('/usr/share/OVMF'))
    args=parser.parse_args()
    if not __debug__ or sys.platform!='linux':
        parser.error('run with assertions on Linux x86-64')
    if args.share:
        args.share=args.share.resolve()
    examples=root/'examples/device'
    program,total=suite()
    hashes={}
    with TemporaryDirectory(dir=root/'build') as tmp:
        work=Path(tmp).resolve()
        sysv()
        test_board('rv64','riscv64','0x80000000',['-bios','none'])
        test_board('arm64','aarch64','0x40200000',['-cpu','cortex-a57'])
        efi()
    print(json.dumps(dict(casesPerTarget=total,images=hashes,seed=320192)))
