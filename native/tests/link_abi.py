"""Optional C ABI oracle. The native compiler does not invoke this tool."""
from pathlib import Path
from tempfile import TemporaryDirectory
from hashlib import sha256
import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, root, host, suffix, invoke, win

source = r'''@extern("LIB","invoke") fn invoke(entry:i64,x:i64)->i64;
@extern("LIB","scale") fn scale(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64,g:i64,h:i64,i:i64,j:i64)->i64;
@extern("LIB","mix") fn mix(a:i64,b:f64,c:i64,d:f64,e:f64,f:i64,g:f64,h:i64,i:i64,j:i64,k:f64,l:i64,m:f64,n:i64,o:f64,p:f64,q:f64,r:i64)->f64;
@extern("LIB","signed_result") fn signed_result(x:i32)->i32;
@extern("LIB","unsigned_result") fn unsigned_result(x:u32)->u32;
@extern("LIB","overwrite") fn overwrite(p:*mut u32,x:u32)->unit;
@extern("LIB","advance") fn advance(p:*u32)->*u32;

@callback fn back(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64,g:i64,h:i64,i:i64,j:i64)->i64 {
    if a<0 { return scale(j,i,h,g,f,e,d,c,b,a); }
    return scale(a,b,c,d,e,f,g,h,i,j);
}
@unsafe fn main(x:i64)->i64 {
    let v=bytes(8);
    let p=ptr(*mut u32,addr(v));
    overwrite(p,-1);
    let q=advance(ptr(*u32,addr(v)));
    assert(q[0]==4294967295 && v[0]==0 && v[7]==255);
    assert(unsigned_result(-1)==4294967295 && signed_result(4294967295)==-1);
    assert(signed_result(2147483648)==-2147483648);
    assert(mix(1,2.5,3,4.5,5.5,6,7.5,8,9,10,11.5,12,13.5,14,15.5,16.5,17.5,18)==2154.0);
    assert(scale(1,2,3,4,5,6,7,8,9,10)==385);
    return invoke(addr(back),x);
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--zig', type=Path, help='use a local Zig C driver')
    args = parser.parse_args()
    command = [str(args.zig.resolve()), 'cc'] if args.zig else ['cc']
    library = 'gy_test.dll' if win else 'libgy_test.so'
    with TemporaryDirectory(prefix='abi-', dir=root/'build') as d:
        work = Path(d)
        flags = ['-std=c11', '-O2', '-shared', '-Werror', '-Wall', '-Wextra']
        if not win:
            flags += ['-fPIC']
        subprocess.run([*command, *flags, root/'tests/abi_oracle.c', '-o', work/library],
                       cwd=work, check=True, timeout=300)
        unit, app = work/'probe.gy', work/('probe'+suffix)
        unit.write_bytes(source.replace('LIB', library).encode())
        invoke([cc, 'build', unit, '-o', app], work)
        env = {'PATH': ''}
        if win:
            env.update({k: os.environ[k] for k in ('SystemRoot', 'windir') if k in os.environ})
        else:
            env['LD_LIBRARY_PATH'] = str(work)
        cases = [-2**63, -22, -1, 0, 1, 2, 23, 2**63-1]
        for x in cases:
            result = subprocess.run([app, str(x)], cwd=work, env=env,
                                    capture_output=True, timeout=10)
            order = [x, *range(2, 11)]
            if x < 0:
                order.reverse()
            expected = sum(i*v for i, v in enumerate(order, 1))
            expected = (expected+2**63) % 2**64-2**63
            assert result.returncode == 0 and not result.stderr, (x, result)
            assert int(result.stdout) == expected, (x, expected, result.stdout)
        print(json.dumps(dict(host=host, passed=len(cases), mixedArguments=18,
                              callbackArguments=10, image=sha256(app.read_bytes()).hexdigest())))


if __name__ == '__main__':
    main()
