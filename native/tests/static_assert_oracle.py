"""Independent word, layout and source-coordinate checks for static_assert."""
import ctypes
from itertools import product
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix


def layouts():
    # Let the host ABI supply padding, offsets and alignment independently.
    kinds = dict(u8=ctypes.c_uint8, u16=ctypes.c_uint16, u32=ctypes.c_uint32, i64=ctypes.c_int64)
    declarations, checks = [], []
    for i, types in enumerate(product(kinds, repeat=3)):
        name = f'Item{i}'
        spec = [(f'f{j}', kinds[t]) for j, t in enumerate(types)]
        native = type(name, (ctypes.Structure,), {'_fields_': spec})
        declarations.append('struct '+name+' @layout {'+','.join(f'f{j}:{t}' for j,t in enumerate(types))+'}')
        checks.extend([f'sizeof({name}) == {ctypes.sizeof(native)}',
                       f'alignof({name}) == {ctypes.alignment(native)}'])
        checks.extend(f'offsetof({name},{field}) == {getattr(native,field).offset}' for field,_ in spec)
    return declarations, checks


def word_cases():
    top = 1 << 63
    def signed(n):
        return (n+top) % (2*top) - top

    for x, y in product((-top, -65, -1, 0, 1, 65, top-1), (-65, -1, 1, 64, 65)):
        q = (abs(x)//abs(y)) * (-1 if (x < 0) != (y < 0) else 1)
        for op, result in [('+', x+y), ('-', x-y), ('*', x*y), ('/', q), ('%', x-q*y),
                           ('<<', x << (y & 63)), ('>>', x >> (y & 63)),
                           ('>>>', (x % (2*top)) >> (y & 63))]:
            yield f'({x} {op} {y}) == {signed(result)}'


def test(work):
    accepted = rejected = 0

    def command(*args, error=None):
        nonlocal accepted, rejected
        info = json.loads(invoke([cc, 'dev', *args], work, int(error is not None)).stdout)
        assert info['ok'] is (error is None), info
        if error:
            assert info['code'] == error, info
            rejected += 1
        else:
            accepted += 1
        return info

    unit = work/'source.gy'
    blocked = work/('blocked'+suffix)
    entry = 'fn main()->unit{}'
    declarations, facts = layouts()
    words = list(word_cases())
    more = ["'가' == 44032", 'sizeof(Wide) == 9223372036854775807',
            'offsetof(Wide,last) == 9223372036854775806', 'sizeof(Wide)+1 == -9223372036854775808']
    wide = 'struct Wide @layout {last:u8 @offset(9223372036854775806)}'
    body = '\n'.join(declarations+[wide, entry])
    # Forward references, then individual wrong expectations at each kind of site.
    checks = ''.join(f'static_assert({expr});\n' for expr in facts+words+more)
    unit.write_bytes((checks+body).encode())
    command('check', unit, '--json')
    command('build', unit, '-o', work/('valid'+suffix))
    for expr in [*facts[-5:], *words[:8], *more]:
        bad = expr.replace(' == ', ' != ')
        unit.write_bytes((f'static_assert({bad});'+body).encode())
        info = command('build', unit, '-o', blocked, error='S380')
        span = info['span']
        assert unit.read_bytes()[span['start']:span['end']] == bad.encode() and not blocked.exists(), info

    # An equal-length edit to a later declaration preserves aggregate size
    # and alignment but changes the offset of qty. The assertion is unchanged.
    rules, types = work/'rules.gy', work/'data.gy'
    cache = work/'data.gic'
    source = 'struct Item @layout {tag:u8,qty:u16,last:i64}'
    before = 'static_assert(sizeof(Item)==16 && alignof(Item)==8);\r\n// 결 🌱\r\nstatic_assert('.encode()
    assertion = b'offsetof(Item,qty)==2'
    a, b = len(before), len(before)+len(assertion)
    prefix = b'\xef\xbb\xbf'+f'//%gy1 1\r\n//% {a} {b} 7 10 45\r\n'.encode()
    rules.write_bytes(prefix+before+assertion+b');')
    unit.write_bytes(b'fn main()->i64{return offsetof(Item,qty);}')
    types.write_bytes(source.encode())
    inputs = (unit, rules, types)
    def cached(dest, error=None):
        return command('build-many', '-o', dest, *inputs, '--incremental', cache, error=error)

    cold, warm, restored = [work/(name+suffix) for name in ('cold','warm','restored')]
    assert cached(cold)['incremental']['cache'] == 'written'
    assert cached(warm)['incremental']['cache'] == 'hit'
    published = cache.read_bytes()
    types.write_bytes(source.replace('u16', 'u32').encode())
    info = command('check-many', *inputs, '--json', error='S380')
    assert info['fileIndex'] == 2 and info['span'] == dict(start=len(prefix)+a, end=len(prefix)+b), info
    assert info['origin'] == dict(file=7, start=10, end=45), info
    assert cached(blocked, 'S380') == info
    assert not blocked.exists() and cache.read_bytes() == published
    types.write_bytes(source.encode())
    assert cached(restored)['incremental']['cache'] == 'hit'
    assert cold.read_bytes() == warm.read_bytes() == restored.read_bytes()
    assert invoke([restored], work).stdout.strip() == b'2'

    # Missing operands require an expression. Actual unsupported operands
    # retain the separate purity diagnostic, even behind a short circuit.
    for expr in ('', '1 > ', 'true && ', 'true || (1 + )', '!', '1 + * 2'):
        unit.write_bytes((f'static_assert({expr});'+entry).encode())
        info = command('check', unit, '--json', error='S204')
        assert command('build', unit, '-o', blocked, error='S204') == info and not blocked.exists()
    for expr in ('true || [1,2] == 1', 'true || 1.25 == 1', 'true || "a" == "a"'):
        unit.write_bytes((f'static_assert({expr});'+entry).encode())
        command('build', unit, '-o', blocked, error='S381')
        assert not blocked.exists()

    # A lone integer or name on the right needs no nested expression.
    # Check both sides of the same limit as a hosted assert, including
    # a higher-precedence RHS and a real call-like layout query.
    base = 'struct Pair @layout {a:u8,b:u32} const SIZE=sizeof(Pair);'
    for condition, limit in [('sizeof(Pair) == 8', 64), ('8 == SIZE', 64),
                             ('SIZE * 2 == 16', 64), ('8 == 7 + 1', 63),
                             ('8 == sizeof(Pair)', 63), ('true || false', 63)]:
        for depth, error in [(limit, None), (limit+1, 'S402')]:
            expr = '('*depth + condition + ')'*depth
            for text in (f'fn main()->unit{{assert({expr});}}', f'static_assert({expr});'+entry):
                unit.write_bytes((base+text).encode())
                command('check', unit, '--json', error=error)
                if error:
                    command('build', unit, '-o', blocked, error=error)
                    assert not blocked.exists()
    # At the maximum depth, a false comparison must still be evaluated.
    expr = '('*64 + 'sizeof(Pair) == 7' + ')'*64
    unit.write_bytes((base+'static_assert('+expr+');'+entry).encode())
    info = command('build', unit, '-o', blocked, error='S380')
    span = info['span']
    assert unit.read_bytes()[span['start']:span['end']] == expr.encode() and not blocked.exists()
    return dict(host=host, passed=accepted+rejected, accepted=accepted, rejected=rejected,
                layoutFacts=len(facts), arithmeticFacts=len(words), boundaryFacts=len(more))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('verification requires assertions')
    with TemporaryDirectory(prefix='assert-oracle-', dir=root/'build') as folder:
        print(json.dumps(test(Path(folder))))
