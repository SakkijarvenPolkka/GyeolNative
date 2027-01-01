"""Read PE overlays and separate archives through the actual Gyeol runtime."""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse, hashlib, json, os, random, struct, sys
sys.path[:0]=[str(Path(__file__).resolve().parent),str(Path(__file__).resolve().parents[1]/'bootstrap')]
from variants import cc, host, invoke, root
from resources import describe, pack


def check(folder,large,seed):
    rng=random.Random(seed)
    sources=[root/'stdlib/resources.gy',root/'examples/resource_read.gy']
    binary=folder/'reader.exe'
    elf=folder/'reader'
    for out,target in [(binary,'windows-x64'),(elf,'linux-x64')]:
        invoke([cc,'build-many',*sources,'--target',target,'-o',out],folder)
    exe=binary if sys.platform=='win32' else elf
    original=binary.read_bytes()
    report=dict(host=host,seed=seed,compiler=hashlib.sha256(cc.read_bytes()).hexdigest(),
                passed=0,selfRead=False,packages=[])
    def trial(obj,which,offset,size,expected,program=exe):
        ret=0 if expected is not None else 2
        run=invoke([program,obj.name,str(which),str(offset),str(size)],folder,ret)
        assert run.stdout==(expected or b''),(run.stdout[:40],expected)
        if ret: assert run.stderr.startswith(b'invalid resource range')
        report['passed']+=1
    files=[folder/str(i) for i in range(3)]
    prefix=rng.randbytes(rng.randrange(19,1024))
    final=rng.randbytes(rng.randrange(50,700))
    gap=(1<<32)+rng.randrange(1,65536) if large else rng.randrange(1024,8192)
    files[0].write_bytes(b'')
    files[2].write_bytes(final)
    with files[1].open('wb') as f:
        f.write(prefix)
        f.seek(gap)
        f.write(final)
    for pe,name in [(None,'library.gyd'),(binary,'app.exe')]:
        output=folder/name
        row=pack(output,files,pe)
        assert describe(output)==row
        assert row['imageBytes']==(len(original) if pe else 0)
        if pe:
            with output.open('rb') as f: assert f.read(len(original))==original
        if large: assert row['fileBytes']>1<<32
        report['packages'].append(row)
        trial(output,0,0,0,b'')
        trial(output,1,0,len(prefix),prefix)
        trial(output,1,gap-4,len(final)+4,b'\0'*4+final)
        trial(output,2,0,len(final),final)
        if pe and sys.platform=='win32' and not large:
            trial(output,2,0,len(final),final,output)
            report['selfRead']=True
        for args in [(3,0,0),(1,-1,1),(2,len(final),1),(2,1,(1<<63)-1),(0,0,1)]:
            trial(output,*args,None)
        try: pack(output,files,pe)
        except FileExistsError: report['passed']+=1
        else: raise AssertionError('overwrite')
        assert describe(output)==row
        if pe:
            try: pack(folder/'again.exe',files,output)
            except ValueError: report['passed']+=1
            else: raise AssertionError('nested overlay')
        with output.open('r+b') as f:
            f.seek(row['imageBytes']+24+16)
            f.write(struct.pack('<Q',(1<<64)-1))
        try: describe(output)
        except ValueError: report['passed']+=1
        else: raise AssertionError('invalid offset')
        trial(output,1,0,1,None)
        output.unlink()
    return report


if __name__=='__main__':
    args=argparse.ArgumentParser()
    args.add_argument('--large',action='store_true')
    args.add_argument('--seed',type=int,default=20270101)
    options=args.parse_args()
    if not __debug__: raise RuntimeError('enable assertions')
    with TemporaryDirectory(dir=root/'build') as folder:
        print(json.dumps(check(Path(folder),options.large,options.seed)))
