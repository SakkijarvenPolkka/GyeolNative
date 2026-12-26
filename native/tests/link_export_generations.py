"""Link Preview 36, a v1 header candidate and an unguarded legacy compiler.

Run in native/ with a fresh directory. Pass --zig PATH on Windows.
  python3 -I -B -S tests/link_export_generations.py --out build/generations \
      --legacy ../p35 --p36 ../p36 --candidate build/gyeol-linux-x64

A v1-compatible header change preserves the same source's binding. Changing
a contract, signature or leaf must still fail, even in another translation
unit. Only run positively matched programs. --baseline-only omits the
candidate. Cross-target ELF checks on Windows leave runnable static consumers
and independent expectations for a separate Linux run.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coff import validate_pe
from link_header_pairs import examples, emit
from link_kernels import verify_linux
from variants import host, invoke, win


def cases():
    pool = examples()
    # Two different leaves with identical machine contract and no @spec.
    original = pool['base']
    plain = original._replace(source=original.source.split('\n', 1)[1], ranged=False)
    altered = plain.source.replace('product + bias', 'product - bias')
    return dict(base=original, narrow=pool['narrow'], budget=pool['budget'],
                spec=pool['spec'], short=pool['short'], wide=pool['wide'],
                word=pool['word'], unary=pool['unary'], binary=pool['binary'],
                plain=plain, altered=plain._replace(source=altered, expected=12*3-5))


def verify_controls(entries):
    base = entries['base']
    for k in ('narrow', 'budget', 'spec'):
        assert base['hex'] == entries[k]['hex'], k
    assert base['inputRanges'] != entries['narrow']['inputRanges']
    assert base['proof']['maxBytes'] != entries['budget']['proof']['maxBytes']
    assert base['spec']['result'] != entries['spec']['spec']['result']
    for key in ('hex', 'proof', 'inputRanges'):
        assert entries['unary'][key] == entries['binary'][key], key
    assert entries['plain']['hex'] != entries['altered']['hex']
    assert entries['plain']['proof'] == entries['altered']['proof']


def linkage(text):
    return '#ifdef __cplusplus\nextern "C" {\n#endif\n'+text+'\n#ifdef __cplusplus\n}\n#endif\n'


def interface(example, slot, pointer):
    """Produce header-side definition, independent caller declaration and call."""
    t = example.ctype
    names = ['a'+str(i) for i in range(len(example.args))]
    args = ', '.join(f'{t} {a}' for a in names)
    if pointer:
        decl = f'{t} (*volatile {slot})({args})'
        definition = f'{decl} = &{example.symbol};'
    else:
        decl = f'{t} {slot}({args})'
        definition = decl+' { return '+example.symbol+'('+', '.join(names)+'); }'
    return definition, 'extern '+decl+';', slot+'('+', '.join(map(str, example.args))+')'


def run_mode(args, tests, entries, pairs, ext, mode, cpp, pointer, debug, lto):
    work = args.out/mode
    work.mkdir()
    native = args.target == host
    flags = ['-O2', '-ffunction-sections', '-fdata-sections']
    if lto:
        flags.append('-flto')
    if debug:
        flags.append('-DGYEOL_DEBUG')
    env = dict(os.environ, LC_ALL='C')
    cache = {}

    def driver(cxx):
        if args.zig:
            cross = [] if native else ['-target', 'x86_64-linux-musl']
            return [args.zig, 'cc', '-g0', *cross]
        return ['c++' if cxx else 'cc']

    def compile_one(name, text, cxx):
        if (text, cxx) in cache:
            return cache[text, cxx]
        source = work/(name+('.cpp' if cxx else '.c'))
        source.write_bytes(text.encode('ascii'))
        unit = work/(name+ext)
        standard = '-std=c++17' if cxx else '-std=c11'
        cmd = [*driver(cxx), *flags, standard, '-c', source, '-o', unit]
        subprocess.run(cmd, cwd=work, env=env, check=True, timeout=300)
        if lto:
            raw = unit.read_bytes()
            assert raw.startswith(b'BC\xc0\xde') or b'.gnu.lto_' in raw, unit
        cache[text, cxx] = unit
        return unit

    for headers, obj, missing in pairs:
        units, prototypes, calls = [], [], []
        for i, key in enumerate(headers):
            slot = 'dispatch'+str(i)
            definition, decl, call = interface(tests[key], slot, pointer)
            text = f'#include "../{key}.h"\n'+linkage(definition)
            units.append(compile_one(key+'-'+slot, text, cpp))
            prototypes.append(decl)
            calls.append(f'printf("%lld\\n", (long long){call});')
        # Only the providers see generated headers. A second live provider
        # must not conceal the first one's missing symbol, or vice versa.
        body = '#include <stdint.h>\n#include <stdio.h>\n'
        body += linkage('\n'.join(prototypes))+'int main(void) {\n'+'\n'.join(calls)+'\nreturn 0;\n}\n'
        label = '_'.join(headers)
        units.append(compile_one('call-'+label, body, not cpp))
        exe = work/(label+'-with-'+obj+('.exe' if ext == '.obj' else ''))
        objfile = args.out/(obj+ext)
        cross = [] if native else ['-static']
        cmd = [*driver(True), *flags, *cross, *units, objfile, '-Wl,--gc-sections', '-o', exe]
        p = subprocess.run(cmd, cwd=work, env=env, capture_output=True, timeout=300)
        row = dict(mode=mode, headers=headers, object=obj, missing=missing,
                   exit=p.returncode, linked=exe.is_file(), ok=False)
        log = p.stdout+p.stderr
        if log:
            exe.with_name(exe.name+'.log').write_bytes(log)
        if missing:
            # Never run an unexpected link. A generic tool error is not evidence.
            wanted = entries[missing].get('linkSymbol', tests[missing].symbol)
            error = rb'undefined (?:symbol|reference)[^\r\n]*?(?<!\w)'+re.escape(wanted.encode())+rb'(?!\w)'
            row['ok'] = (p.returncode > 0 and not exe.exists() and bool(re.search(error, log)))
        elif p.returncode == 0 and exe.is_file():
            entry = entries[obj]
            if ext == '.obj':
                offset = entry['entryOffset']
                adapter = objfile.read_bytes()[offset:offset+entry['adapterBytes']]
                validate_pe(exe, [(adapter, bytes.fromhex(entry['hex']))])
            else:
                verify_linux(exe, [dict(entry, linkSymbol=entry.get('linkSymbol', entry['symbol']))])
            row['expected'] = [tests[k].expected for k in headers]
            if native:
                row['actual'] = list(map(int, invoke([exe], work).stdout.splitlines()))
                row['ok'] = row['expected'] == row['actual']
            else:
                row['ok'] = True
        yield row


def main(args):
    args.out = args.out.resolve()
    args.out.mkdir(parents=True)
    ext = '.obj' if args.target == 'windows-x64' else '.o'
    compilers = {'legacy': args.legacy.resolve(), 'p36': args.p36.resolve()}
    if args.candidate:
        compilers['new'] = args.candidate.resolve()

    def hashes():
        return {k: sha256(v.read_bytes()).hexdigest() for k, v in compilers.items()}

    identities = hashes()
    assert len(set(identities.values())) == len(compilers), 'use distinct compiler binaries'
    pool, tests, entries = cases(), {}, {}
    for generation, compiler in compilers.items():
        group = {}
        for case, example in pool.items():
            if generation == 'legacy' and case != 'base':
                continue
            key = generation+'-'+case
            tests[key] = example
            entry = emit(args.out, compiler, key, example, args.target, ext)
            entries[key] = group[case] = entry
            raw = (args.out/(key+ext)).read_bytes()
            header = (args.out/(key+'.h')).read_bytes()
            if generation == 'legacy':
                assert 'linkSymbol' not in entry and b'gyeol_v1_' not in raw
                assert b'.drectve' not in raw and b'failifmismatch' not in raw.lower()
            else:
                binding = entry['linkSymbol'].encode()
                assert binding != entry['symbol'].encode() and binding in header and binding+b'\0' in raw
        if generation != 'legacy':
            verify_controls(group)
    assert hashes() == identities, 'compiler changed while emitting artifacts'

    # Set expectations from source differences, never by comparing link names.
    pairs = [((key,), key, None) for key in tests]
    guarded = [k for k in compilers if k != 'legacy']
    for left in guarded:
        base = left+'-base'
        legacy = 'legacy-base'
        pairs.extend([((base,), legacy, base), ((legacy,), base, legacy),
                      ((legacy, base), base, legacy), ((legacy, base), legacy, base)])
        for right in guarded:
            other = right+'-base'
            if left != right:
                pairs.extend([((left+'-'+k,), right+'-'+k, None) for k in pool])
            pairs.append(((base, other), other, None))
            pairs.append(((base, right+'-budget'), other, right+'-budget'))
            pairs.append(((base, right+'-budget'), right+'-budget', base))
            for a, b in [('base', 'short'), ('base', 'narrow'), ('base', 'budget'),
                         ('base', 'spec'), ('unary', 'binary'), ('wide', 'word'), ('plain', 'altered')]:
                one, two = left+'-'+a, right+'-'+b
                pairs.extend([((one,), two, one), ((two,), one, two)])

    report = dict(host=host, target=args.target, executed=args.target == host,
                  compilers=identities, candidateTested=bool(args.candidate),
                  symbols={k: v.get('linkSymbol', v['symbol']) for k, v in entries.items()}, rows=[])
    for settings in [('c', False, False, False, False), ('cpp-ptr', True, True, False, False),
                     ('c-ptr-lto', False, True, False, True), ('cpp-lto', True, False, False, True),
                     ('c-debug-lto', False, False, True, True), ('cpp-ptr-debug-lto', True, True, True, True)]:
        report['rows'].extend(run_mode(args, tests, entries, pairs, ext, *settings))
        (args.out/'report.json').write_text(json.dumps(report, indent=2)+'\n', encoding='ascii')
        print(settings[0], 'finished', flush=True)
    failures = [r for r in report['rows'] if not r['ok']]
    print(json.dumps(dict(ok=not failures, candidateTested=report['candidateTested'],
                          executed=report['executed'], failures=failures)))
    return int(bool(failures))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--legacy', type=Path, required=True)
    parser.add_argument('--p36', type=Path, required=True)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--candidate', type=Path)
    choice.add_argument('--baseline-only', action='store_true')
    parser.add_argument('--zig', type=Path)
    parser.add_argument('--target', default=host, choices=sorted({host, 'linux-x64'}))
    opts = parser.parse_args()
    if not __debug__ or opts.out.exists():
        parser.error('enable Python assertions and use a fresh directory')
    if opts.zig:
        opts.zig = opts.zig.resolve()
    elif win:
        parser.error('provide --zig on Windows')
    raise SystemExit(main(opts))
