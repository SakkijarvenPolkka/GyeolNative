"""NMH mutation controls. A loss of coverage and a wrong value must fail differently."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from metamorphic_mutations import snapshot, digest
from variants import cc, copy_compiler, invoke, root, suffix

# Mutate isolated sources only. The first removes cursor sharing for loads.
# The second incorrectly treats the induction variable as a stable input.
PROBES = [
    ('access', 'loop_affine.gy',
     'let owner:i64 = ir_node(access.left).data;',
     'if access.op == IR_LD { return 0; }'),
    ('invariants', 'allocator.gy',
     'let arg:IRInst = ir_node(ins.left);',
     'if arg.op == IR_READ && arg.data == h.counter { return true; }'),
]


def gate(exe, kind):
    cmd = [sys.executable, '-I', '-B', '-S', root/'tests'/('nmh_f32_'+kind+'.py'), '--compiler', exe]
    if kind == 'access':
        cmd.append('--require-reuse')
    proc = subprocess.run(cmd, cwd=root, capture_output=True, timeout=70)
    assert not proc.stderr, (kind, proc.returncode, proc.stderr[:512])
    reply = json.loads(proc.stdout)
    return proc.returncode, reply


def controls(home, compiler):
    before = snapshot(root)
    issuer = digest(compiler)
    observations = []
    for kind, source, marker, injection in PROBES:
        code, base = gate(compiler, kind)
        assert code == 0 and not base['failures'] and not base['missing']
        folder = home/kind
        copy_compiler(folder)
        path = folder/'src'/source
        raw = path.read_bytes()
        assert raw.count(marker.encode()) == 1
        mutated = folder/('mutant'+suffix)
        try:
            path.write_bytes(raw.replace(marker.encode(), (marker+'\n        '+injection).encode()))
            assert [k for k, v in snapshot(folder).items() if v != before[k]] == ['src/'+source]
            invoke([compiler, 'rebuild', '-o', mutated], folder)
            assert digest(mutated) != issuer
            code, reply = gate(mutated, kind)
            assert code == 1, (kind, code, reply)
            if kind == 'access':
                assert reply['semantics'] == base['semantics']
                assert 'product' in reply['missing'] and 'cached' not in reply['missing']
                assert 'product missing four lanes' in reply['failures']
                witness = reply['missing']
            else:
                errors = [row for row in reply['failures'] if isinstance(row, list)
                          and len(row) == 5 and row[0] == 'counter' and row[1] > 1
                          and row[3] != row[4]]
                assert errors, reply
                witness = errors[0]
        finally:
            path.write_bytes(raw)
            assert snapshot(root) == snapshot(folder) == before and digest(compiler) == issuer
        restored = folder/('restored'+suffix)
        invoke([compiler, 'rebuild', '-o', restored], folder)
        assert digest(restored) == issuer
        after, clean = gate(restored, kind)
        assert after == 0 and clean == base
        observations.append(dict(suite=kind, mutant=digest(mutated), restored=issuer,
                                 exits=[0, code, after], witness=witness))
    return dict(passed=len(observations), unchanged=True, evidence=observations)


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('Run with assertions enabled')
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--compiler', type=Path, default=cc)
    args = cli.parse_args()
    with TemporaryDirectory(prefix='nmh-mutants-', dir=root/'build') as tmp:
        print(json.dumps(controls(Path(tmp), args.compiler.resolve())))
