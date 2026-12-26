"""Compile and execute conditional paths with the real bootstrap seed."""
from hashlib import sha256
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import host, invoke, root, suffix


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def stage_inputs(work, sources):
    """Only the temporary manifest names the probe and its entry adapter."""
    units = (sources/'seed/sources.txt').read_text('ascii').splitlines()
    inputs = (sources/'platform/inputs.txt').read_text('ascii').splitlines()
    for unit in units + inputs:
        dest = work/unit
        require(dest.resolve().is_relative_to(work), ('invalid manifest path', unit))
        dest.parent.mkdir(exist_ok=True, parents=True)
        if unit != 'src/host_scan.gy':
            dest.write_bytes((sources/unit).read_bytes())

    # Run the original manifest validator first. Only its successful path
    # checks our result, restoring the scratch word before returning.
    scan = (sources/'src/host_scan.gy').read_bytes()
    entry = b'fn hs_sources('
    require(scan.count(entry) == 1, 'expected a single seed manifest entry')
    adapter = scan.replace(entry, b'fn probe_original_sources(') + b"""
fn hs_sources()->i64 {
    let count:i64 = probe_original_sources();
    if count < 0 { return count; }
    let saved:i64 = get(A_SPEC_TEMP);
    let ok:bool = probe_results();
    _ = put(A_SPEC_TEMP,saved);
    if !ok { return -1; }
    return count;
}
"""
    name = 'src/seed_probe_adapter.gy'
    (work/name).write_bytes(adapter)
    units[units.index('src/host_scan.gy')] = name
    units.insert(1, 'src/seed_probe_cases.gy')
    (work/'seed').mkdir()
    (work/'seed/sources.txt').write_bytes(('\n'.join(units)+'\n').encode('ascii'))
    return work/units[1]


def expected(a, b, c):
    visits = []

    def test(tag, result):
        visits.append(tag)
        return result

    if test(1, a < 0):
        arm = 11
    elif test(2, b > 0) and test(3, c != 0):
        arm = 22
    elif test(4, c < 0) or test(5, b == 0):
        arm = 33
    else:
        arm = 9
    return int(''.join(map(str, visits)))*100 + arm


def fixture(flat, *, wrong=None):
    # Swapping the two calls preserves the boolean and changes its effects.
    left, right = 'probe_visit(2,b>0)', 'probe_visit(3,c!=0)'
    if wrong == 'order':
        left, right = right, left
    second = f'if {left} && {right} {{ let v:i64=22; arm=v; }}'
    third = 'if probe_visit(4,c<0) || probe_visit(5,b==0) { let v:i64=33; arm=v; }'
    if flat:
        tail = 'else // 다음 조건\r\n' + second + ' else ' + third
    else:
        tail = 'else { ' + second + ' else { ' + third + ' } }'
    source = """struct SeedProbePair { value:i64, active:bool }
fn probe_visit(tag:i64,ok:bool)->bool {
    _ = put(A_SPEC_TEMP,10*get(A_SPEC_TEMP)+tag);
    return ok;
}
fn probe_choose(a:i64,b:i64,c:i64)->i64 {
    _ = put(A_SPEC_TEMP,0);
    var arm:i64=9;
    if probe_visit(1,a<0) { let v:i64=11; arm=v; }
""" + tail + """
    return 100*get(A_SPEC_TEMP)+arm;
}
fn probe_subset(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64,g:i64,h:i64)->i64 {
    let pair:SeedProbePair=SeedProbePair(a+b+c,d>0);
    var i:i64=0;
    var total:i64=e+f;
    while i<g {
        if pair.active { total=total+pair.value; } else { total=total-h; }
        i=i+1;
    }
    return total;
}
"""
    checks = ['if probe_subset(1,2,3,1,5,6,4,8)!=35 {return false;}',
              'if probe_subset(1,2,3,-1,5,6,4,8)!=-21 {return false;}']
    for a, b, c in product((-1, 1), (-1, 0, 1), (-1, 0, 1)):
        want = expected(a, b, c)
        checks.append(f'if probe_choose({a},{b},{c})!={want} {{return false;}}')

    if flat:
        # A chain returning on every path has no trailing return. The
        # sibling addition in the final block must not escape its scope.
        source += """
fn probe_mixed(x:i64,y:i64)->i64 {
    if x<0 { return -1; }
    else if x==0 {
        if y<0 { return 11; } else if y==0 { return 12; } else { return 13; }
    } else {
        var n:i64=7;
        if y<0 { n=2; } else if y==0 { n=3; }
        return n+20;
    }
}
"""
        for x, y in product((-1, 0, 1), repeat=2):
            want = {-1: (-1, -1, -1), 0: (11, 12, 13), 1: (22, 23, 27)}[x][y+1]
            checks.append(f'if probe_mixed({x},{y})!={want} {{return false;}}')

        # More links than the old depth or local limit. Each arm owns v.
        size = 129
        arms = []
        for i in range(size):
            body = 'return -v;' if i % 2 else 'result=v;'
            if wrong == 'tail' and i == size-1:
                body = 'result=v+1;'
            arms.append(f'if x=={i} {{ let v:i64=x+1; {body} }}')
        source += ('fn probe_sweep(x:i64)->i64 { var result:i64=0;\n' +
                   ' else '.join(arms) + ' else { return -7; } return result+5; }\n')
        for x in range(-1, size+1):
            want = -7
            if 0 <= x < size:
                want = -(x+1) if x % 2 else x+6
            checks.append(f'if probe_sweep({x})!={want} {{return false;}}')
    return source + 'fn probe_results()->bool {\n' + '\n'.join(checks) + '\nreturn true;\n}\n'


def rejected():
    # Second source unit, with a BOM and CRLFs. Locate full tokens by
    # encoded byte offset, even when an expression spans a line comment.
    prefix = ('\ufeff// 결 🌱\r\nfn probe_results()->bool { return branch(1)==2; }\r\n'
              'fn branch(x:i64)->i64 {\r\n    ')
    expr = 'x // 단위 🌱\r\n    + 7'
    # x already owns one of the seed frame's 127 live slots.
    locals_in_arm = ''.join(f'let v{i}:i64=x;' for i in range(127))
    args = ','.join(f'a{i}:i64' for i in range(8))
    for code, body, token in [
        ('S305', 'if x==0 {return 0;} else if '+expr+' {return 1;} else {return 2;}', expr),
        ('S303', 'if x<0 {let tmp:i64=x;} else if x==1 {return tmp;} return 2;', 'tmp'),
        ('S304', 'if x<0 {return 0;} else if x>1 {x=0;} return 2;', 'x'),
        ('S201', 'if x<0 {return 1;} else if x==0 return 2;', 'return'),
        ('S309', 'if x<0 {return 1;} else if x==0 {return 2;}', 'branch'),
        ('S309', 'if x<0 {return 1;} else if x==0 {_ = x;} else {return 2;}', 'branch'),
        ('S403', 'if x<0 {} else if x==1 {'+locals_in_arm+'} return x;', 'v126'),
        ('S404', 'if true {'*48+'return 1;'+'}'*48, '{'),
    ]:
        raw = (prefix + body + '\r\n}\r\n').encode()
        start = raw.rindex(token.encode())
        yield code, raw, {'start': start, 'end': start+len(token.encode())}
    raw = (prefix + 'return x; }\r\nfn too_many('+args+',ninth:i64)->i64 { return 0; }').encode()
    start = raw.index(b'ninth')
    yield 'S402', raw, {'start': start, 'end': start+len(b'ninth')}


def verify(seed, sources, work):
    unit = stage_inputs(work, sources)

    def rebuild(tool, tree, name, error=None):
        out = work/(name+suffix)
        p = invoke([tool, 'rebuild-seed', '-o', out], tree, int(bool(error)), timeout=120)
        row = json.loads(p.stdout)
        if error:
            require(row.get('ok') is False and row.get('code') == error and not out.exists(),
                    (name, error, row, out.exists()))
            return row
        require(row == {'ok': True} and out.is_file(), (name, row))
        return out

    # Reject a full compiler or a seed from another checkout accidentally
    # supplied in place of the current, self-reproducing bootstrap seed.
    original = seed.read_bytes()
    clean = rebuild(seed, sources, 'clean')
    require(clean.read_bytes() == original, 'expected a fixed-point seed for these inputs')
    restored_names = []
    for name, flat in [('nested', False), ('flat', True)]:
        unit.write_bytes(fixture(flat).encode())
        instrumented = rebuild(seed, work, name)
        require(instrumented.read_bytes() != original, 'fixture ignored')
        restored = rebuild(instrumented, sources, name+'-restored')
        require(restored.read_bytes() == original, (name, 'rebuild drift'))
        restored_names.append(name)

    # Each variant is valid seed source. When executed it must reject the
    # next rebuild for a wrong event sequence or a wrong late return value.
    detected = []
    for mutation in ('order', 'tail'):
        unit.write_bytes(fixture(True, wrong=mutation).encode())
        wrong = rebuild(seed, work, 'wrong-'+mutation)
        rebuild(wrong, sources, 'rejected-'+mutation, 'S507')
        detected.append(mutation)

    diagnostics = []
    for i, (code, raw, span) in enumerate(rejected()):
        unit.write_bytes(raw)
        row = rebuild(seed, work, 'reject-'+str(i), code)
        before = raw[:span['start']]
        line = 1 + before.count(b'\n')
        column = len(before) - before.rfind(b'\n')
        require(row['fileIndex'] == 2 and row['offset'] == span['start'] and row['span'] == span
                and (row['line'], row['column']) == (line, column), (code, span, line, column, row))
        diagnostics.append(dict(code=code, fileIndex=row['fileIndex'], span=row['span'],
                                line=row['line'], column=row['column']))
    print(json.dumps(dict(host=host, seed=sha256(original).hexdigest(),
                          restored=restored_names, rejectedMutations=detected,
                          diagnostics=diagnostics,
                          passed=len(restored_names)+len(detected)+len(diagnostics))))


def main():
    if not __debug__:
        raise RuntimeError('verification requires assertions')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=Path, required=True, help='self-reproducing native seed')
    parser.add_argument('--sources', type=Path, default=root, help='matching native source tree')
    args = parser.parse_args()
    with TemporaryDirectory(dir=root/'build', prefix='seed-branch-probe-') as temp:
        verify(args.seed.resolve(), args.sources.resolve(), Path(temp).resolve())


if __name__ == '__main__':
    main()
