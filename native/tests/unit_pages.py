"""Check source rows, module lookups, diagnostics and incremental identities.

--large runs the full production manifest reader beyond its direct prefix.
The small test changes the prefix in a private rebuild so ordinary command
lines can cross the same boundary on both Linux and Windows.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse,json,re,sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import cc,copy_compiler,host,invoke,root,suffix

BOM=b'\xef\xbb\xbf'


def small(work,direct):
    copy_compiler(work)
    arena=work/'src/arena.gy'
    text=arena.read_text('ascii')
    # Keep one direct row and the module-zero sentinel. No production flags.
    for key,n,k in [('N_UNITS',direct,1),('N_MODULES',direct+1,2)]:
        before=f'const {key} = {n};'
        assert text.count(before)==1
        text=text.replace(before,f'const {key} = {k};')
    arena.write_bytes(text.encode('ascii'))
    for name in ['linux','windows']:
        path=work/'host'/(name+'.gya')
        code=path.read_text('ascii')
        begin=code.index('frame source-row ')
        end=code.index('\nend 1',begin)
        frame=code[begin:end]
        assert frame.count(f'rcx {direct}\n')==2
        path.write_bytes((code[:begin]+frame.replace(f'rcx {direct}\n','rcx 1\n')+code[end:]).encode('ascii'))
    compiler=work/('small'+suffix)
    replay=work/('replay'+suffix)
    invoke([cc,'rebuild','-o',compiler],work,timeout=180)
    invoke([compiler,'rebuild','-o',replay],work,timeout=180)
    assert compiler.read_bytes()==replay.read_bytes()
    names=['prefix.gy','lib.gy','main.gy']
    (work/names[0]).write_bytes(b'// first')
    (work/names[1]).write_bytes(BOM+b'module lib; fn amount()->i64{return 42;}')
    final=work/names[2]
    body=b'import lib; fn main()->i64{return lib.amount();}'
    out=work/('program'+suffix)
    cache=work/'pages.gic'
    args=[compiler,'build-many','-o',out,*names,'--incremental',cache]
    for prefix,mode in [(BOM,'written'),(BOM,'hit'),(b'','written')]:
        final.write_bytes(prefix+body)
        reply=json.loads(invoke(args,work).stdout)
        assert reply['incremental']['cache']==mode,reply
        assert int(invoke([out],work).stdout)==42
        out.unlink()
    prior=cache.read_bytes()
    final.write_bytes(BOM+b'\xff')
    bad=json.loads(invoke(args,work,1).stdout)
    assert bad['code']=='S105' and bad['fileIndex']==len(names) and bad['offset']==len(BOM),bad
    assert not out.exists() and cache.read_bytes()==prior


def large(work,direct):
    copy_compiler(work)
    listing=work/'platform/sources.txt'
    original=listing.read_bytes()
    assert len(original.splitlines())<=direct
    # A real compiler must read a distinct final path beyond the direct
    # prefix and still find the five internal host inputs that follow it.
    (work/'src/blank_unit.gy').write_bytes(b'')
    tail=work/'src/final_unit.gy'
    with listing.open('ab') as f:
        if not original.endswith(b'\n'):
            f.write(b'\n')
        f.write(b'src/blank_unit.gy\n'*(direct-len(original.splitlines())))
        f.write(b'src/final_unit.gy\n')
    out=work/('full'+suffix)
    tail.write_bytes(BOM+b'\xff')
    bad=json.loads(invoke([cc,'rebuild','-o',out],work,1,timeout=600).stdout)
    assert not out.exists() and bad['code']=='S105' and bad['fileIndex']==direct+1,bad
    assert bad['offset']==len(BOM) and bad['column']==1,bad
    tail.write_bytes(BOM+b'// final')
    invoke([cc,'rebuild','-o',out],work,timeout=600)
    assert out.read_bytes()==cc.read_bytes()


if __name__=='__main__':
    if not __debug__:
        raise RuntimeError('verification requires assertions')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--large',action='store_true')
    args=parser.parse_args()
    arena=(root/'src/arena.gy').read_text('ascii')
    direct=int(re.search(r'^const N_UNITS = (\d+);$',arena,re.M)[1])
    with TemporaryDirectory() as tmp:
        small(Path(tmp)/'small',direct)
        if args.large:
            large(Path(tmp)/'large',direct)
    print(json.dumps(dict(host=host,smallPrefix=True,manifestFiles=direct+1 if args.large else None)))
