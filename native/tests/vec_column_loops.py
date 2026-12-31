"""Independent-column reductions, residual columns, ordered faults and ABI homes."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from vec_numeric_loops import MAX, MIN, Suite, TARGETS, bits, host, invoke, root, suffix, word


def module(kind, reverse=False, alias='', prefix='', suffix_code=''):
    zero, expr, value = ('0.0', 'to_f64(v)/19.0', 'f64_bits(z[i])') if kind == 'f64' else (
        '0', 'v*4294967297', 'z[i]')
    rows = 33049 if alias == 'y' else 41
    x = 'z' if alias == 'x' else 'x'
    y = 'z' if alias == 'y' else 'y'
    product = f'{x}[2+t]*{y}[t*pitch+j]'
    if reverse:
        product = f'{y}[j+pitch*t]*{x}[t+2]'
    return f"""fn sample(v:i64)->{kind} {{ return {expr}; }}
fn calc(x:vec[{kind}], y:vec[{kind}], z:mut vec[{kind}], lo:i64, hi:i64, depth:i64, pitch:i64)->unit {{
    {prefix}
    for j in lo..hi {{
        var acc={zero};
        for t in 0..depth {{ acc=acc+{product}; }}
        z[j+1]=acc;
    }}
    {suffix_code}
}}
fn main(lo:i64,hi:i64,depth:i64,pitch:i64)->unit {{
    vec x:{kind}; vec y:{kind}; vec z:{kind};
    for i in 0..41 {{ vec_push(x,sample((i*11+3)%23-11)); }}
    for i in 0..33049 {{ vec_push(y,sample((i*7+9)%23-11)); }}
    for i in 0..{rows} {{ vec_push(z,sample((i*5+1)%23-11)); }}
    calc(x,y,z,lo,hi,depth,pitch);
    for i in 0..41 {{ print({value}); }}
}}"""


def reference(kind, alias, lo, hi, depth, pitch):
    def sample(i, a, b):
        v = (i*a+b) % 23-11
        return v/19.0 if kind == 'f64' else v*4294967297

    z = [sample(i, 5, 1) for i in range(41)]
    for j in range(lo, hi):
        total = 0.0 if kind == 'f64' else 0
        for t in range(depth):
            ix, iy = t+2, word(t*pitch+j)
            if ix >= 41 or not 0 <= iy < 33049:
                return None
            x = z[ix] if alias == 'x' else sample(ix, 11, 3)
            y = sample(iy, 7, 9)
            if alias == 'y':
                y = z[iy] if iy < 41 else sample(iy, 5, 1)
            total += x*y
            if kind == 'i64':
                total = word(total)
        if not 0 <= word(j+1) < 41:
            return None
        z[j+1] = total
    return [bits(v) for v in z] if kind == 'f64' else z


def cases():
    for depth in (0, 1, 3, 31, 32, 33, 39, 40):
        for width in (0, 1, 7, 8, 9, 15, 16, 17, 31, 32):
            yield 3, 3+width, depth, 512
    for pitch in (-9, 0, 1, 7, 8, 9, 63, 255, 256, 257, 511, 513, 768, 1024, 1025):
        yield 0, 21, 33, pitch
    # Multiplication may overflow in the proof, including cancellation
    # in the last address. Test both end failures and tails after a prefix.
    for pitch in (MIN, MAX, MAX//2+1, 1 << 61):
        for depth in (1, 2, 5):
            yield 0, 13, depth, pitch
    yield from [(0, 9, 2, 33041), (0, 8, 2, 33041), (0, 16, 2, 33041),
                (0, 41, 2, 8), (0, 41, 41, 8), (0, 48, 41, 33049),
                (0, 12, -4, MIN), (3, 2, MAX, MAX), (-1, 18, 1, 8),
                (MIN, MIN, MAX, MAX), (MAX-9, MAX, 1, 8), (0, MAX, 1, 8)]


def machine(tests, name, kind, active=True):
    for target in TARGETS:
        program = tests.work/(name+'-candidate-'+target+suffix)
        src = tests.work/(name+'.gy')
        info = json.loads(invoke([tests.compilers['candidate'], 'inspect', src, '--symbols',
                                  '--target', target], tests.work).stdout)
        calc = next(f['machine'] for f in info['functions'] if f['name'] == 'calc')
        span = calc['body']
        body = program.read_bytes()[span['start']:span['end']]
        # Both backward unsigned comparisons are in the validated prefix.
        back = []
        for i in range(len(body)-5):
            if body[i:i+2] == b'\x0f\x82':
                end = i+6
                first = end+int.from_bytes(body[i+2:end], 'little', signed=True)
                if 0 <= first < i:
                    back.append(body[first:end])
        if not active:
            assert not back, (name, target)
            continue
        assert len(back) == 2 and back[0] in back[1], (name, target, list(map(len, back)))
        loop = back[0]
        assert calc['ir']['scheduledLoops'] == 2 and calc['ir']['flags'] & 8
        if kind == 'f64':
            assert calc['ir']['flags'] & 4
            assert loop.count(b'\x66\x0f\x59') == loop.count(b'\x66\x0f\x58') == 4
            assert b'\xf2\x0f\x59' in body and b'\xf2\x0f\x58' in body
        else:
            assert loop.count(b'\x49\x0f\xaf\xc2') == 8


def suite(work, baseline, previous):
    tests = Suite(work, baseline)
    if previous:
        tests.compilers['previous'] = previous.resolve()
    for kind in ('f64', 'i64'):
        for reverse in (False, True):
            name = kind+str(int(reverse))
            text = module(kind, reverse)
            tests.module(name, text)
            machine(tests, name, kind)
            for args in cases():
                tests.compare(args, reference(kind, '', *args))
        # A writer sharing x or y can change a later column's input.
        for alias in ('x', 'y'):
            name = kind+alias
            tests.module(name, module(kind, alias=alias))
            machine(tests, name, kind)
            for pitch in (8, 17, 256, 512):
                for args in ((0, 9, 19, pitch), (1, 26, 33, pitch), (0, 32, 38, pitch)):
                    tests.compare(args, reference(kind, alias, *args))
        # Reuse the same registers and stack slots after the prefix.
        extra = ' '.join(f'let r{i}=pitch+{i};' for i in range(12))
        observe = ' '.join(f'print(r{i});' for i in range(12))
        name = kind+'homes'
        tests.module(name, module(kind, prefix=extra, suffix_code=observe))
        machine(tests, name, kind)
        for args in ((0, 8, 3, 11), (1, 34, 38, 513), (3, 3, 33, -1)):
            tests.compare(args, [args[3]+i for i in range(12)]+reference(kind, '', *args))
        # An extra effect, an observable loop counter, or a decision
        # inside the inner loop must leave all columns in source order.
        text = module(kind)
        for j, edit in enumerate((text.replace('acc=acc+', 'z[j]=acc; acc=acc+'),
                                  text.replace('acc=acc+', 'if t==4 { break; } acc=acc+'),
                                  text.replace('z[j+1]=acc;', 'z[j+1]=acc; print(j);'),
                                  text.replace('0..depth', '1..depth'),
                                  text.replace('j+1]=acc;', 'j+j]=acc;'))):
            name = kind+'effect'+str(j)
            tests.module(name, edit)
            machine(tests, name, kind, False)
            tests.compare((0, 16, 31, 512), 'differential')
        tests.reject(text.replace('z:mut vec', 'z:vec'))
    return dict(host=host, profiles=list(tests.compilers), **tests.counts)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', type=Path)
    parser.add_argument('--previous', type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(dir=root/'build') as tmp:
        print(json.dumps(suite(Path(tmp), args.baseline, args.previous)))
