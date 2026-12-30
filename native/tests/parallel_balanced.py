"""Run the original G07 checks and a separate balanced order observation.

The original report stays untouched. Its only deferrable observation is
a change of completion order. The balanced module has to demonstrate that
change in this invocation, even when the original inputs already did.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from parallel_codegen_g07 import LIN, WIN, command, digest, execute, image_rows, result, same
from parallel_observer_g07 import observed, orders, require
from variants import host

ORDER = 'same input, same worker count and same round with different exit orders'
LEAVES = 8192
JOBS = (2, 3, 4)
TRIALS = 4


def program():
    """Sum weighted distances with a complete binary reduction tree in infix order."""
    # Adjacent pairs consist of a distance and an addition. Contiguous
    # function ranges thus contain much the same mix of operations.
    for node in range(1, 2*LEAVES):
        name = 'main' if node == LEAVES else f'f{node}'
        if node % 2:
            i = node//2
            w = 1 + i % 7
            body = f'if x<{i}{{return ({i}-x)*{w};}}return (x-{i})*{w};'
        else:
            step = (node & -node)//2
            body = f'return f{node-step}(x)+f{node+step}(x);'
        yield f'fn {name}(x:i64)->i64{{{body}}}\n'


def oracle():
    # A flat sum independent of the generated calls and child indices.
    return {x: sum(abs(x-i)*(1+i % 7) for i in range(LEAVES))
            for x in (-19, 0, LEAVES//2, LEAVES-1, 1 << 31)}


def run_image(image, answers):
    for x, wanted in answers.items():
        p = execute([image, str(x)], image.parent)
        require(p.returncode == 0 and not p.stderr and p.stdout.strip() == str(wanted).encode(),
                (image, x, wanted, p.returncode, p.stdout, p.stderr))


def original(doc, code, compiler, reference):
    """Propagate every failure and any other gap in the original suite."""
    require(doc['testFiles'] == {name: digest((HERE/name).read_bytes()) for name in
            ('parallel_codegen_g07.py', 'parallel_observer_g07.py')}, 'G07 sources changed')
    summary = doc['summary']
    missing = [] if doc['orderChanges'] else [ORDER]
    status = 'incomplete' if missing else 'passed'
    rows = doc['cases']
    require(doc['host'] == host and doc['candidate'] == compiler and doc['reference'] == reference,
            'different host or compiler in original G07')
    require(code == (2 if missing else 0) and doc['status'] == status and 'error' not in doc,
            (code, summary))
    require(doc['notRun'] == missing and len(rows) >= 103 and
            len({row['key'] for row in rows}) == len(rows) and
            all(row['status'] == 'passed' for row in rows), summary)
    require(summary == dict(status=status, passed=len(rows), failed=0, notRun=missing), summary)
    return dict(exit=code, summary=summary, changes=len(doc['orderChanges']))


def compare(folder, compiler, target, jobs, source, baseline, answers, row):
    folder.mkdir()
    path = 'module.gy'
    (folder/path).write_bytes(source)
    args = command(compiler, 'build', [path], target, jobs)
    if jobs is None:
        p = execute(args, folder)
    else:
        p, workers = observed(args, folder)
        row['workers'] = workers
        row['orders'] = orders(workers, jobs, 2)
    result(p)
    image = folder/'image.exe'
    data = image.read_bytes()
    row['sha256'] = digest(data)
    if baseline is not None:
        same(data, baseline, folder.name)
    if target == host:
        run_image(image, answers)
        row['executions'] = len(answers)
    row['matched'] = True
    return data


def balanced(root, cc, ref, report):
    source = ''.join(program()).encode('ascii')
    answers = oracle()
    rows = report['trials']
    report.update(source=digest(source), functions=2*LEAVES-1, answers=answers)
    groups = defaultdict(list)
    for target in (LIN, WIN):
        control = {}
        report['serial'][target] = control
        baseline = compare(root/(target+'-reference'), ref, target, None, source, None, answers, control)
        _, starts, ends = image_rows(baseline, report['functions'])
        sizes = [b-a for a, b in zip(starts, ends)]
        # Report equal-count slices of the serial image. The compiler
        # selects its own cuts and does not consume these measurements.
        control.update(largestBody=max(sizes), totalBodyBytes=sum(sizes),
                       slices={j: [sum(sizes[i*len(sizes)//j:(i+1)*len(sizes)//j])
                                   for i in range(j)] for j in JOBS})
        for jobs in JOBS:
            for trial in range(TRIALS):
                row = dict(target=target, jobs=jobs, trial=trial)
                rows.append(row)
                compare(root/f'{target}-{jobs}-{trial}', cc, target, jobs, source, baseline, answers, row)
                for phase, order in enumerate(row['orders']):
                    groups[target, jobs, phase].append(order)
    # The source is fixed. Never pool different targets, job counts,
    # phases, hosts, runs or the permutations from the original corpus.
    for (target, jobs, phase), trials in sorted(groups.items()):
        require(len(trials) == TRIALS, (target, jobs, phase, trials))
        valid = [tuple(t) for t in trials if t is not None]
        report['groups'].append(dict(target=target, jobs=jobs, phase=phase,
                                     orders=trials, usable=len(valid), changed=len(set(valid)) > 1))
    require(len(groups) == 2*len(JOBS)*2, 'missing phase')
    return sum(g['changed'] for g in report['groups'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', required=True, type=Path)
    parser.add_argument('--compiler', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--objdump', default='objdump')
    args = parser.parse_args()
    require(__debug__, 'run with assertions enabled')
    ref = args.reference.resolve(strict=True)
    cc = args.compiler.resolve(strict=True)
    out = args.out.resolve()
    require(not out.exists(), 'use a new output directory')
    report = dict(host=host, compiler=digest(cc.read_bytes()), reference=digest(ref.read_bytes()),
                  status='failed', serial={}, trials=[], groups=[])
    run = subprocess.run([sys.executable, '-I', '-B', '-S', HERE/'parallel_codegen_g07.py',
                          '--compiler', cc, '--reference', ref, '--out', out, '--objdump', args.objdump])
    raw = (out/'report.json').read_bytes()
    report['original'] = original(json.loads(raw), run.returncode, report['compiler'], report['reference'])
    report['original']['sha256'] = digest(raw)
    print(json.dumps(dict(originalG07=report['original'])), flush=True)
    folder = out/'balanced'
    folder.mkdir()
    try:
        changes = balanced(folder, cc, ref, report)
        report['changes'] = changes
        report['status'] = 'passed' if changes else 'incomplete'
    finally:
        with (out/'balanced.json').open('x', encoding='utf8', newline='\n') as f:
            json.dump(report, f, indent=2)
            f.write('\n')
        print(json.dumps(dict(balancedG07=dict(status=report['status'], source=report.get('source'),
              serial=report['serial'], groups=report['groups'], changes=report.get('changes'),
              matched=sum(r.get('matched', False) for r in report['trials']),
              executions=sum(r.get('executions', 0) for r in report['trials'])))), flush=True)
    if not changes:
        print('Balanced G07 incomplete: '+ORDER, file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
