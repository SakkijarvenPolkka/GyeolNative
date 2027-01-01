"""Exercise joined source pages in the native compiler and independent builds.

A private rebuild varies the direct prefix. A second build ensures that
the genuine bootstrap source itself crosses many pages. The tests compare
ordinary output and diagnostics with a different layout for the same text.
"""
from hashlib import sha256
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import argparse, json, re, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, copy_compiler, host, invoke, suffix

BOM = b'\xef\xbb\xbf'


def check(work, seed):
    rng = Random(seed)
    copy_compiler(work)
    # Vary the joined input and artifact prefixes independently.
    # This private build also uses them for self-hosting.
    prefix = rng.randrange(1539, 4096)
    artifact_prefix = rng.randrange(2048, 8192)
    for name in ('linux', 'windows'):
        path = work/'host'/(name+'.gya')
        code = path.read_text('ascii')
        start = code.index('frame source-space ')
        stop = code.index('\nend 1', start)
        frame = code[start:stop]
        capacity = re.search(r'  imm rax (\d+)\n  st rax r14 8520144', frame)[1]
        assert prefix < int(capacity)
        frame = frame.replace('  imm rax '+capacity+'\n','  imm rax '+str(prefix)+'\n')
        width = int(re.search(r'  imm rdx (\d+)\n  sub rdx rbx\n  jmp source-span', code)[1])
        code = code[:start]+frame+code[stop:]
        old = re.search(r'frame artifact-slice .*?\n  imm rdx (\d+)', code)[1]
        start = code.index('frame artifact-slice ')
        stop = code.index('\nend 1', start)
        code = code[:start]+code[start:stop].replace(old,str(artifact_prefix))+code[stop:]
        for service in ('output_at','write_word'):
            start = code.index('frame fn:'+service+' ')
            stop = code.index('\nend 1', start)
            guard = '  cmpi rcx '+str(int(old)-4)+'\n'
            assert code[start:stop].count(guard) == 1
            frame = code[start:stop].replace(guard,'  cmpi rcx '+str(artifact_prefix-4)+'\n')
            code = code[:start]+frame+code[stop:]
        path.write_bytes(code.encode('ascii'))
    probe, replay = [work/(name+suffix) for name in ('paged', 'replay')]
    for src, dst in ((cc, probe), (probe, replay)):
        invoke([src,'rebuild','-o',dst],work,timeout=240)
    assert probe.read_bytes() == replay.read_bytes()
    left, right = [work/n for n in ('left.gy','right.gy')]
    cache = work/'cache.gic'
    out = work/('run'+suffix)
    files = [left.name, right.name]
    counts = dict(self=1, diagnostics=0, inspection=0, executions=0, hits=0, changed=0)

    def compile(tool, value, cached=None, parallel=False):
        parallel = ['--jobs','3'] if parallel else []
        args = [tool, 'build-many', *parallel, '-o', out.name, *files]
        if cached:
            args.extend(['--incremental', cache.name])
        reply = json.loads(invoke(args,work).stdout)
        if cached:
            assert reply['incremental']['cache'] == cached, reply
        data = out.read_bytes()
        assert int(invoke([out,'7'],work).stdout) == value
        out.unlink()
        counts['executions'] += 1
        return data

    for edge in (prefix,width,2*width):
        for cut in (1,2):
            # The first or second continuation byte sits in another
            # page. Force the shifted body to cross a further page.
            left.write_bytes(b' '*(edge-cut-1))
            body = b'fn main(x:i64)->i64{return helper(x)+1;}\n'
            name = b'helper'
            tail = b'fn '+name+b'(x:i64)->i64{return 3*x;}'
            pad = width-(len(body)+len(b'fn ')) + cut - 3
            if edge == prefix:
                pad -= prefix
            joined = BOM+body+b' '*pad+tail
            right.write_bytes(joined)
            original = compile(cc,22)
            if cache.exists():
                cache.unlink()
            assert compile(probe,22,'written',True) == original
            assert compile(probe,22,'hit',True) == original
            counts['hits'] += 1
            inspect = ['inspect', *files, '--symbols', '--json']
            views = [json.loads(invoke([tool, *inspect],work).stdout) for tool in (cc, probe)]
            assert views[0] == views[1] and name.decode() in json.dumps(views[1])
            counts['inspection'] += 1
            right.write_bytes(joined.replace(b'3*x', b'5*x'))
            changed = compile(probe,36,'written',True)
            assert changed != original and compile(cc,36) == changed
            counts['changed'] += 1
            previous = sha256(cache.read_bytes()).digest()
            bad = body.replace(b'helper(x)+1', b'helper(true)')
            wrong = BOM+bad+b' '*(pad+len(body)-len(bad))+tail
            right.write_bytes(wrong)
            results=[]
            for tool in (cc,probe):
                cmd=[tool,'build-many','-o',out.name,*files,'--incremental',cache.name]
                results.append(json.loads(invoke(cmd,work,1).stdout))
                assert not out.exists() and sha256(cache.read_bytes()).digest()==previous
            assert results[0]==results[1] and results[1]['fileIndex']==2, results
            counts['diagnostics'] += 1
    # A real GIB1LINK declaration is copied verbatim, exercising
    # unaligned four-byte patches across both kinds of boundary.
    records = b'fn 0 i64\nbb 0 1 1 i64\ncall i64 2 helper 1 1\nret i64 2\nend\n'
    declaration = b'@spec {range0:-8 7 result:add(x0,1)}\nfn helper(x:i64)->i64{return x+1;}\n'
    gir = work/'linked.gir'
    gir.write_bytes(b'gir1\nlink '+str(len(records)).encode()+b'\n'+records+
                    b' '*(2*width+rng.randrange(width))+declaration)
    binaries = []
    for i, tool in enumerate((cc,probe)):
        packed = work/f'linked{i}.gib'
        dumped = work/f'dumped{i}.gir'
        invoke([tool, 'ir-pack', gir, '-o', packed],work)
        invoke([tool, 'ir-dump', packed, '-o', dumped],work)
        assert dumped.read_bytes() == gir.read_bytes()
        binaries.append(packed.read_bytes())
    assert binaries[0] == binaries[1]
    counts['artifacts'] = 3
    return dict(host=host,seed=seed,prefix=prefix,artifactPrefix=artifact_prefix,
                pageBytes=width,passed=sum(counts.values()),**counts)


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('run with assertions')
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--seed',type=int,default=20270101)
    with TemporaryDirectory() as directory:
        print(json.dumps(check(Path(directory),cli.parse_args().seed)))
