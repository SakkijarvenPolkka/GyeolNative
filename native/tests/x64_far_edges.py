"""Exercise the production far-control encoder at both ends of i64 storage.

The host stores just the bytes of each instruction sequence, preserving
the real virtual offsets for PC reads and all signed displacement writes.
"""
import json
from pathlib import Path
import re
from struct import pack_into, unpack_from
from subprocess import Popen, PIPE
import sys
from tempfile import TemporaryDirectory
from threading import Timer

sys.path.insert(0, str(Path(__file__).resolve().parent))
from front64_lanes import DRIVER, declaration
from variants import cc, invoke, root, suffix
from x64_code_growth import production

MAX = (1 << 63)-1
ADAPTER = """
fn x64_pc()->i64 {print(-2);return read_cell();}
fn x64_byte(b:i64)->i64 {print(b);return b;}
fn fix(site:i64,target:i64)->i64 {print(-3);print(site);print(target);return 0;}
fn emit(key:i64,offset:i64)->i64 {
    if key != K_FETCH_BYTE {return -1;}
    print(-4);print(offset);return read_cell();
}
fn get(idx:i64)->i64 {if idx == C_FAR_CODE {return 1;} return 0;}
fn main(cond:i64,target:i64)->unit {
    if cond == 16 {_ = x64_far_address(0,target);}
    else {
        if cond == 17 {_ = x64_far_pair(11,10,target);}
        else {_ = x64_far_patch(x64_branch(cond),target);}
    }
    print(-5);
}
"""


def generate(directory):
    body = production({
        'word_x64.gy': 'x64_wide x64_rel32 x64_small x64_mod x64_rex x64_rr x64_rip '
                       'x64_le x64_memory x64_scale x64_scaled x64_displaced x64_movabs x64_index_mode x64_far_pair '
                       'x64_far_address x64_near_branch x64_far_mode x64_branch',
        'x64.gy': 'x64_far_patch',
    }) + declaration(DRIVER, 'read_cell') + '\n' + ADAPTER
    constants = []
    for name in ('word_x64', 'arena', 'spelling'):
        unit = (root/'src'/f'{name}.gy').read_text('utf8')
        for m in re.finditer(r'^const (\w+)\s*=[^;]+;', unit, re.M):
            if re.search(r'\b'+m[1]+r'\b', body):
                constants.append(m[0])
    source = directory/'edge.gy'
    source.write_text('\n'.join(constants)+'\n'+body, 'utf8')
    out = directory/('edge'+suffix)
    invoke([cc,'dev','build',source,'-o',out],directory)
    return out


def encode(exe, origin, cond, target):
    code = bytearray()
    with Popen([exe,str(cond),str(target)],cwd=exe.parent,stdin=PIPE,stdout=PIPE) as child:
        timeout = Timer(15,child.kill)
        timeout.start()
        try:
            def number():
                return int(child.stdout.readline())
            while True:
                op = number()
                if op == -5:
                    break
                if op == -3:
                    site, dest = number(), number()
                    if site < 0:
                        assert 8 <= -site-origin <= len(code)
                        pack_into('<q',code,-site-origin-8,dest)
                    else:
                        assert 4 <= site-origin <= len(code) and 0 <= dest <= MAX
                        pack_into('<i',code,site-origin-4,dest-site)
                    continue
                if op == -2:
                    reply = origin+len(code)
                elif op == -4:
                    position = number()-origin
                    assert 0 <= position < len(code)
                    reply = code[position]
                else:
                    code.append(op)
                    continue
                child.stdin.write(f'{reply}\n'.encode())
                child.stdin.flush()
            assert child.wait(timeout=10)==0
        finally:
            timeout.cancel()
    return code


def check(code, origin, cond, target):
    def signed(at):
        return unpack_from('<i',code,at)[0]

    # Decode each operand independently of the emitter's site offsets.
    at = 0
    if cond == 16:
        assert code[:5] == bytes.fromhex('4c 89 5c 24 08')
        at = 5
        head = '48 8d 05 00 00 00 00 49 bb'
        tail = '4a 8d 04 18 4c 8b 5c 24 08'
    elif cond == 17:
        head = '4c 8d 1d 00 00 00 00 49 ba'
        tail = '4f 8d 1c 13'
    else:
        head = '4c 8d 1d 00 00 00 00 48 b8'
        if cond >= 0:
            assert code[:2] == bytes([15,128+(cond^1)]) and 6+signed(2) == len(code)
            at += 6
        if cond != -2:
            assert code[at] == 233
            displacement = target-(origin+at+5)
            if -(1<<31) <= displacement < 1<<31:
                assert signed(at+1) == displacement
                return
            assert signed(at+1) == 0
            assert code[at+5:at+14] == bytes.fromhex('4c 89 1c 24 48 89 44 24 08')
            at += 14
            tail = '4d 8d 1c 03 48 8b 44 24 08 4c 89 5c 24 08 4c 8b 1c 24 ff 64 24 08'
        else:
            tail = '4d 8d 1c 03 49 ff d3'
    assert code[at:at+9] == bytes.fromhex(head)
    assert code[at+17:] == bytes.fromhex(tail)
    assert origin+at+7+unpack_from('<q',code,at+9)[0] == target


def main():
    count = 0
    with TemporaryDirectory() as tmp:
        exe = generate(Path(tmp))
        for cond in range(-2,18):
            increment = 12 if cond == 16 else (7 if cond in (-2,17) else (5 if cond == -1 else 11))
            cases = [(1024,MAX), (MAX-128,0), (1<<48,(1<<60)+123), ((1<<60)+123,1<<48)]
            for d in (-1,0,1):
                cases.extend([(1024,1024+increment+(1<<31)-1+d),
                              (MAX-128,MAX-128+increment-(1<<31)+d),
                              (1024,(1<<32)+d), ((1<<32)+d,1024)])
            for origin,target in cases:
                check(encode(exe,origin,cond,target),origin,cond,target)
                count += 1
    print(json.dumps(dict(passed=count)))


if __name__ == '__main__':
    main()
