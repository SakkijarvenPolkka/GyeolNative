"""Check the selected target across application, explicit export and inferred export commands.

Run with --out NEW to retain the separate input units, diagnostics and output digests.
An optional --compiler PATH allows reproduction on an earlier toolchain.
"""
import argparse
from hashlib import sha256
import json
from os import environ
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from export_import_scope import fixtures, LINUX as LIN, WINDOWS as WIN
from foreign import integer_capacity, wide_declaration
from variants import cc, host


def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def generate():
    for key, text, reject in fixtures():
        yield 'scope_'+key, (text,), 'export', lambda t, r=reject: '"foo"' if t in r else None

    # Separate inputs in single and multiple units with a UTF-8 prefix.
    left = '// 결\n@extern("libA.so","foo") fn a(v:i64)->i64;\n'
    right = '@extern("libB.so","foo") fn b(v:i64)->i64;\n'
    kernel = '@spec { range0:0 7 result:add(x0,2) }\n@machine_contract { target:x86_64 max_bytes:32 }\nfn addtwo(v:i64)->i64 { return v+2; }\n'
    main = '@unsafe fn main()->i64 {return a(1)+b(2);}\n'
    collision = lambda t: '"foo"' if t == LIN else None
    yield 'review', (left+right+kernel,), 'export', collision
    yield 'implicit', (left+right+kernel,), 'auto', collision
    yield 'split', (left+kernel, right), 'auto', collision
    yield 'app_first', (main+left+kernel+right,), 'app', collision
    yield 'app_last', (left+kernel+right, main), 'app', collision
    yield 'force_export_with_main', (left+right+kernel+main,), 'export', collision
    yield 'casefold', (left+right.replace('libB.so','LIBA.SO')+kernel,), 'auto', lambda t: '"foo"'
    yield 'distinct', (left+right.replace('"foo"','"Foo"')+kernel,), 'auto', lambda t: None
    for n in [integer_capacity(WIN), integer_capacity(WIN)+1, integer_capacity(LIN), integer_capacity(LIN)+1]:
        data = '// 스택\n'+wide_declaration(n,'libWide.so')+kernel
        width = lambda t, n=n: f'x{integer_capacity(t)}' if n>integer_capacity(t) else None
        yield 'width'+str(n), (data,), 'export', width
        yield 'auto_width'+str(n), (data,), 'auto', width

def plan(out):
    sources, actions = {}, []
    for name, units, group, oracle in generate():
        paths = []
        for text in units:
            path = f's{len(sources)}.gy'
            sources[path] = text.encode('utf8')
            (out/path).write_bytes(sources[path])
            paths.append(path)
        for flag in [None, LIN, WIN]:
            target = flag or (host if group=='app' else LIN)
            token = oracle(target)
            verbs = {'export':['check-export','object','header','proof'],
                     'auto':['check','inspect'], 'app':['check','inspect','build']}[group]
            for verb in verbs:
                key = '/'.join([name,flag or 'implicit',verb])
                idx = len(actions)
                dest = f'o{idx}' if verb in ['build','object','header','proof'] else None
                if verb == 'build':
                    dest += '.exe' if target == WIN else '.elf'
                if verb == 'check-export':
                    cmd = ['check','--export',*paths,'--json']
                elif verb == 'check':
                    cmd = ['check-many' if len(paths)>1 else 'check',*paths,'--json']
                elif verb == 'inspect':
                    cmd = ['inspect',*paths,'--json']
                elif verb == 'build' and len(paths)>1:
                    cmd = ['build-many','-o',dest,*paths]
                else:
                    cmd = [verb,*paths,'-o',dest]
                if flag:
                    cmd += ['--target',flag]
                error = None
                if token:
                    f = max(i for i, s in enumerate(units) if token in s)
                    pos = sources[paths[f]].rindex(token.encode())
                    error = dict(token=token, fileIndex=f+1, start=pos, end=pos+len(token))
                actions.append(dict(key=key, cmd=cmd, output=dest, expected=error, target=target))
    return actions

def native(compiler, actions, out):
    rows = []
    for act in actions:
        p = subprocess.run([compiler,*act['cmd']], cwd=out, capture_output=True, timeout=30,
                           env={k:environ[k] for k in ('SystemRoot','windir') if k in environ})
        path = out/act['output'] if act['output'] else None
        rows.append(dict(exit=p.returncode, status=json.loads(p.stdout),
                         sha256=digest(path) if path and path.exists() else None, stderr=p.stderr.decode()))
    return rows

def validate(action, observed):
    expected = action['expected']
    status = observed['status']
    if observed['stderr']:
        return 'stderr'
    if expected:
        if observed['exit'] != 1 or observed['sha256'] or status.get('ok') is not False or status.get('code') != 'S363':
            return 'expected S363 without output'
        if (status.get('span') != {k: expected[k] for k in ('start','end')} or
            status.get('fileIndex',1) != expected['fileIndex'] or status.get('offset') != expected['start']):
            return 'location'
    else:
        if observed['exit'] != 0 or status.get('ok') is not True or bool(observed['sha256']) != bool(action['output']):
            return 'expected success'
        if action['cmd'][0]=='inspect' and status.get('target') != action['target']:
            return 'inspect target'
    return None

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if not __debug__:
        parser.error('enable assertions')
    compiler = args.compiler.resolve(strict=True)
    out = args.out.resolve()
    out.mkdir()
    actions = plan(out)
    info = dict(host=host, compiler=digest(compiler), rows={})
    observed = native(compiler, actions, out)
    failures = []
    assert actions and len(actions) == len(observed) and digest(compiler) == info['compiler']
    for action, row in zip(actions, observed):
        problem = validate(action, row)
        info['rows'][action['key']] = dict(**action, observed=row, error=problem)
        if problem:
            failures.append((action['key'], problem))
    assert len(info['rows']) == len(actions)
    result = dict(total=len(actions), failures=failures, ok=not failures)
    info.update(result)
    (out/'report.json').write_bytes((json.dumps(info, indent=2, ensure_ascii=False)+'\n').encode())
    print(json.dumps(result))
    return int(bool(failures))


if __name__ == '__main__':
    raise SystemExit(main())
