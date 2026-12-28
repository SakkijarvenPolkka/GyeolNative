"""Public build and build-many differential tests for opt-in snapshots.

Run the random edit, concurrent writer and self-host audits separately with
incremental_g03_audit.py so each has its own journal and resource slot.
"""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
import incremental_g03_audit as differential
import incremental_graph_g03 as graph
from variants import cc


def compact(a):
    # Compact-only resolution must save a new measured span on every edit.
    a.group('compact')
    body = ('fn clamp(x:i64)->i64{if x<0{return -x;}if x==0{return 5;}'
            'if x>100{return 100;}return x;}')
    for i, (arg, answer) in enumerate(((12,12), (-12,12), (156,100), (0,5))):
        program = body+'fn main()->i64{return clamp('+str(arg)+');}'
        a.trial('compact '+str(arg), program, answer,
                dirty=['main'] if i else ['main','clamp'], scalar=['clamp'] if i else [])
    a.trial('changed clamp', program.replace('0{return 5','0{return 6'), 6,
            dirty=['main','clamp'])

    a.group('homes')
    program = ('fn first(x:i64,y:i64,z:i64,q:i64,n:i64,v:i64,u:i64,w:i64,r:i64)->i64'
               '{return x+y+z+q+n+v+u+w+r;}fn other(n:i64)->i64{return n+1;}'
               'fn main()->i64{return first(1,2,3,4,5,6,7,8,9)+other(2);}')
    a.trial('nine formals', program, 48, dirty=['first','main','other'])
    a.trial('nine formals after edit', program.replace('n+1','n-1'), 46,
            dirty=['main','other'], scalar=['first'])

    a.group('discard')
    program = ('fn later(x:i64)->i64{_ = 1+2;return x+3;}'
               'fn main()->i64{var z=later(5);z=z*2;return z;}')
    a.trial('discard', program, 16, dirty=['main','later'])
    a.trial('discard after edit', program.replace('later(5)','later(9)'), 24,
            dirty=['main'])


def path_cases(a):
    # A command or target name is an ordinary basename in a private folder.
    program = ('fn main()->i64{return mix(3);}'
               'fn mix(x:i64)->i64{var v=x;v=v+1;v=v*2;return v;}')
    for group, filename in (('verb','build'), ('target',graph.HOST), ('multi','build-many')):
        a.group(group)
        a.cache = a.cwd/filename
        src = program if group!='multi' else {'one.gy':program,'two.gy':'fn other()->i64{return 42;}'}
        dirty = ['main','mix'] if group!='multi' else ['main','mix','other']
        a.trial(group, src, 8, dirty=dirty)
        a.trial(group+' warm', src, 8, hit=True)
    a.group('relative-plan')
    a.trial('two plans',program,8,dirty=['main','mix'])
    # The earlier edit changes the absolute hash bucket order of the two
    # assignments. Both plans still refer to the same relative sites.
    a.trial('shift',program.replace('mix(3)','mix(3+1)'),10,
            dirty=['main'],scalar=['mix'])


def long_names(compiler, folder):
    folder.mkdir()
    src = 'p.gy'
    (folder/src).write_text('fn main()->i64{return 42;}','ascii')
    width = min(244,249-len(str(folder))) if differential.WIN else 244
    assert width>len(graph.SUFFIX)+1
    name = lambda char: char*(width-len(graph.SUFFIX))+graph.SUFFIX
    reference = name('a')
    p = differential.call([compiler,'build',src,'-o',reference],folder)
    assert not p.returncode and not p.stderr and json.loads(p.stdout)['ok'],p
    image = (folder/reference).read_bytes()
    # Long paths apply independently to both publications.
    for dest,cache in ((name('b'),'short.gic'), ('short'+graph.SUFFIX,'c'*width)):
        p = differential.call([compiler,'build',src,'-o',dest,'--incremental',cache],folder)
        assert not p.returncode and not p.stderr and json.loads(p.stdout)['ok'],p
        assert json.loads(p.stdout)['incremental']['cache']=='written'
        assert (folder/cache).stat().st_size > 0 and (folder/dest).read_bytes()==image
        differential.check_program(folder/dest,folder,(),42,False)
    return 2


def other_images(compiler, folder):
    # These formats can reuse an entire snapshot. A source edit always
    # follows the format's normal compiler and linker.
    folder.mkdir()
    project = (folder/'current.gic').name
    count = 0
    for target,ext in (('bare-x64','.bin'),('bare-arm64','.bin'),('bare-rv64','.bin'),
                       ('uefi-x64','.efi'), (graph.HOST,graph.SUFFIX)):
        is_ir = target==graph.HOST
        if is_ir:
            src = 'app.gir'
            old = (Path(__file__).resolve().parents[1]/'examples'/'ir-sum.gir').read_bytes()
            new = old.replace(b'add i64 7 5 4',b'sub i64 7 5 4')
        else:
            src = 'app.gy'
            old = b'fn main(a:i64,b:i64)->i64{return a+b;}'
            new = old.replace(b'a+b',b'a-b')
        assert new != old
        original = None
        for step,source in enumerate((old, old, new)):
            count += 1
            (folder/src).write_bytes(source)
            outputs = []
            for inc in (False, True):
                dest = str(count)+('-cached' if inc else '-full')+ext
                cmd = [compiler,'build',src,'-o',dest,'--target',target]
                if inc:
                    cmd += ['--incremental',project]
                p = differential.call(cmd,folder)
                assert not p.returncode and not p.stderr, (cmd,p)
                reply = json.loads(p.stdout)
                assert reply['ok']
                if inc:
                    status = reply['incremental']
                    assert status['cache']==('hit' if step==1 else 'written'),(target,reply)
                    assert not status['reusedBodies'] and not status['reusedProofs']
                outputs.append((folder/dest).read_bytes())
                if is_ir:
                    differential.check_program(folder/dest,folder,(10,),-45 if step==2 else 45,False)
            assert outputs[0] and outputs[0]==outputs[1], (target,step)
            if step==0:
                original = outputs[0]
            else:
                assert (outputs[0]==original)==(step==1)
    return count


def linux_snapshot_limits(compiler, folder):
    # An optional, private snapshot is usually larger than a small ELF.
    # Limit only each compiler child. Preserve the caller and the hard limit.
    import resource
    import subprocess

    folder.mkdir()
    source = folder/'program.gy'
    source.write_bytes(b'fn main()->i64{return 42;}')
    def build(label, cache=None, size=None):
        output = folder/label
        cmd = [compiler,'build',source.name,'-o',label]
        if cache:
            cmd += ['--incremental',cache.name]
        if size is None:
            proc = differential.call(cmd,folder)
        else:
            def restrict():
                soft, hard = resource.getrlimit(resource.RLIMIT_FSIZE)
                if soft == resource.RLIM_INFINITY or size < soft:
                    resource.setrlimit(resource.RLIMIT_FSIZE,(size,hard))
            proc = subprocess.run(cmd,cwd=folder,env=differential.ENV,input=b'',
                                  capture_output=True,timeout=differential.TIMEOUT,preexec_fn=restrict)
        assert proc.returncode==0 and not proc.stderr, (label,proc)
        reply = json.loads(proc.stdout)
        assert reply['ok'] and output.is_file()
        return output.read_bytes(), reply.get('incremental',{}).get('cache')

    image, mode = build('reference')
    assert mode is None
    baseline = folder/'reference.gic'
    assert build('populate',baseline)==(image,'written')
    snapshot = baseline.read_bytes()
    assert len(snapshot)>len(image)+1
    source.write_bytes(b'fn main()->i64{return 41;}')
    old = folder/'prior.gic'
    previous, mode = build('before',old)
    assert mode=='written' and previous!=image
    source.write_bytes(b'fn main()->i64{return 42;}')
    count = 0
    for replace in (False,True):
        for adjustment in (-1,0,1):
            label = 'bounded-'+str(count)
            cache = folder/(label+'.gic')
            if replace:
                differential.write(cache,old.read_bytes())
            before = set(folder.iterdir())
            limit = len(snapshot)+adjustment
            expected = 'bypass' if limit<len(snapshot) else 'written'
            assert build(label,cache,limit)==(image,expected)
            if expected=='written':
                assert cache.read_bytes()==snapshot
                before.add(cache)
            elif replace:
                assert cache.read_bytes()==old.read_bytes()
            else:
                assert not cache.exists()
            assert set(folder.iterdir())==before|{folder/label}
            differential.check_program(folder/label,folder,(),42,False)
            count += 1
    return count


def verify(compiler, folder):
    counts = {'longNames':long_names(compiler, folder/'long-names')}
    counts['otherImages'] = other_images(compiler,folder/'images')
    if sys.platform=='linux':
        counts['linuxSnapshotLimits'] = linux_snapshot_limits(compiler,folder/'snapshot-limits')
    for run in (differential.core, differential.faults):
        a = differential.Audit(compiler, folder/run.__name__)
        run(a)
        assert not a.skips, a.skips
        counts[run.__name__] = a.count
    g = graph.Audit(compiler, folder)
    for name, run in [*graph.SUITES.items(), ('compact',compact), ('paths',path_cases)]:
        initial = g.passed
        run(g)
        assert g.passed > initial and g.passed == g.n
        counts[name] = g.passed - initial
    return dict(passed=sum(counts.values()), pairs=counts)


def main():
    if not __debug__:
        raise SystemExit('Run without -O. Assertions are required.')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--out', type=Path, help='new directory for persistent logs')
    args = parser.parse_args()
    exe = args.compiler.resolve(strict=True)
    if args.out:
        folder = args.out.resolve()
        folder.mkdir()
        row = verify(exe, folder)
        (folder/'summary.json').write_text(json.dumps(row)+'\n', encoding='utf8')
    else:
        with TemporaryDirectory(prefix='g03-incremental-', dir=exe.parent) as temp:
            row = verify(exe, Path(temp))
    print(json.dumps(row, sort_keys=True))


if __name__ == '__main__':
    main()
