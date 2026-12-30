"""Compare hosted builds across the compact function-ID boundary.

Use a released serial issuer and enough capacity for four workers.
The existing independent observer must see both complete rounds.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from parallel_codegen_g07 import LIN, WIN, command, digest, execute, result, same
from parallel_observer_g07 import observed, orders, require
from variants import host


def program(count):
    # The heap order keeps every function reachable. Unequal weights
    # distinguish the left and right subtrees even when x is zero.
    for i in range(1, count+1):
        name = 'main' if i == 1 else f'f{i}'
        if 2*i > count:
            body = f'if x<0{{return {i}-x;}}return {i}+x;'
        else:
            right = f'+2*f{2*i+1}(x)' if 2*i < count else ''
            body = f'return f{2*i}(x){right}+{i};'
        yield f'fn {name}(x:i64)->i64{{{body}}}\n'


def expected(count, x):
    # A node is counted twice for each right edge on the path from
    # the root. Its binary index encodes that path after the leading 1.
    return sum((i + (abs(x) if i > count//2 else 0)) << (i.bit_count()-1)
               for i in range(1, count+1))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--reference', type=Path, required=True)
    cli.add_argument('--compiler', type=Path, required=True)
    cli.add_argument('--out', type=Path, required=True)
    cli.add_argument('--functions', type=int, default=70_000)
    args = cli.parse_args()
    if args.functions < 4:
        cli.error('at least four functions are needed for four workers')
    ref = args.reference.resolve(strict=True)
    cc = args.compiler.resolve(strict=True)
    root = args.out.resolve()
    root.mkdir(parents=True)
    inputs = {x: expected(args.functions, x) for x in (-19, 0, 2, 137)}
    source = ''.join(program(args.functions)).encode('ascii')
    path = 'module.gy'
    (root/path).write_bytes(source)
    report = dict(host=host, functions=args.functions, source=digest(source),
                  reference=digest(ref.read_bytes()), compiler=digest(cc.read_bytes()), cases=[])
    for target in (LIN, WIN):
        original = target+'-serial.exe'
        result(execute(command(ref, 'build', [path], target, output=original), root))
        baseline = (root/original).read_bytes()
        for jobs in range(1, 5):
            folder = root/f'{target}-{jobs}'
            folder.mkdir()
            (folder/path).write_bytes(source)
            proc, children = observed(command(cc, 'build', [path], target, jobs), folder)
            row = dict(target=target, jobs=jobs, workers=children, exit=proc.returncode)
            report['cases'].append(row)
            try:
                result(proc)
                image = folder/'image.exe'
                data = image.read_bytes()
                same(data, baseline, (target, jobs))
                row['sha256'] = digest(data)
                if target == host:
                    for x, wanted in inputs.items():
                        run = execute([image, str(x)], folder)
                        require(run.returncode == 0 and not run.stderr and int(run.stdout) == wanted,
                                (target, jobs, x, wanted, run.stdout, run.stderr))
                    row['outputs'] = inputs
                row['orders'] = orders(children, jobs, 2)
                print(json.dumps(row), flush=True)
            finally:
                (root/'report.json').write_text(json.dumps(report, indent=2)+'\n', encoding='utf8')
    print(json.dumps(dict(passed=len(report['cases']), host=host, functions=args.functions,
                          source=report['source'], workers=[len(r['workers']) for r in report['cases']])))


if __name__ == '__main__':
    main()
