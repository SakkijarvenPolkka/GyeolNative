"""Prove, break, compare and time a Gyeol replacement for Pillow's rgbA2rgba."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
NAME = 'pillow_premultiply'
FINAL = 'shr_words(add_wrap(shr_words(t,8),t),8)'
# Each edit is a plausible slip. Values are the first counterexample: c, a, actual, expected.
SLIPS = {
    'round_with_127': ('splat(128)', 'splat(127)', (128, 1, 0, 1)),
    'divide_by_256': (FINAL, 'shr_words(t,8)', (213, 3, 2, 3)),
    'no_rounding': ('splat(128)', 'splat(0)', (0, 1, 0, 1)),
    'alpha_scaled_by_254': ('lane(3,255)', 'lane(3,254)', (0, 128, 127, 128)),
}


def run(*args, ok=True):
    result = subprocess.run([str(v) for v in args], capture_output=True, text=True, timeout=120)
    if (result.returncode == 0) != ok:
        raise SystemExit(f'{args}\n{result.stdout}{result.stderr}')
    return result.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gyeol', type=Path, default=HERE.parent / 'build/gyeol-linux-x64')
    parser.add_argument('--cc', default='gcc')
    parser.add_argument('--opt', default='-O3')
    parser.add_argument('--samples', type=int, default=0, help='timing samples per row width')
    parser.add_argument('--out', type=Path, required=True, help='new output directory')
    args = parser.parse_args()
    gyeol = args.gyeol.resolve()
    args.out.mkdir(parents=True)
    source = (HERE / (NAME + '.gy')).read_text('ascii')

    good = args.out / NAME
    for command, suffix in (('object', '.o'), ('header', '.h'), ('proof', '.json')):
        run(gyeol, command, HERE / (NAME + '.gy'), '-o', good.with_suffix(suffix))
    proof = json.loads(good.with_suffix('.json').read_text())['exports'][0]
    assert proof['arithmetic'] == 'exhaustive' and proof['spec']['casesPerPath'] == 65536
    report = {'proof': {k: proof['proof'][k] for k in ('bytes', 'instructions', 'stackBytes')},
              'casesPerPath': 65536, 'rejected': {}}

    for slip, (old, new, first) in SLIPS.items():
        assert source.count(old) == 1
        bad = args.out / (slip + '.gy')
        bad.write_text(source.replace(old, new), 'ascii')
        output = args.out / (slip + '.o')
        error = json.loads(run(gyeol, 'object', bad, '-o', output, ok=False))
        failure = error['contractFailure']
        assert error['code'] == 'S324' and not output.exists()
        assert tuple(failure[k] for k in ('c', 'a', 'actual', 'expected')) == first, failure
        report['rejected'][slip] = dict(zip(('c', 'a', 'actual', 'expected'), first))

    exe = args.out / 'compare'
    run(args.cc, '-std=gnu11', args.opt, '-Wall', '-Wextra', '-Werror', '-I', args.out,
        HERE / (NAME + '.c'), good.with_suffix('.o'), '-o', exe)
    report['compare'] = json.loads(run(exe, args.samples))
    json.dump(report, sys.stdout, indent=2)
    print()


if __name__ == '__main__':
    main()
