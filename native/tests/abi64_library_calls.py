"""Native x64 regression for a C library call folded before binding the assembly symbol.
Use --out NEW with an x64 MSVC shell (--msvc) or with gcc and g++ on PATH.
The failing baseline retains the real caller results, including controls.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, win


def exports(compiler, folder, target, name):
    folder.mkdir(parents=True)
    src = folder/'input.gy'
    code = ('@spec {range0:0 10 result:add(x0,1)}\n'
            'fn '+name+'(x:i64)->i64 {\n    return x+1;\n}\n').encode('ascii')
    src.write_bytes(code)
    ext = '.obj' if target == 'windows-x64' else '.o'
    products = {'object': folder/('api'+ext), 'header': folder/'api.h', 'proof': folder/'api.json'}
    start = code.index(b'fn ') + 3
    verdict = {}
    for verb in ['check', *products]:
        args = ['--export', src, '--json'] if verb == 'check' else [src, '-o', products[verb]]
        p = invoke([compiler, verb, *args, '--target', target], folder, code=None)
        response = json.loads(p.stdout)
        (folder/(verb+'.log')).write_bytes(p.stdout)
        assert response['ok'] == (p.returncode == 0), response
        verdict[verb] = response.get('code', 'ok')
        if verb != 'check':
            assert products[verb].is_file() == response['ok'], (name, verb)
        if not response['ok']:
            assert response['code'] == 'S351', response
            assert response['span'] == {'start': start, 'end': start+len(name)}, response
    assert len(set(verdict.values())) == 1, (name, target, verdict)
    if verdict['check'] != 'ok':
        return None, verdict
    row, = json.loads(products['proof'].read_bytes())['exports']
    obj = products['object'].read_bytes()
    leaf = bytes.fromhex(row['hex'])
    assert leaf and obj[row['offset']:row['offset']+len(leaf)] == leaf
    assert row['symbol'] == name and row['linkSymbol'].encode() in products['header'].read_bytes()
    return products['object'], verdict


def probe(folder, name, obj, msvc, cpp, mode):
    tag = ('cpp17-' if cpp else 'c11-') + mode
    src = folder/(tag+('.cpp' if cpp else '.c'))
    body = 'return (int)'+name+'(7);'
    if mode == 'pointer':
        body = 'int64_t (*volatile call)(int64_t) = &'+name+'; return (int)call(7);'
    src.write_text('#include "api.h"\nint main(void) { '+body+' }\n', encoding='ascii')
    unit = src.with_suffix(obj.suffix)
    exe = folder/(tag+('.exe' if win else ''))
    if msvc:
        driver = ['cl.exe', '/nologo']
        flags = ['/std:c++17' if cpp else '/std:c11', '/W4', '/Od' if mode == 'plain' else '/O2']
        compile_args = [*flags, '/c', src, '/Fo'+str(unit)]
        link_args = [unit, obj, '/Fe'+str(exe), '/link', '/INCREMENTAL:NO']
    else:
        driver = ['g++' if cpp else 'gcc']
        flags = ['-std=c++17' if cpp else '-std=c11']
        if mode != 'plain':
            flags.append('-O2')
        if mode == 'control':
            flags.append('-fno-builtin-'+name)
        compile_args = [*flags, '-c', src, '-o', unit]
        link_args = [unit, obj, '-o', exe]
    result = {'flags': flags}
    for stage, args in [('compile', compile_args), ('link', link_args)]:
        p = subprocess.run(driver+args, cwd=folder, capture_output=True, timeout=120)
        (folder/(tag+'-'+stage+'.log')).write_bytes(p.stdout+p.stderr)
        result[stage] = p.returncode
        if p.returncode:
            return result
    app = subprocess.run([exe], cwd=folder, capture_output=True, timeout=30)
    result['value'] = app.returncode
    return result


def run(args):
    work = args.out.resolve()
    work.mkdir(parents=True)
    report, failures = {}, []
    for target in ('linux-x64', 'windows-x64'):
        for name in ('labs', 'llabs', 'app_labs'):
            folder = work/target/name
            obj, verdict = exports(args.compiler.resolve(), folder, target, name)
            key = target+'/'+name
            report[key] = {'cli': verdict}
            if (obj is not None) != (name == 'app_labs'):
                failures.append(key)
            if target != host or obj is None:
                continue
            # Measure every accepted name, even when acceptance itself is the defect.
            modes = ['plain', 'optimized', 'pointer']
            if not args.msvc and name != 'app_labs':
                modes.append('control')
            for cpp in (False, True):
                for mode in modes:
                    tag = ('cpp17-' if cpp else 'c11-') + mode
                    caller = probe(folder, name, obj, args.msvc, cpp, mode)
                    report[key][tag] = caller
                    if caller.get('value') != 8:
                        failures.append(key+'/'+tag)
    result = {'cases': report, 'failures': failures}
    (work/'results.json').write_text(json.dumps(result, indent=2), encoding='ascii')
    print(json.dumps(result))
    return int(bool(failures))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--msvc', action='store_true')
    opts = parser.parse_args()
    if not __debug__ or (opts.msvc and not win):
        parser.error('enable Python assertions and use --msvc only on Windows')
    raise SystemExit(run(opts))
