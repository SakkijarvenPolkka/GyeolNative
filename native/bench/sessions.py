"""Matched generation and repair trials on the public 29 and 30 compilers.

Use a separate, disposable Linux workspace. Supply trusted compilers,
an offline pilot adapter and the local Qwen instruct weights. No network.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frontends import examples


TASKS = {
    'gcd': 'Two nonnegative inputs a,b. Return their greatest common divisor, with gcd(0,0)=0.',
    'sieve': 'One input n in 0..10000. Count primes <= n by marking composites in a byte sieve.',
    'collatz': 'One positive input n. Return steps to reach 1, replacing even x by x/2 and odd x by 3*x+1. No overflow.',
    'longest-run': 'One nonnegative input n. Return the largest number of consecutive one bits in its binary representation. Zero gives 0.',
    'leap-year': 'One year y. Return 1 for Gregorian leap years and 0 otherwise.',
    'checked-distance': 'One input word. If negative return -1. Otherwise take the shortest big-endian byte sequence for this number. Return the largest absolute difference of adjacent bytes, or 0 for a single byte. Define and call an @spec function distance(a,b) over both ranges 0 through 255 returning sub(max(x0,x1),min(x0,x1)).',
}
COMMON = """Gyeol example
fn twice(x:i64)->i64 {return x*2;}
fn main(x:i64)->i64 {var y=x;while y<0 {y=y+1;}return twice(y);}
Use let for immutable locals, var for updates, bytes(length) for zeroed byte storage, b[index] for access. Remainder is %. Boolean operators are &&, ||, !.
"""
SYSTEM = ('Write only one complete Gyeol .gy program with an i64 main result and i64 input arguments. '
          'No libraries, imports, strings, I/O or assembly. Use only integer operations, byte buffers, '
          'conditionals and loops. No explanations or Markdown.')
MODEL_SHA256 = 'cc324af070c2ecbfd324a30884d2f951a7ff756aba85cb811a6ec436933bb046'


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def message(role, text):
    return '<|im_start|>' + role + '\n' + text + '<|im_end|>\n'


def generate(runner, history, seed, limit):
    prompt = (history + '<|im_start|>assistant\n').encode()
    runner.stdin.write(f'{seed} {limit} {len(prompt)}\n'.encode() + prompt)
    runner.stdin.flush()
    header = runner.stdout.readline()
    if not header:
        raise RuntimeError('offline inference process ended early')
    inputs, outputs, count = map(int, header.split())
    data = runner.stdout.read(count)
    if len(data) != count:
        raise RuntimeError('incomplete model response')
    return data.decode('utf8', 'replace'), inputs, outputs


def bounded():
    # The old application image has large, sparsely mapped data sections.
    for key, cap in [(resource.RLIMIT_CPU, 1), (resource.RLIMIT_AS, 512 << 20),
                     (resource.RLIMIT_FSIZE, 0), (resource.RLIMIT_CORE, 0)]:
        resource.setrlimit(key, (cap, cap))


def evaluate(cc, answer, task, tests, folder):
    # Run only the closed arithmetic subset on these two historical
    # releases. Resource limits are an extra check, not process isolation.
    src = answer.strip()
    fenced = re.fullmatch(r'\x60{3}[\w+-]*\n(.*)\n\x60{3}', src, re.S)
    if fenced:
        src = fenced[1]
    code = re.sub(r'//[^\n\r]*', '', src)
    calls = set(re.findall(r'\b([A-Za-z_]\w*)\s*\(', code))
    allowed = {'main', 'distance', 'bytes', 'array_len', 'max', 'min', 'if', 'while',
               'return', 'add', 'sub', 'mul', 'div', 'mod', 'band', 'bor', 'bxor'}
    if not re.fullmatch(r'[a-zA-Z0-9_ \n\r\t@+*/%<>=!&|^~(){}.,;:\[\]-]*', code):
        return 'subset', 'Use plain Gyeol integer source, without literals of type str, imports or prose.'
    path = folder/'trial.gy'
    exe = folder/'trial'
    path.write_bytes(src.encode())
    def call(*args):
        return subprocess.run(args, cwd=folder, capture_output=True, stdin=subprocess.DEVNULL,
                              env={}, timeout=5)
    check = call(cc, 'check', path, '--json')
    if check.returncode:
        info = json.loads(check.stdout)
        return info['code'], json.dumps(info, ensure_ascii=False)[:650]
    # Let the compiler diagnose missing entry points and invalid calls.
    # Allow user-defined arithmetic helpers after the compiler has resolved
    # them. Keep the effect check before any generated binary is executed.
    meta = json.loads(call(cc, 'inspect', path, '--json').stdout)
    fns = {f['name']: f for f in meta['functions']}
    if (calls - allowed - fns.keys() or
            any(k.startswith(('read', 'write', 'print', 'eprint', 'arg', 'exit', 'stdin')) for k in calls)):
        return 'subset', 'Use only integer helpers and byte buffers.'
    if task == 'checked-distance':
        f = fns.get('distance', {})
        proof = f.get('machine', {}).get('proof') or {}
        fields = re.sub(r'\s+', '', code)
        if (proof.get('casesPerPath') != 65536 or not any(
            c['target'] == f['index'] for c in fns['main']['calls']) or
            'result:sub(max(x0,x1),min(x0,x1))' not in fields or
            not all(f'range{i}:0255' in fields for i in (0, 1))):
            return 'contract', 'Supply the specified 65536-case @spec and call distance from main.'
    built = call(cc, 'build', path, '-o', exe)
    if built.returncode:
        return 'build', built.stdout.decode('utf8', 'replace')[:650]
    for args, want in tests:
        try:
            p = subprocess.run([exe, *map(str, args)], preexec_fn=bounded, stdin=subprocess.DEVNULL,
                               capture_output=True, cwd=folder, env={}, timeout=2)
        except subprocess.TimeoutExpired:
            return 'timeout', f'No result for {args}.'
        if p.returncode or p.stdout.strip() != str(want).encode():
            return 'result', f'For {args}, expected {want}. Got {(p.stdout or p.stderr)[:100]!r}.'
    return 'ok', ''


def trial(cc, runner, history, task, tests, seed, attempts, limit, root, shared):
    trace = []
    for i in range(attempts):
        if i == 0 and shared is not None:
            answer, inputs, outputs = shared
        else:
            answer, inputs, outputs = generate(runner, history, seed+i, limit)
        with TemporaryDirectory(dir=root) as work:
            outcome, note = evaluate(cc, answer, task, tests, Path(work))
        trace.append(dict(outcome=outcome, inputs=inputs, outputs=outputs, reasoning=None,
                          answer=answer, feedback=note))
        if outcome == 'ok':
            break
        history += message('assistant', answer) + message('user', note + '\nCorrect the program. Output only the complete source.')
    return trace


def summary(rows):
    groups = {}
    for row in rows:
        group = groups.setdefault((row['condition'], row['version']), dict(
            trials=0, first=0, accepted=0, repairs=0, inputs=0, outputs=0, reasoning=None))
        trace = row['trace']
        group['trials'] += 1
        group['first'] += trace[0]['outcome'] == 'ok'
        group['accepted'] += trace[-1]['outcome'] == 'ok'
        group['repairs'] += len(trace)-1
        for key in ('inputs', 'outputs'):
            group[key] += sum(t[key] for t in trace)
    return {name+'-'+version: v for (name, version), v in groups.items()}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ('old', 'new', 'runner', 'model', 'save'):
        p.add_argument('--'+key, type=Path, required=True)
    a = p.parse_args()
    if sys.platform != 'linux' or digest(a.model) != MODEL_SHA256:
        p.error('expected Linux and the pinned Qwen2.5-Coder-1.5B-Instruct Q4_K_M model')
    versions = [a.old.resolve(), a.new.resolve()]
    context = {}
    for cc, n in zip(versions, ('29','30')):
        version = subprocess.check_output([cc,'--version'], text=True).strip()
        if version != '0.2.0-preview.'+n+'-dev':
            p.error('use the two archived compilers in order')
        context[cc] = subprocess.check_output([cc,'context','--budget','1600']).decode()
    rows = []
    tests = {name: cases for name, _, _, cases in examples()}
    with a.save.open('x', encoding='utf8') as out, TemporaryDirectory() as root:
        with subprocess.Popen([a.runner.resolve(), a.model.resolve()], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, cwd=root) as runner:
            try:
                for seed in (103, 307, 509):
                    for condition in ('common', 'context'):
                        for i, (task, question) in enumerate(TASKS.items()):
                            first = None
                            for cc in versions[::1 if i%2 else -1]:
                                guide = COMMON if condition == 'common' else context[cc]
                                args = {'gcd': 'a:i64,b:i64', 'leap-year': 'y:i64',
                                        'checked-distance': 'word:i64'}.get(task, 'n:i64')
                                entry = f'The required entry point is fn main({args})->i64.'
                                history = message('system', SYSTEM) + message('user', guide+'\nTask\n'+entry+' '+question)
                                trace = trial(cc, runner, history, task, tests[task], seed, 2, 400, root, first)
                                if condition == 'common':
                                    # A matched first answer is billed once per hypothetical
                                    # session. Only compiler feedback can change the retry.
                                    first = tuple(trace[0][k] for k in ('answer', 'inputs', 'outputs'))
                                row = dict(version='29' if cc==versions[0] else '30',
                                           compiler=digest(cc), condition=condition, task=task,
                                           seed=seed, trace=trace)
                                rows.append(row)
                                print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
                                print(len(rows), condition, task, row['version'], [x['outcome'] for x in trace], flush=True)
            finally:
                runner.stdin.close()
            if runner.wait():
                raise RuntimeError('offline inference failed')
    print(json.dumps(summary(rows)))


if __name__ == '__main__':
    main()
