"""Native Windows replay of the exact input family from the two-target audit."""
from pathlib import Path
from random import Random
import argparse
import collections
import json
import os
import sys
import subprocess
sys.path.insert(0, str(Path(__file__).resolve().parent))
import invariant_differential as suite
import f32_scalar as single


def invoke(root, args):
    p = subprocess.run([str(x) for x in args], cwd=root, timeout=15,
                       stdin=subprocess.DEVNULL, capture_output=True)
    return p.returncode, p.stdout.decode(), p.stderr.decode()


def main():
    if os.name != 'nt' or not __debug__:
        raise SystemExit('Run Windows native Python without -O')
    parser = argparse.ArgumentParser(description=__doc__)
    for label in ('base', 'candidate', 'out', 'audit'):
        parser.add_argument('--' + label, type=lambda p: Path(p).resolve(), required=True)
    args = parser.parse_args()
    suite.single, suite.double = single, single.double
    original = json.loads(args.audit.read_bytes())
    assert original['ok'] and not original['failures'] and original['extended']
    rng = Random(original['seed'])
    cases = suite.specimens(rng, original['extended'])
    text = suite.module(cases)
    assert suite.digest(text.encode()) == original['sourceSha256']
    dest = args.out
    dest.mkdir(parents=True)
    src = dest/'module.gy'
    src.write_bytes(text.encode())
    tools = {'base': args.base, 'candidate': args.candidate}
    results = dict(seed=original['seed'], sourceSha256=original['sourceSha256'],
                   auditSha256=suite.digest(args.audit.read_bytes()), images={}, errors=[],
                   tools={key:suite.digest(path.read_bytes()) for key,path in tools.items()})
    for key, tool in tools.items():
        exe = dest/(key+'.exe')
        rc, out, err = invoke(dest, [tool, 'dev', 'build', src.name, '-o', exe.name, '--target', 'windows-x64'])
        assert not rc and not err, (rc, out, err)
        report = json.loads(out)
        assert report['ok'] and report['mode'] == 'development' and report['certified'] is False
        results['images'][key] = suite.digest(exe.read_bytes())
    assert results['images'] == original['images']['windows-x64'], results
    outcomes = collections.Counter()
    for k, case in enumerate(cases):
        for n, a, b in suite.domain(case, rng):
            rc, out, err = suite.expected(text, case, n, a, b)
            argv = [k, n, a, b]
            want = (rc, out.replace('\n', os.linesep), err)
            got = {key:invoke(dest,[dest/(key+'.exe'), *argv]) for key in tools}
            actual = got['candidate']
            correct = (got['base'] == actual and actual[:2] == want[:2] and
                       (actual[2].startswith(err) if err else not actual[2]))
            sample = dict(label=case['label'], argv=argv, expected=want, actual=got)
            suite.trace(dest/'outputs.jsonl', sample)
            if not correct:
                results['errors'].append(sample)
            outcomes[err[:4] if rc else 'complete'] += 1
    results.update(ok=not results['errors'], outcomes=dict(outcomes), cases=sum(outcomes.values()))
    suite.record(dest/'summary.json', results)
    print(json.dumps({k:v for k,v in results.items() if k!='errors'}))
    assert dict(outcomes) == original['runtime'] and results['ok'], results['errors'][:2]


if __name__ == '__main__':
    main()
