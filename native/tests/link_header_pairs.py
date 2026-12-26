"""Optional native C/C++ test for stale Gyeol headers and objects.

Run from native/ with a fresh output directory. Use --zig PATH on Windows
or --msvc from an x64 developer shell. For example on Linux:
  python3 -I -B -S tests/link_header_pairs.py --out build/pairs

The ordinary check fails if incompatible objects link. --probe also runs
selected bad pairs in separate processes to reproduce old behavior. These
numbers are observations of the tested ABI, not portable C semantics.
Pass --peer with a previous executable to test both directions across a
compiler transition. Inspect report.json even on a failed link check.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, win


class Example(NamedTuple):
    source: str
    symbol: str
    args: tuple
    expected: int
    ctype: str = 'int64_t'
    ranged: bool = True


def examples():
    text = (root/'examples/affine.gy').read_text('ascii')
    base = Example(text, 'affine', (12, 3, 5), 12*3+5)
    short = Example("""@spec { range0:0 31 range1:0 31 result:mul(x0,x1) }
@machine_contract { target:x86_64 max_bytes:32 max_stack:0 max_branches:0 }
fn affine(a:i64,b:i64)->i64 { return a*b; }
fn main()->i64 { return affine(12,3); }
""", 'affine', (12, 3), 12*3)
    minus = text.replace('add(mul(x0, x1), x2)', 'sub(mul(x0, x1), x2)')
    minus = minus.replace('product + bias', 'product - bias')
    narrow = text.replace('range2: 0 63', 'range2: 0 4').replace('12, 3, 5', '12, 3, 4')
    wide = Example("""@spec { range0:4294967296 4294967327 range1:0 31 result:sub(x0,x1) }
@machine_contract { target:x86_64 max_bytes:32 }
fn delta(a:i64,b:i64)->i64 { return a-b; }
fn main()->i64 { return delta(4294967299,2); }
""", 'delta', (2**32+3, 2), 2**32+1)
    word = Example("""@machine_contract { target:x86_64 max_bytes:8 range0:0 31 range1:0 31 }
fn delta(a:u32,b:u32)->u32 { kernel u32 { return sub_sat(a,b); } }
fn main()->i64 { return delta(3,2); }
""", 'delta', (3, 2), 1, ctype='uint32_t')
    # Isolate arity. The declared contract and the identity leaf are identical.
    unary = Example("""@machine_contract { target:x86_64 max_bytes:32 }
fn project(a:i64)->i64 { return a; }
fn main()->i64 { return project(12); }
""", 'project', (12,), 12, ranged=False)
    binary = unary.source.replace('a:i64)', 'a:i64,b:i64)').replace('project(12)', 'project(12,3)')
    # A common first export must not hide an incompatible later one.
    prefix = wide.source.split('fn main')[0]
    reordered = text.replace('fn main', prefix+'fn main')
    renamed = '// other unit\n'+reordered.replace('value', 'left').replace('bias', 'adjust')
    renamed = renamed.replace('x0, x1', 'x0,x1')
    ref = text.replace('add(mul(x0, x1), x2)', 'add(mul(x0, x1), max(0, x2))')
    alt = text.replace('product + bias', 'product - (0 - bias)')
    return dict(base=base, short=short, wide=wide, word=word,
                unary=unary, binary=unary._replace(source=binary, args=(12, 3)),
                spec=base._replace(source=ref), leaf=base._replace(source=alt),
                reordered=base._replace(source=renamed),
                minus=base._replace(source=minus, expected=12*3-5),
                narrow=base._replace(source=narrow, args=(12, 3, 4), expected=12*3+4),
                budget=base._replace(source=text.replace('max_bytes: 32', 'max_bytes: 48')),
                bundle=base._replace(source=prefix+text),
                changed=short._replace(source=prefix+short.source))


def emit(work, compiler, key, example, target, ext):
    source = work/(key+'.gy')
    source.write_bytes(example.source.encode('ascii'))

    def generate(*args):
        p = invoke([compiler, *args, '--target', target], work)
        assert json.loads(p.stdout)['ok'], (args, p.stdout)

    generate('check', '--export', source, '--json')
    for verb, suffix in [('header', '.h'), ('object', ext), ('proof', '.json')]:
        generate(verb, source, '-o', work/(key+suffix))
    proof = json.loads((work/(key+'.json')).read_bytes())
    raw = (work/(key+ext)).read_bytes()
    assert proof['objectBytes'] == len(raw)
    assert proof['format'] == ('COFF' if ext == '.obj' else 'ELF64'), proof['format']
    entry, = [f for f in proof['exports'] if f['symbol'] == example.symbol]
    leaf = bytes.fromhex(entry['hex'])
    offset = entry['offset']
    assert leaf and raw[offset:offset+len(leaf)] == leaf, key
    assert len(entry['inputRanges']) == (len(example.args) if example.ranged else 0), key
    app = work/(key+'-app'+('.exe' if ext == '.obj' else ''))
    generate('build', source, '-o', app)
    assert leaf in app.read_bytes(), key
    if target == host:
        assert int(invoke([app], work).stdout) == example.expected, key
    return entry


def consumer(work, key, example, cxx, pointer):
    args = ', '.join(map(str, example.args))
    path = work/(key+('.cpp' if cxx else '.c'))
    checks = []
    if key == 'narrow':
        checks.append('if (gyeol_valid_affine(12,3,5)) return 3;')
    if example.ranged:
        checks.append(f'if (!gyeol_valid_{example.symbol}({args})) return 2;')
    typ = example.ctype
    types = ', '.join([typ]*len(example.args))
    if pointer:
        checks.append(f'{typ} (*volatile entry)({types}) = &{example.symbol};')
    setup = ''.join('    '+line+'\n' for line in checks)
    callee = 'entry' if pointer else example.symbol
    path.write_bytes(f'''#include <stdio.h>
#include "../{key}.h"
int main(void) {{
{setup}    printf("%lld\\n", (long long){callee}({args}));
    return 0;
}}
'''.encode('ascii'))
    return path


def driver(opts, cxx):
    if opts.msvc:
        return ['cl.exe', '/nologo']
    if opts.zig:
        triple = 'x86_64-windows-gnu' if opts.target == 'windows-x64' else 'x86_64-linux-musl'
        return [opts.zig.resolve(), 'cc', '-target', triple, '-g0']
    return ['c++' if cxx else 'cc']


def compile_unit(opts, source, unit, debug, foreign=False):
    cxx = source.suffix == '.cpp'
    if opts.msvc:
        flags = ['/O2', '/Gy', '/Gw', '/std:c++17' if cxx else '/std:c11']
        if debug:
            flags.append('/DGYEOL_DEBUG')
        args = [*flags, '/c', source, '/Fo'+str(unit)]
    else:
        flags = ['-O2', '-ffunction-sections', '-fdata-sections',
                 '-std=c++17' if cxx else '-std=c11']
        if debug:
            flags.append('-DGYEOL_DEBUG')
        args = [*flags, '-c', source, '-o', unit]
    p = subprocess.run(driver(opts, cxx)+args, cwd=opts.out, capture_output=True, timeout=300)
    if p.returncode:
        log = p.stdout+p.stderr
        if foreign and b'ABI required' in log and not unit.exists():
            return False
        raise AssertionError((source, p.returncode, log[-1600:]))
    return True


def link(opts, cxx, unit, obj, exe, symbol):
    if opts.msvc:
        args = [unit, obj, '/Fe'+str(exe), '/link', '/INCREMENTAL:NO', '/OPT:REF']
    else:
        args = [unit, obj, '-Wl,--gc-sections', '-o', exe]
    p = subprocess.run(driver(opts, cxx)+args, cwd=opts.out, capture_output=True, timeout=600)
    if p.returncode == 0:
        assert exe.is_file(), exe
        return True
    # A missing tool, corrupt object or unrelated build error is not a rejection.
    log = (p.stdout+p.stderr).decode('utf8', 'replace')
    exe.with_name(exe.name+'.log').write_bytes(p.stdout+p.stderr)
    assert not exe.exists() and re.search(
        r'undefined (?:symbol|reference)|unresolved external|LNK(?:2001|2019|2038)',
        log, re.I), (unit, obj, p.returncode, log[-1600:])
    assert symbol in log, (symbol, log[-1600:])
    return False


def other_abi(opts, base, obj):
    """A foreign header may fail at preprocessing or at link time, never run it."""
    target, ext = (('windows-x64', '.obj') if opts.target == 'linux-x64'
                   else ('linux-x64', '.o'))
    work = opts.out
    entry = emit(work, opts.compiler.resolve(), 'foreign', base, target, ext)
    path = work/'foreign'
    path.mkdir()
    src = consumer(path, 'foreign', base, False, False)
    unit = path/('caller'+obj.suffix)
    if not compile_unit(opts, src, unit, False, foreign=True):
        return 'compile-rejected'
    exe = path/('caller.exe' if obj.suffix == '.obj' else 'caller')
    symbol = entry.get('linkSymbol', entry['symbol'])
    return 'linked' if link(opts, False, unit, obj, exe, symbol) else 'link-rejected'


def bare_name(opts, obj):
    """An external declaration without the generated binding must not link."""
    src = opts.out/'bare.c'
    src.write_bytes(b'''#include <stdint.h>
extern int64_t affine(int64_t, int64_t, int64_t);
int main(void) { return affine(12,3,5) != 41; }
''')
    unit = src.with_suffix(obj.suffix)
    compile_unit(opts, src, unit, False)
    exe = opts.out/('bare.exe' if obj.suffix == '.obj' else 'bare')
    return link(opts, False, unit, obj, exe, 'affine')


def matrix(opts):
    work, target = opts.out, opts.target
    work.mkdir(parents=True)
    ext, suffix = ('.obj', '.exe') if target == 'windows-x64' else ('.o', '')
    fixtures = examples()
    compilers = {'current': opts.compiler.resolve()}
    if opts.peer:
        compilers['peer'] = opts.peer.resolve()
        fixtures.update(peer=fixtures['base'], oldshort=fixtures['short'])
    versions = {key: dict(version=invoke([path, '--version'], work).stdout.decode().strip(),
                          sha256=sha256(path.read_bytes()).hexdigest())
                for key, path in compilers.items()}
    exports = {}
    for key, example in fixtures.items():
        compiler = compilers['peer' if key in ('peer', 'oldshort') else 'current']
        exports[key] = emit(work, compiler, key, example, target, ext)

    base = exports['base']
    for key in ('spec', 'budget', 'narrow', 'bundle', 'reordered'):
        assert exports[key]['hex'] == base['hex'], key
    for field in ('hex', 'inputRanges', 'proof'):
        assert exports['unary'][field] == exports['binary'][field], field
    assert exports['narrow']['inputRanges'][2]['max'] == 4
    assert exports['budget']['proof']['maxBytes'] != base['proof']['maxBytes']
    assert exports['spec']['spec']['result'] != base['spec']['result']
    assert exports['leaf']['hex'] != base['hex'] and exports['leaf']['spec'] == base['spec']
    assert exports['minus']['hex'] != base['hex']
    if opts.peer:
        assert 'linkSymbol' not in exports['peer'], '--peer requires a pre-binding compiler'

    # Control every header and every object separately before swapping them.
    matches = [(k, k) for k in fixtures] + [('bundle', 'reordered'), ('reordered', 'base')]
    wrong = [('base', key) for key in ('short', 'minus', 'narrow', 'budget', 'spec', 'leaf')]
    wrong += [('wide', 'word'), ('binary', 'unary'), ('bundle', 'changed')]
    if opts.peer:
        wrong += [('base', 'oldshort'), ('peer', 'short')]
        # Legacy pairs with identical sources have the same raw spelling.
        if 'linkSymbol' in base:
            wrong.append(('base', 'peer'))
        else:
            matches += [('base', 'peer'), ('peer', 'base')]
    pairs = [(a, b, True) for a, b in matches]+[(a, b, False) for a, b in wrong]
    pairs += [(b, a, False) for a, b in wrong]
    missing_name = ('base', 'word')  # Different name, always unresolved.
    pairs.append((*missing_name, False))
    rows = []
    missing = []
    for key, entry in exports.items():
        if key in ('peer', 'oldshort'):
            continue
        link_name = entry.get('linkSymbol')
        if not link_name or link_name == entry['symbol']:
            missing.append(key)
        else:
            assert link_name.encode() in (work/(key+'.h')).read_bytes(), key
            assert link_name.encode()+b'\0' in (work/(key+ext)).read_bytes(), key
    modes = [('c', False, False), ('c-debug-address', True, True),
             ('cpp-address', False, True), ('cpp-debug', True, False)]
    for mode, debug, pointer in modes:
        path = work/mode
        path.mkdir()
        cxx = mode.startswith('cpp')
        units = {}
        for key, example in fixtures.items():
            src = consumer(path, key, example, cxx, pointer)
            units[key] = path/(key+ext)
            compile_unit(opts, src, units[key], debug)
        for header, obj, compatible in pairs:
            exe = path/(header+'-with-'+obj+suffix)
            binding = exports[header].get('linkSymbol', fixtures[header].symbol)
            linked = link(opts, cxx, units[header], work/(obj+ext), exe, binding)
            row = dict(mode=mode, header=header, object=obj, compatible=compatible,
                       linked=linked, ok=linked == compatible)
            # Never call a body that would consume an unspecified argument.
            if linked and target == host and (compatible or
                    opts.probe and (header, obj) in wrong):
                expected = fixtures[header].expected
                actual = int(invoke([exe], path).stdout)
                row.update(expected=expected, actual=actual)
                row['ok'] &= actual == expected
            rows.append(row)

    foreign = other_abi(opts, fixtures['base'], work/('base'+ext))
    bare = bare_name(opts, work/('base'+ext))
    failed = [row for row in rows if not row['ok']]
    controls = [r for r in rows if (r['header'], r['object']) == missing_name]
    result = dict(ok=not (failed or missing or bare) and foreign != 'linked',
                  target=target, native=target == host, foreignHeader=foreign, bareLinked=bare,
                  compilers=versions, missingLinkSymbols=missing,
                  matched=sum(r['compatible'] and r['ok'] for r in rows),
                  rejected=sum(not r['compatible'] and r['ok'] for r in rows if r not in controls),
                  missingNameRejected=sum(r['ok'] for r in controls),
                  executed=sum('actual' in r for r in rows),
                  wrongNumbers=sum(r.get('actual') != r.get('expected') for r in rows),
                  failures=len(failed))
    (work/'report.json').write_text(json.dumps(dict(**result, pairs=rows), indent=2)+'\n',
                                   encoding='utf8')
    print(json.dumps(result))
    return int(not result['ok'])


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__,
                                  formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument('--out', required=True, type=Path, help='fresh output directory')
    cli.add_argument('--target', choices=['windows-x64', 'linux-x64'], default=host)
    cli.add_argument('--compiler', type=Path, default=cc)
    cli.add_argument('--peer', type=Path, help='legacy compiler without linkSymbol')
    cli.add_argument('--probe', action='store_true', help='also execute selected mismatches')
    choice = cli.add_mutually_exclusive_group()
    choice.add_argument('--zig', type=Path)
    choice.add_argument('--msvc', action='store_true')
    args = cli.parse_args()
    if not __debug__ or (args.msvc and not win):
        cli.error('enable assertions and use --msvc only on Windows')
    if not args.zig and (args.target != host or (win and not args.msvc)):
        cli.error('use --zig for cross linking, or --msvc for native Windows')
    args.out = args.out.resolve()
    if args.out.exists():
        cli.error('--out must be a new directory')
    raise SystemExit(matrix(args))
