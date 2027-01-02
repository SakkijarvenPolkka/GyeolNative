"""Check proof of a closed block independently of the visible binding stack."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix, dev_command, dev_success

# The names from scale.py share the same starting bucket in the inline
# table. Even its longest probe chain must retain exact scope information.
NAMES = ('probe361 probe14988 probe48200 probe53590 probe97129 probe112507 '
         'probe117346 probe165736 probe200709 probe205548 probe244150 probe253938 '
         'probe258777 probe292540 probe293079 probe332352 probe337191 probe346979 '
         'probe380742 probe385581').split()


def run(work, compiler, reference):
    unit, output = work/'scope.gy', work/('unexpected'+suffix)
    counts = dict(passed=0, diagnostics=0, referenceDiagnostics=0, noArtifact=0, values=0)

    def cli(tool, *args, status=1):
        return json.loads(invoke(dev_command(tool, *args) if tool == compiler else [tool, *args], work, status).stdout)

    def reject(marked, expected):
        # Mark only the offending uses, including adjacent statements.
        pieces = marked.encode().split(b'|')
        assert len(pieces) == 1+2*len(expected)
        raw, spans = pieces[0], []
        for name, tail in zip(pieces[1::2], pieces[2::2]):
            spans.append(dict(start=len(raw), end=len(raw)+len(name)))
            raw += name+tail
        unit.write_bytes(raw)
        args = ['check', unit, '--json', '--fix-suggestions']
        errors = cli(compiler, *args)['diagnostics']
        assert len(errors) == len(expected), errors
        for error, span, (code, hint) in zip(errors, spans, expected):
            assert error['code'] == code and error['span'] == span, error
            assert error['offset'] == span['start'], error
            assert (hint in error.get('hint', '') if hint else 'hint' not in error), error
        if reference:
            old = cli(reference, *args)['diagnostics']
            assert len(old) == len(errors), old
            for before, after in zip(old, errors):
                assert dict(before, hint=None) == dict(after, hint=None), (before, after)
                if 'hint' in before:
                    assert before == after, (before, after)
            counts['referenceDiagnostics'] += len(old)
        assert cli(compiler, *args[:-1]) == errors[0]
        assert cli(compiler, 'build', unit, '-o', output) == errors[0]
        assert not output.exists() and unit.read_bytes() == raw
        counts['passed'] += 1
        counts['diagnostics'] += len(errors)
        counts['noArtifact'] += 1

    expired = ('S303', 'out of scope')
    unknown = ('S303', None)
    reject('fn main()->i64{if true{let x=1;}let y=|x|;return 0;}fn other()->i64{return |x|;}',
           [expired, unknown])
    reject('struct Row{value:i64}fn main()->i64{if true{let local=42;}let a=|local|;'
           'let b=|local|();let r=Row(1);let c=r.|local|;let d=|missing|;return 0;}',
           [expired, ('S306', None), ('S329', None), unknown])
    reject('fn main()->unit{if true{builder b;}let a=finish(|b|);let c=finish(|missing|);let d=|unknown|;}',
           [('S327', 'out of scope'), ('S327', None), unknown])
    reject('fn main()->i64{let a=bytes(2);return |byte_slice|(a,0,1);}', [('S334', 'byte view')])
    reject('struct Bag{items:vec[i64]}fn main()->i64{vec x:i64;'
           'for j in 0..2{let saved=Bag(|x|);}return 0;}', [('S334', 'outer owner')])
    reject('fn main()->i64{let one=bytes(1);if true{let two=byte_slice(one,0,1);|one|=two;}return 0;}',
           [('S304', 'cannot be reassigned')])

    # Each reference outside the block extends the recorded lifetime of
    # its own name, even for the last entries in the collision cluster.
    prefix = 'fn main()->i64{if true{'+''.join(f'let {n}={i};' for i, n in enumerate(NAMES))
    for name in NAMES:
        reject(prefix+'}return |'+name+'|;}', [expired])
    unit.write_bytes((prefix+'return '+'+'.join(NAMES)+';}return 0;}').encode())
    live = work/('live'+suffix)
    assert cli(compiler, 'check', unit, '--json', status=0) == dev_success()
    assert cli(compiler, 'build', unit, '-o', live, status=0) == dev_success()
    if reference:
        old = work/('reference'+suffix)
        assert cli(reference, 'build', unit, '-o', old, status=0) == {'ok': True}
        assert old.read_bytes() == live.read_bytes()
    assert invoke([live], work).stdout.splitlines() == [b'190']
    counts['passed'] += 1
    counts['values'] += 1
    return counts


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    parser.add_argument('--reference', type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(dir=root/'build', prefix='scope-controls-') as directory:
        print(json.dumps(dict(host=host, **run(Path(directory), args.compiler.resolve(),
                                               args.reference.resolve() if args.reference else None))))
