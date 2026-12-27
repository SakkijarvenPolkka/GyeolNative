"""Check the bootstrap startup relocation recognizer against assembly labels."""
import json
from pathlib import Path
from shutil import copyfile
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix


def rebuild(issuer, source, out, error=False):
    assert not out.exists()
    p = invoke([issuer, 'rebuild-seed', '-o', out], source, int(error), timeout=120)
    status = json.loads(p.stdout)
    if error:
        assert status.get('code') == 'S508' and not out.exists(), status
    else:
        assert status == {'ok': True} and out.is_file(), status
    return out


def main():
    with TemporaryDirectory(prefix='template-', dir=root/'build') as tmp:
        tree = Path(tmp)
        for listing in ('seed/sources.txt', 'platform/inputs.txt'):
            for name in [listing] + (root/listing).read_text('ascii').splitlines():
                out = tree/name
                assert out.resolve().is_relative_to(tree)
                out.parent.mkdir(exist_ok=True, parents=True)
                copyfile(root/name, out)
        seed = rebuild(cc, tree, tree/('issuer'+suffix))
        code = tree/'host/program.gya'
        original = code.read_bytes()
        # Keep every existing trap entry fixed. Moving a trap changes the
        # call displacements in the core emitted by the *previous* issuer.
        marker = b'on all\nlabel collection-storage\n'
        assert original.count(marker) == 1
        # An extra real reference must be discovered irrespective of its
        # position and register. This path ends at the storage trap.
        code.write_bytes(original.replace(marker, marker+b'  addr rax argv-store\n'))
        more = rebuild(seed, tree, tree/('more'+suffix))
        assert more.read_bytes() != seed.read_bytes()
        again = rebuild(more, tree, tree/('again'+suffix))
        assert again.read_bytes() == more.read_bytes()

        # Also move the fault gates. Compare the complete rebuilt seed
        # after both issuers have the same runtime labels. Its host must
        # already match the earlier generation before that convergence.
        entry = b'  lea r15 rsp -524288\n'
        assert original.count(entry) == 1
        code.write_bytes(original.replace(entry, entry+b'  addr rax argv-store\n'))
        early = rebuild(seed, tree, tree/('early'+suffix))
        current = rebuild(early, tree, tree/('current'+suffix))
        repeat = rebuild(current, tree, tree/('repeat'+suffix))
        assert current.read_bytes() == repeat.read_bytes()
        a, b = early.read_bytes(), current.read_bytes()
        core = int.from_bytes(a[680:684], 'little')
        assert 4096 < core < len(a) and a[:core] == b[:core]

        # A wide literal may contain a byte sequence resembling a RIP
        # reference. Accept one outside the sliding regions. Reject the
        # template if there would be an extra, unrecorded patch site.
        seen = []
        for pos, prefix in enumerate((b'\xff\x15', b'\x4c\x8d\x0d')):
            for ambiguous in (False, True):
                disp = (16 if ambiguous else 128) << 20
                literal = (prefix+disp.to_bytes(4, 'little')).ljust(8, b'\x01')
                instruction = f'  imm rax {int.from_bytes(literal, "little")}\n'.encode()
                # Explicitly isolate ELF as well. A shared ambiguous literal
                # would otherwise stop in the first PE assembly.
                for selector in ('all', 'linux'):
                    block = f'on {selector}\n'.encode()+instruction+b'on all\n'
                    code.write_bytes(original.replace(marker, marker+block))
                    out = tree/(f'literal-{selector}-{pos}-{ambiguous}'+suffix)
                    rebuild(seed, tree, out, error=ambiguous)
                    seen.append(ambiguous)
        code.write_bytes(original)

        # A missing genuine site must also stop the rebuild.
        unit = tree/'src/host_data.gy'
        raw = unit.read_bytes()
        op = b'op == 141'
        assert raw.count(op) == 1
        unit.write_bytes(raw.replace(op, b'op == 140'))
        changed = rebuild(cc, tree, tree/('no-lea'+suffix))
        unit.write_bytes(raw)
        rebuild(changed, tree, tree/('missing'+suffix), error=True)
        print(json.dumps(dict(host=host, passed=4+len(seen), ambiguous=sum(seen), missing=1)))


if __name__ == '__main__':
    main()
