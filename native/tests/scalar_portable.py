"""Check independent portable replay, software execution and failed publication."""
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, win

DRIVER = [sys.executable, '-I', '-B', '-S', root/'bootstrap/portable_scalar.py']
LOW, HIGH = -(1 << 63), (1 << 63)-1
TARGETS = ('linux-x64', 'windows-x64')


def bits(w, x):
    return struct.unpack('<I' if w == 32 else '<q', struct.pack('<f' if w == 32 else '<d', x))[0]


def run(work):
    counts = Counter()
    checker = work/('verify.exe' if win else 'verify')
    invoke([cc, 'dev', 'build', root/'verify_scalar.gy', '-o', checker], work)
    driver = [*DRIVER, '--dev', '--checker', checker]
    unit = work/'unit.gy'

    def sample(src, dest, target=host):
        unit.write_bytes(src.encode())
        out = work/dest
        d = json.loads(invoke([*driver, unit, '--bundle', '-o', out, '--target', target], work).stdout)
        assert d['scope'] == 'portable-image' and d['ok'] and not d['objectCompared']
        assert d['planScope'] == 'portable-plan' and d['imageCompared'] and d['referenceCompared']
        assert d['freshBuild'] and not d['bundleCompared']
        assert json.loads((out/'replay.json').read_bytes())['scope'] == 'portable-plan'
        exe = out/('program.exe' if target == 'windows-x64' else 'program')
        assert exe.read_bytes().startswith(b'MZ' if target == 'windows-x64' else b'\x7fELF')
        counts['built'] += 1
        return out, exe

    def execute(exe, args, expected):
        actual = list(map(int, invoke([exe, *map(str, args)], work).stdout.split()))
        assert actual == expected, (args, expected, actual)
        counts['executed'] += 1

    def refuse(src, modes=('check', 'proof')):
        unit.write_bytes(src.encode())
        for mode in modes:
            opt = [] if mode == 'check' else ['-o', 'refused.out']
            data = json.loads(invoke([cc, 'dev', mode, 'unit.gy', *opt], work, 1).stdout)
            assert not data['ok'] and not (work/'refused.out').exists(), data
            counts['refused'] += 1

    def mutate(doc, path, value, source=None):
        data = deepcopy(doc)
        row = data
        for j in path[:-1]:
            row = row[j]
        row[path[-1]] = value
        (work/'changed.json').write_text(json.dumps(data), encoding='ascii')
        options = []
        if source is not None:
            unit.write_bytes(source.encode())
            options = ['--emit', 'unit.gy']
        p = invoke([checker, '--portable', 'changed.json', *options], work, 1)
        assert not json.loads(p.stdout)['ok']
        counts['replayRefused'] += 1

    def verify_images(out, exe, target):
        windows = target == 'windows-x64'
        original = exe.read_bytes()
        report = json.loads((out/'image.json').read_bytes())
        assert report['format'] == ('PE32+' if windows else 'ELF64')
        assert report['imageSha256'] == sha256(original).hexdigest()
        assert report['sourceSha256'] == sha256(unit.read_bytes()).hexdigest()
        assert report['planSha256'] == sha256((out/'plan.json').read_bytes()).hexdigest()
        assert len(report['wrappers']) == report['functions']
        assert report['arithmeticCompared']
        assert all(report['arithmetic'][k]>0 for k in ('functions','instructions','branches','calls','semanticProbes'))
        assert all(w['instructions'] and w['branches'] and w['calls'] and w['tableReferences']
                   for w in report['wrappers'])
        flags = [*driver, unit, '--target', target]
        image = [*flags, '--image', exe]
        bundle = [*flags, '--verify-bundle', out]
        for args in (image, bundle):
            verdict = json.loads(invoke(args, work).stdout)
            assert verdict['ok'] and verdict['freshBuild'] and verdict['bundleCompared'] == (args == bundle)
            assert verdict['imageSha256'] == report['imageSha256']
            counts['imageVerified'] += 1

        def reject(args):
            assert not json.loads(invoke(args, work, 1).stdout)['ok']
            counts['imageRefused'] += 1

        # The new driver always re-creates each sidecar, including the
        # authenticated source, emitted program and both distinct verdicts.
        for item in ('module.gy', 'plan.json', 'program.gy', 'replay.json', 'image.json', 'symbols.json'):
            path = out/item
            content = path.read_bytes()
            path.write_bytes(content+b' ')
            reject(bundle)
            path.write_bytes(content)
        extra = out/'extra'
        extra.write_bytes(b'')
        reject(bundle)
        extra.unlink()
        snapshot = unit.read_bytes()
        unit.write_bytes(snapshot+b'\n// same semantics, different trusted source\n')
        reject(image)
        unit.write_bytes(snapshot)
        refused = work/('unpublished-'+target)
        reject([*flags, '--bundle', '-o', refused, '--max-bytes', str(len(original)-1)])
        assert not refused.exists()

        # Deliberately give the low-level checker identical poisoned images
        # and a matching digest. Its format, wrapper and VM checks must still
        # reject them, independently of the trusted rebuild in the driver.
        link = json.loads((out/'symbols.json').read_bytes())
        ref = work/'fresh.ref'
        copy = work/'copy.bin'
        symbols = work/'link.json'
        command = [checker, '--portable', f'{out.name}/plan.json', '--image', copy.name,
                   '--source', unit.name, '--symbols', symbols.name, '--reference', ref.name]

        def replay(data, code):
            ref.write_bytes(data)
            copy.write_bytes(data)
            symbols.write_text(json.dumps(dict(link, imageSha256=sha256(data).hexdigest())), 'ascii')
            result = json.loads(invoke(command, work, code).stdout)
            assert result['ok'] == (code == 0)
            if code:
                assert result['reason'] == 'image_mismatch', result
            counts['decoderRefused' if code else 'decoderVerified'] += 1
            return result

        replay(original, 0)
        # Each arithmetic unit is independently linked away from the caller.
        # Alter an instruction or operand in every unit in both candidate
        # and reference. Recompute the digest and leave all wrapper bytes intact.
        units = link['isolated']['functions'][1:]
        assert len(units) == report['arithmetic']['functions']
        linked = {f['name']: f for f in link['functions']}
        for unit_info in units:
            f = linked[unit_info['name']]
            changed = bytearray(original)
            changed[(f['start'] + f['end'])//2] ^= 1
            replay(changed, 1)
        # Give both links the same arithmetic error, as would happen if a
        # deterministic compiler bug encoded the wrong significand width.
        # The instruction correspondence still matches. Concrete semantic
        # replay must independently reject the common error.
        pristine = link['isolated']['image']
        for name in ('pm_exact','sf_fma'):
            for width in (23,52):
                detached = next(f for f in units if f['name']==name)
                first = linked[name]['start']
                literal = b'\x48\xb8' + struct.pack('<Q', width)
                at = original.index(literal, first, linked[name]['end']) + 2
                changed = bytearray(original)
                changed[at] ^= 1
                other_image = bytearray.fromhex(pristine)
                other_image[detached['start'] + at - first] ^= 1
                link['isolated']['image'] = other_image.hex()
                bad = replay(changed, 1)
                assert bad['message'].startswith('Decoded '), bad
                link['isolated']['image'] = pristine
        # Redirect a genuine call to a different helper with a valid
        # entry and corrupt a conditional branch displacement.
        caller = linked['sf_fma']
        expected = linked['sf_wide_product']
        other = linked['sf_wide_align']
        after = link['functions'][link['functions'].index(expected)-1]['end']
        lo, hi = caller['start'], caller['end']
        site = next(pos for pos in range(lo, hi-5) if original[pos] == 0xe8 and
                    after < pos+5+struct.unpack_from('<i',original,pos+1)[0] < expected['start'])
        changed = bytearray(original)
        disp = struct.unpack_from('<i', original, site+1)[0]
        struct.pack_into('<i', changed, site+1, disp+other['start']-expected['start'])
        replay(changed, 1)
        changed = bytearray(original)
        changed[original.index(b'\x0f\x84',lo,hi)+2] ^= 1
        replay(changed, 1)
        for bad in (command[:-2], [*command[:-1], copy.name], [*command, '--emit', unit.name]):
            assert json.loads(invoke(bad, work, 2).stdout)['reason'] == 'usage'
            counts['imageRefused'] += 1
        start = report['wrappers'][0]['start']
        end = report['wrappers'][0]['end']
        table = report['wrappers'][0]['tableOffset']
        assert original[end-5] == 0xe9
        opt = struct.unpack_from('<I', original, 60)[0]+24 if windows else None
        wrapper = report['wrappers'][0]
        row = json.loads((out/'plan.json').read_bytes())[1]
        # Mutate immediates in the actual range, dispatch and result loads.
        bound = original.index(b'\x49\xba'+struct.pack('<q', row[2][1]), start, end)+2
        tag = row[4][len(row[1])-1][0]
        dispatch = original.index(b'\x49\xba'+struct.pack('<q', tag)+b'\x4c\x39', start, end)+2
        result = original.rindex(b'\x48\xb8'+struct.pack('<q', row[5]), start, end)+2
        reference = original.rindex(b'\x48\x8d\x05', start, end)+3
        trailer = table+8+wrapper['vmInstructions']*32
        positions = [opt+16 if windows else 24, start, end-4, table, table+8, table+16,
                     trailer+16, bound, dispatch, result, reference]
        # Swap sin to cos without changing its wire dispatch. Also
        # perturb the helper target within its prologue, and break the FMA
        # precision argument while leaving its helper destination intact.
        tags = link['mathTags']
        kind = original.index(b'\x48\xb8'+struct.pack('<q', tags['PM_SIN']), dispatch, end)+2
        changed_kind = bytearray(original)
        struct.pack_into('<q', changed_kind, kind, tags['PM_COS'])
        replay(changed_kind, 1)
        math = next(f['start'] for f in link['functions'] if f['name']=='pm_exact')
        call = next(i+1 for i in range(kind, end) if original[i]==0xe8 and
                    start < i+5+struct.unpack_from('<i', original, i+1)[0] < math and
                    i+5+struct.unpack_from('<i', original, i+1)[0] > end)
        fma = row[4][-1][0]
        fused = original.index(b'\x49\xba'+struct.pack('<q', fma)+b'\x4c\x39', dispatch, end)
        precision = original.index(b'\x31\xc0', fused, end)+1
        positions.extend([call, precision])
        if windows:
            positions.append(opt+120)  # Import directory RVA.
        for pos in positions:
            bad = bytearray(original)
            bad[pos] ^= 1
            if pos == start:
                bad[pos] = 0xcc  # Replace the first instruction with int3.
            replay(bad, 1)
            exe.write_bytes(bad)
            reject(image)
        # The comparison covers non-wrapper code, file padding and length.
        helper = next(f['start'] for f in link['functions'] if f['name'] == 'pm_exact')
        changed = bytearray(original)
        changed[helper] ^= 1
        for payload in (changed, original[:-1], original+b'\0'):
            exe.write_bytes(payload)
            reject(bundle)
        exe.write_bytes(original)

    source = '// 결 수학\n' + (root/'examples/scalar_portable.gy').read_text('ascii')
    for target in TARGETS:
        out, exe = sample(source, target, target)
        verify_images(out, exe, target)
        plan = json.loads((out/'plan.json').read_bytes())
        for row in plan[1:]:
            segment = source.encode()[row[6]:row[7]]
            assert segment.startswith(b'@spec') and segment.endswith(b'}')
        if target == host:
            execute(exe, [], [4616621023413059847, 943614926])
        mutate(plan, (1,4,3,0), 89)  # sin -> cos
        mutate(plan, (1,4,5,1), 6)   # forward edge
        mutate(plan, (1,4,6,0), 77)  # non-pair
        mutate(plan, (1,4,7,0), 86)  # wrong FMA width
        mutate(plan, (1,5), 7)       # pair as root
        mutate(plan, (1,1), 'frrr')
        mutate(plan, (2,1), 'rf', source)
        mutate(plan, (2,2,1), 1, source)
        mutate(plan, (1,6), plan[1][6]+1, source)
        mutate(plan, (1,3), plan[1][3], source.replace('f64sin', 'f64cos'))
        p = invoke([checker, '--portable', 'plan.json', '--object', 'other'], out, 2)
        assert json.loads(p.stdout)['reason'] == 'usage'
        counts['replayRefused'] += 1

    # Exercise the integer and SSE dispatch families with both targets.
    ops = ('band','bor','bxor','add','sub','mul','min','max','shl','sar','shr')
    expressions = ('x&3','x|3','x^3','x+3','x-3','x*3','min(x,3)','max(x,3)',
                   'x<<3','x>>3','x>>>3')
    cases = [f'@spec {{range0:-2 8 proof:portable result:{op}(x0,3)}} '
             f'fn fn{op}(x:i64)->i64 {{return {expr};}}\n' for op, expr in zip(ops, expressions)]
    cases += [f'@spec {{range0:0 16 proof:portable result:f{w}{op}(x0,x0)}} '
              f'fn fn{op}{w}(x:f{w})->f{w} {{return x{sym}x;}}\n'
              for w in (32,64) for op,sym in zip(('add','sub','mul','div'),'+-*/')]
    for target in TARGETS:
        # Preserve CR-only and CRLF diagnostic coordinates in the isolated link.
        sample('// mixed newlines\r// span\r\n' + ''.join(cases)+'fn main()->i64 {return 0;}',
               'dispatch-'+target, target)

    # Validating ordinary helpers and main must not depend on how many
    # verified functions happen to be called by that particular main.
    exports = ''.join(f'@spec {{range0:0 31 proof:portable result:x0}}\n'
                      f'fn unused{i}(x:i64)->i64 {{return x;}}\n' for i in range(12))
    for target in TARGETS:
        out, exe = sample(exports+'fn main()->i64 {return 9;}', 'unused-'+target, target)
        assert len(json.loads((out/'plan.json').read_bytes())) == 13
        if target == host:
            execute(exe, [], [9])
        bad = exports.replace('return x;', 'return x+1;', 1)
        unit.write_text(bad+'fn main()->i64 {return 9;}', 'ascii')
        failed = json.loads(invoke([cc,'dev','proof',unit.name,'-o','bad.json','--target',target],work,1).stdout)
        assert failed['code']=='S350' and not (work/'bad.json').exists(), failed
        counts['refused'] += 1
    refuse(source, ('build', 'object', 'header'))
    refuse(source.replace('fn combine', '@machine_contract {target:x86_64 max_bytes:512}\nfn combine'))
    refuse(source.replace('return fma(sin', 'return fma(cos'))
    refuse(source.replace('result: f32exp(x0)', 'result: x0'))
    refuse(source.replace('proof: portable', 'proof: auto', 1))
    refuse(source.replace('proof: portable', 'proof: auto'))
    refuse(f'@spec {{range0:{LOW} {HIGH} proof:portable result:add(x0,1)}} fn plus(x:i64)->i64{{return x+1;}}')
    failed = work/'nothing'
    reply = invoke([*driver, unit, '-o', failed], work, 1)
    assert not json.loads(reply.stdout)['ok'] and not failed.exists()
    counts['refused'] += 1
    # A shift immediate must not leave an unreachable literal in the plan.
    rot = '''@spec {range0:0 0x7fff work:1 proof:portable result:bor(shl(x0,13),shr(x0,51))}
fn rotate(a:i64)->i64 {return (a<<13) | (a>>>51);}
fn main(n:i64)->i64 {return rotate(n);}'''
    _, exe = sample(rot, 'rotate')
    execute(exe, [32555], [32555 << 13])
    invoke([exe, '32768'], work, 2)
    counts['boundsTrap'] += 1
    for name, expect in [('mixed', [4613937819323203629, 8, 1]),
                         ('fused', [bits(64, -2.0**-54), bits(32, -2.0**-26)])]:
        src = (root/'examples'/('scalar_'+name+'.gy')).read_text('ascii')
        _, exe = sample(src.replace('result:', 'proof:portable result:'), name)
        execute(exe, [], expect)
    # Probe every unary operation through the generated executable.
    for width in [32, 64]:
        lo, hi = (0, (1 << 32)-1) if width == 32 else (LOW, HIGH)
        ty = f'f{width}'
        ops = ['sin','cos','exp','log']
        decl = ''.join(f'@spec {{range0:{lo} {hi} proof:portable result:{ty}{op}(x0)}}\n'
                       f'fn fn{i}(x:{ty})->{ty} {{return {op}(x);}}\n' for i, op in enumerate(ops))
        calls = ''.join(f'print({ty}_bits(fn{i}({ty}_from_bits(x))));' for i in range(4))
        _, exe = sample(decl+'fn main(x:i64)->unit {'+calls+'}', 'math-'+ty)
        sign = bits(width, -0.0)
        inf = bits(width, float('inf'))
        one = bits(width, 1.0)
        invalid = sign | inf | ((inf & -inf) >> 1)
        execute(exe, [sign], [sign, one, one, sign | inf])
        execute(exe, [inf], [invalid, invalid, inf, inf])
        execute(exe, [inf+17], [(invalid ^ sign) | 17]*4)
        execute(exe, [1], [1, one, one, bits(width, -103.27892990343184 if width == 32 else -744.4400719213812)])
        if width == 64:
            execute(exe, [inf-1], [4572370766535020183, -4616189728938546315, inf, bits(64, 709.782712893384)])
    # An i64-to-binary32 bit cast consumes only the low half, including
    # fast-return paths for tiny values and NaN quieting.
    ops = ('sin', 'cos', 'exp', 'log')
    decl = ''.join(f'@spec {{range0:{LOW} {HIGH} proof:portable result:f32{op}(x0)}}\n'
                   f'fn raw{i}(x:i64)->i64 {{return f32_bits({op}(f32_from_bits(x)));}}\n'
                   for i, op in enumerate(ops))
    calls = ''.join(f'print(raw{i}(x));' for i in range(len(ops)))
    _, exe = sample(decl+'fn main(x:i64)->unit {'+calls+'}', 'raw-word')
    for lo in (0, 1, 1<<31, (1<<31)+1, 0x7f800001, 0xffc00123):
        expected = list(map(int, invoke([exe, str(lo)], work).stdout.split()))
        assert len(expected) == len(ops) and all(0 <= n < 1<<32 for n in expected)
        if lo & 0x7fffffff <= 1:
            assert expected[0] == lo
        else:
            assert expected == [lo | (1<<22)]*len(ops)
        for hi in (1, 0x16d5a0c8, -1):
            execute(exe, [(hi<<32) | lo], expected)

    # Two operands are pending at every level of a right-nested FMA.
    # Compile both the actual recurrence and a one-iteration error.
    for width in (32, 64):
        ty = f'f{width}'
        one = bits(width, 1.0)
        for depth in (32, 33, 48, 49, 97):
            formula = 'x0'
            for _ in range(depth):
                formula = f'{ty}fma(x0,x0,{formula})'
            for mode in ('auto', 'exhaustive', 'portable'):
                for error in (0, 1):
                    src = (f'@spec {{ range0:{one} {one} proof:{mode} result:{formula} }}\n'
                           f'fn accumulate(x:{ty})->{ty} {{var y=x;for i in 0..{depth-error} '
                           '{y=fma(x,x,y);}return y;}\n')
                    unit.write_bytes(src.encode())
                    proof = work/'nested.json'
                    proof.unlink(missing_ok=True)
                    valid = not error
                    d = json.loads(invoke([cc, 'dev', 'proof', unit.name, '-o', proof.name],
                                          work, int(not valid)).stdout)
                    assert d['ok'] == valid and proof.exists() == valid, d
                    if valid:
                        opts = ['--portable'] if mode == 'portable' else []
                        assert json.loads(invoke([checker, *opts, proof.name], work).stdout)['ok']
                    elif mode == 'portable':
                        assert d['code'] == 'S350' and 'portable plan' in d['message'], d
                    else:
                        failure = d['contractFailure']
                        assert failure['reason'] == 'spec_mismatch'
                        assert failure['expected'] == bits(width, depth+1)
                        assert failure['actual'] == bits(width, depth)
                    counts['nestedFormula'] += 1
    return dict(ok=True, passed=sum(counts.values()), **counts)


if __name__ == '__main__':
    with TemporaryDirectory() as folder:
        print(json.dumps(run(Path(folder))))
