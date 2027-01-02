"""Layout reads at nested view boundaries, plus diagnostics checked by substitution."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import ModuleBuilder, cc, host, invoke, root, suffix

checks = 0


def check(ok, details):
    global checks
    if not ok:
        raise AssertionError(details)
    checks += 1


def nested_views():
    # The three fields have a deliberate gap and the last byte needs tail
    # padding for widths > 1. Neither the offsets nor the expected values
    # come from the compiler or a second C layout implementation.
    data = bytes(128 + (i * 71) % 128 for i in range(80))
    accepted, rejected = 0, 0
    for width, ty in ((1, 'u8'), (2, 'u16'), (4, 'u32'), (8, 'i64')):
        size, offset = 5 * width, 3 * width
        body = f"""// 결 🌱
struct Sample @layout({size},{width}) {{ head:u8, value:{ty} @offset({offset}), tail:u8 }}
fn read(parent:[]u8,start:i64,n:i64)->i64 {{
    return layout(Sample,byte_slice(parent,start,start+n)).value;
}}
fn main(outer:i64,start:i64,n:i64)->i64 {{
    let b=stdin_bytes();
    return read(byte_slice(b,outer,array_len(b)),start,n);
}}
""".replace('\n', '\r\n')
        # Map only the projection. A failure in byte_slice is a different site.
        at = body.encode().index(b'layout(Sample,')
        src = f'\ufeff//%gy1 1\r\n//% {at} {at+6} 11 701 709\r\n'+body
        build(src, 'check')
        exe = build(src)
        for outer in range(width):
            for start in range(width):
                for n in (size-1, size, size+1):
                    args = [exe, str(outer), str(start), str(n)]
                    base = outer+start
                    if n < size or base % width:
                        proc = invoke(args, work, 2, raw=data)
                        check(not proc.stdout and proc.stderr.startswith(b'R007 1011:701:709 '),
                              (args, proc))
                        rejected += 1
                    else:
                        at = base+offset
                        want = int.from_bytes(data[at:at+width], 'little', signed=ty == 'i64')
                        proc = invoke(args, work, raw=data)
                        check(proc.stdout.splitlines() == [str(want).encode()], (args, want, proc))
                        accepted += 1
    return accepted, rejected


def reads_after_calls():
    # Keep both siblings and their backing allocation live across successive
    # temporary views and a call that changes the same field.
    src = """struct Pair @layout(4,2) {tag:u8,count:u16}
fn adjust(data:[]mut u8)->i64 {data[2]=data[2]+1;return 3;}
fn combine(a:i64,b:i64,c:i64)->i64 {return a*7+b+c*17;}
fn main()->i64 {
    let root=bytes(8);
    let left=byte_slice(root,4,8);
    let right:[]u8=byte_slice(root,2,8);
    left[3]=254;
    var total=0;
    for i in 0..64 {
        left[2]=i;
        total=total+combine(layout(Pair,byte_slice(right,2,6)).count,
                            adjust(left),layout(Pair,left).count);
        _=layout(Pair,byte_slice(bytes(32),4,8)).tag;
    }
    return total;
}"""
    expected = sum((0xfe00+i)*7+3+(0xfe01+i)*17 for i in range(64))
    check(int(invoke([build(src)], work).stdout) == expected, expected)


def suggestions():
    # Every replacement is one edit from the misspelling. Check its type
    # by compiling the edited source independently before inspecting ranks.
    decl = ('\ufeff// 결 🌱\r\nstruct T @layout {red:u8,ref:i64,rey:u16,rez:u32}\r\n'
            'fn real()->f64 {return 1.0;}\r\n'
            'fn consume(d:[]mut u8)->i64 {return layout(T,d).red;}\r\n'
            'fn main()->i64 {let data=bytes(24);let dot:[]u8=data;let cat=0;')
    fields = ('red', 'ref', 'rey', 'rez')
    nested = 'layout(T,byte_slice(data,0,24)).ree'
    cases = (
        ('return '+nested+'+1;', 'ree', fields, 'i64'),
        ('return '+nested+';', 'ree', fields, 'i64'),
        ('return 1+'+nested+';', 'ree', fields, 'i64'),
        ('let a=1+'+nested+'==0;return 0;', 'ree', fields, 'i64'),
        ('let a=1.0+'+nested+'+real();return 0;', 'ree', fields, 'f64'),
        ('let n:bool='+nested+';return 0;', 'ree', fields, 'bool'),
        ('let n='+nested+';return 0;', 'ree', fields, None),
        ('return layout(T,dat).red;', 'dat', ('cat', 'data', 'dot'), '[]u8'),
        ('return consume(dat);', 'dat', ('cat', 'data', 'dot'), '[]mut u8'),
    )
    for body, typo, candidates, expected in cases:
        src = decl+body+'}'
        token = typo.encode()
        start = src.encode().rindex(token)
        end = start+len(token)
        gy = work/'suggest.gy'
        verdicts = {}
        for candidate in candidates:
            corrected = src.encode()[:start]+candidate.encode()+src.encode()[end:]
            gy.write_bytes(corrected)
            result = invoke([cc, 'dev', 'check', gy, '--json'], work, None)
            report = json.loads(result.stdout)
            check(report['ok'] or report.get('code') == 'S305', report)
            verdicts[candidate] = report['ok'] if expected else None
        gy.write_bytes(src.encode())
        first = json.loads(invoke([cc, 'dev', 'check', gy, '--json'], work, 1).stdout)
        detail = json.loads(invoke([cc, 'dev', 'check', gy, '--json', '--fix-suggestions'], work, 1).stdout)
        out = work/('unexpected'+suffix)
        bad_build = json.loads(invoke([cc, 'dev', 'build', gy, '-o', out], work, 1).stdout)
        check(detail['diagnostics'] == [first] and bad_build == first, detail)
        check(not out.exists() and gy.read_bytes() == src.encode(), first)
        check(first['code'] == ('S329' if typo == 'ree' else 'S303') and
              first['span'] == {'start': start, 'end': end} and
              first['auto_fix'] is False and first['ambiguous'] is True, first)
        ranked = sorted(verdicts, key=lambda key: (verdicts[key] is False, key))
        wanted = [dict(name=k, distance=1, compatible=verdicts[k]) for k in ranked]
        check(first.get('expected') == expected and first['suggestions'] == wanted,
              (body, first, wanted))

    # Neither the nested argument's type nor the previous diagnostic's
    # type may leak to the next unresolved projection.
    gy.write_bytes((decl+'let a:i64='+nested+';let b:bool='+nested+';let c='+nested+
                    ';return layout(T,dat).red;}').encode())
    errors = json.loads(invoke([cc, 'dev', 'check', gy, '--json', '--fix-suggestions'], work, 1).stdout)
    check([d.get('expected') for d in errors['diagnostics']] == ['i64', 'bool', None, '[]u8'], errors)
    for count, args in enumerate(('', 'T')):
        src = decl+'return layout('+args+').red;}'
        at = src.encode().rindex(b').red')
        for verb in ('check', 'build'):
            error = build(src, verb, 'S307')
            check((error['expected'], error['actual'], error['argIndex']) == (2, count, count+1) and
                  error['span'] == dict(start=at, end=at), error)
    shadow = 'fn layout()->i64 {return 42;} fn main()->i64 {return layout();}'
    check(invoke([build(shadow)], work).stdout.strip() == b'42', 'shadowed layout()')


if __name__ == '__main__':
    with TemporaryDirectory(prefix='layout-edges-', dir=root/'build') as folder:
        work = Path(folder)
        build = ModuleBuilder(work, check)
        accepted, rejected = nested_views()
        reads_after_calls()
        suggestions()
    print(json.dumps(dict(passed=checks, host=host, accepted=accepted, rejected=rejected)))
