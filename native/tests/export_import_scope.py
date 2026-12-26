"""Compare import scope across the four export commands on either x64 host.

Run with an existing Gyeol compiler and a fresh output directory:
  python3 -I -B -S tests/export_import_scope.py --out build/import-scope
No foreign library is loaded. The generated artifacts and report.json stay in --out.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys


EXPORT = """@spec {range0:0 31 result:add(x0,1)}
@machine_contract {target:x86_64 max_bytes:32}
fn inc(x:i64)->i64 {return x+1;}
"""
LINUX, WINDOWS = 'linux-x64', 'windows-x64'
HOST = WINDOWS if sys.platform == 'win32' else LINUX
COMPILER = Path(__file__).resolve().parents[1]/'build'/('gyeol.exe' if HOST == WINDOWS else 'gyeol-linux-x64')


def fixtures():
    first = '@extern("liba.so","foo") fn from_a(x:i64)->i64;'+'\n'
    second = '@extern("libb.so","foo") fn from_b(x:i64)->i64;'+'\n'
    collision = first+second
    both = {LINUX, WINDOWS}
    # ELF has one symbol scope. Windows groups imports by case-insensitive
    # library name, but still compares the symbol itself case-sensitively.
    yield 'clean', EXPORT, set()
    yield 'different_libs', collision+EXPORT, {LINUX}
    yield 'reversed', second+first+EXPORT, {LINUX}
    yield 'used', collision+EXPORT+'@unsafe fn main()->i64 {return from_a(1)+from_b(2);}\n', {LINUX}
    yield 'same_lib', collision.replace('libb', 'liba')+EXPORT, both
    yield 'case_lib', collision.replace('libb.so', 'LIBA.SO')+EXPORT, both
    yield 'case_symbol', first+second.replace('libb', 'liba').replace('foo', 'FOO')+EXPORT, set()
    yield 'different_symbols', first+second.replace('foo', 'bar')+EXPORT, set()


def probe(compiler, source, target, reject):
    name = target or 'implicit'
    effective = target or LINUX
    folder = source.parent/name
    folder.mkdir()
    output = {'object': folder/'inc.obj', 'header': folder/'inc.h', 'proof': folder/'inc.json'}
    events = {}
    errors = []
    start = source.read_bytes().rfind(b'"foo"')
    for verb in ('check', 'object', 'header', 'proof'):
        if verb == 'check':
            args = ['check', '--export', source, '--json']
        else:
            args = [verb, source, '-o', output[verb]]
        if target:
            args += ['--target', target]
        p = subprocess.run([compiler, *args], cwd=folder, capture_output=True, timeout=60)
        result = json.loads(p.stdout)
        exists = verb != 'check' and output[verb].exists()
        event = dict(exit=p.returncode, status=result, written=exists)
        if exists:
            event['sha256'] = sha256(output[verb].read_bytes()).hexdigest()
        events[verb] = event
        if effective in reject:
            expected = (p.returncode == 1 and result.get('ok') is False and
                        result.get('code') == 'S363' and not exists and
                        start >= 0 and result.get('offset') == start and
                        result.get('span') == dict(start=start, end=start+5))
        else:
            expected = (p.returncode == 0 and result.get('ok') is True and
                        (verb == 'check' or exists))
        if p.stderr or not expected:
            errors.append(verb)
            if p.stderr:
                event['stderr'] = p.stderr.decode('utf8', 'replace')

    if all(path.is_file() for path in output.values()):
        raw = output['object'].read_bytes()
        header = output['header'].read_bytes()
        proof = json.loads(output['proof'].read_bytes())
        fmt, abi, prefix = (('COFF', 'ms-x64', b'd\x86') if effective == WINDOWS
                            else ('ELF64', 'sysv-amd64', b'\x7fELF'))
        export, = proof['exports']
        offset, leaf = export['offset'], bytes.fromhex(export['hex'])
        binding = export['linkSymbol'].encode('ascii')
        if not (raw.startswith(prefix) and (proof['format'], proof['abi']) == (fmt, abi)
                and len(raw) == proof['objectBytes'] and export['symbol'] == 'inc'
                and leaf and raw[offset:offset+len(leaf)] == leaf
                and binding+b'\0' in raw and binding in header and b' inc(' in header):
            errors.append('artifact')
        events['proof']['format'] = proof['format']
    outcomes = {(row['exit'], json.dumps(row['status'], sort_keys=True)) for row in events.values()}
    if len(outcomes) != 1:
        errors.append('inconsistent_commands')
    return dict(events=events, errors=errors)


def main(args):
    compiler, work = args.compiler.resolve(), args.out.resolve()
    work.mkdir(parents=True)
    report = dict(host=HOST, compiler=sha256(compiler.read_bytes()).hexdigest(), cases={})
    failures = []
    for key, text, reject in fixtures():
        folder = work/key
        folder.mkdir()
        source = folder/'input.gy'
        source.write_bytes(text.encode('ascii'))
        results = {}
        for target in (None, LINUX, WINDOWS):
            name = target or 'implicit'
            row = probe(compiler, source, target, reject)
            results[name] = row
            if row['errors']:
                failures.append([key, name, row['errors']])
        if results['implicit']['events'] != results[LINUX]['events']:
            failures.append([key, 'implicit_vs_linux'])
        report['cases'][key] = results
    report.update(ok=not failures, failures=failures)
    (work/'report.json').write_bytes((json.dumps(report, indent=2)+'\n').encode())
    print(json.dumps(dict(host=HOST, ok=not failures, failures=failures)))
    return int(bool(failures))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=COMPILER)
    parser.add_argument('--out', type=Path, required=True)
    opts = parser.parse_args()
    if opts.out.exists():
        parser.error('use a fresh directory')
    raise SystemExit(main(opts))
