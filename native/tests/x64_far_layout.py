"""Place the real runtime and user data far apart without a multi-GiB file.

Add only virtual spacing to the layout in a private copy. Exercise the
production range check, remeasurement, byte fixups and both image writers.
"""
from pathlib import Path
import sys, json, struct
from tempfile import TemporaryDirectory
sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, copy_compiler, invoke, win, suffix, root

source = """const samples = [7,19,41,103];
fn even(n:i64)->i64 { if n==0 { return samples[2]; } return odd(n-1)+3; }
fn odd(n:i64)->i64 { if n==0 { return samples[1]; } return even(n-1)-1; }
fn main(n:i64)->i64 { return samples[n%4]+even(n); }
"""
def run():
    checked = 0
    with TemporaryDirectory() as tmp:
        work = Path(tmp)
        copy_compiler(work)
        code = work/'src/statements.gy'
        text = code.read_text()
        anchor = 'app_link_delta(end,get(C_FUNCTION_COUNT)+reserve/12)'
        assert text.count(anchor) == 1
        # Only the extra virtual space varies. Exercise rel32 and DWORD
        # boundaries, an address much larger than 4 GiB, and i64 overflow.
        unit = work/'module.gy'
        unit.write_text(source)
        for shift in (31,32,40,63):
            gap = 1 << shift if shift < 63 else (1 << 63)-4096
            code.write_text(text.replace(anchor, f'arena_end({anchor},{gap},1,K_LAYOUT_BYTES)'))
            compiler = work/('build'+str(shift)+suffix)
            invoke([cc,'rebuild','-o',compiler],work,timeout=120)
            for target in ('linux-x64','windows-x64'):
                img = work/(target+'-'+str(shift)+'.exe')
                args = [compiler,'dev','build',unit,'--target',target,'-o',img]
                if shift==63 or (target=='windows-x64' and shift>=32):
                    err = json.loads(invoke(args,work,1).stdout)
                    assert err['code']=='S411' and not img.exists(),err
                    checked += 1
                    continue
                invoke(args,work)
                data = img.read_bytes()
                assert len(data)<1<<shift
                if target=='linux-x64':
                    pool = struct.unpack_from('<Q',data,64+3*56+16)[0]
                    assert pool>gap
                    # The virtual placement must not increase file size or
                    # move the read-only bytes outside their file segment.
                    fileoff, = struct.unpack_from('<Q',data,64+3*56+8)
                    assert fileoff+4096==len(data) and pool-fileoff>gap
                    assert struct.unpack_from('<5q',data,fileoff)==(4,7,19,41,103)
                    if not win:
                        for n in range(12):
                            out = int(invoke([img,str(n)],work).stdout)
                            expected = [7,19,41,103][n%4]+[41,22][n%2]+2*(n//2)
                            assert out==expected,(n,out,expected)
                            checked += 1
                else:
                    pool, = struct.unpack_from('<I',data,604)
                    size, = struct.unpack_from('<I',data,208)
                    assert (1<<shift)<pool<size<1<<32
                checked += 1
                # Exercise imported slots and callback addresses too.
                ffi = root/'examples/ffi'
                osname = target.split('-')[0]
                thread = work/(target+str(shift)+'-thread.exe')
                invoke([compiler,'dev','build-many','-o',thread,ffi/'thread.gy',
                        ffi/('thread-'+osname+'.gy'),'--target',target],work)
                checked += 1
                if target=='linux-x64' and not win:
                    assert int(invoke([thread],work).stdout)==42
                    checked += 1
                # Parallel replay must inherit the selected addressing mode.
                again = work/(target+str(shift)+'-replay.exe')
                invoke([*args[:-1],again,'--jobs','2'],work)
                assert data==again.read_bytes()
                checked += 1
    print(json.dumps(dict(passed=checked)))

if __name__=='__main__':run()
