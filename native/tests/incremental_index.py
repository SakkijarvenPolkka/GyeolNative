"""Verify fixed-array decisions, caller edits and trap sites in GIC2 snapshots."""
import argparse
import json
from pathlib import Path
import re
from struct import unpack_from
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from incremental_graph_g03 import Audit
from incremental_policy import physical
from variants import cc


def verify(audit):
    audit.group('indices')
    both = ('main', 'pick')
    caller = ('main',)

    def run(label, argument, size, mask, expected, dirty, hit=False):
        helper = ('{var b=[7;' + str(size) + '];let k=x&' + str(mask) +
                  ';b[k]=13;return b[k]+b[x];}')
        source = ('fn main()->i64{return pick(' + argument + ');}'
                  'fn pick(x:i64)->i64' + helper)
        image = audit.trial(label, source, expected, dirty=dirty, hit=hit)
        records = physical(audit.cache, image)[1]
        # Read the private snapshot independently. An index decision never
        # grants permission to move the body, even when its sites all match.
        raw = audit.cache.read_bytes()
        header = unpack_from('<26Q', raw)
        table = 208 + header[6] + header[8] + header[9] + 16*header[10] + header[11]
        row = unpack_from('<18Q', raw, table+144)
        assert row[10:13] == (0, 0, 0), row
        tokens = re.findall(r'\w+|\S', helper)
        brackets = [i for i, token in enumerate(tokens) if token == '[' and tokens[i+1] == 'k']
        assert len(brackets) == 2
        # i64 array types encode the element count biased by four.
        wanted = [(site, 0, size+4, -41, 0) for site in brackets] if mask < size else []
        assert records == wanted, (label, records, wanted)
        return image

    original = run('cold', '1', 8, 7, 26, both)
    assert run('exact hit', '1', 8, 7, 26, (), True) == original
    run('shift absolute tokens', '2+3', 8, 7, 26, caller)
    run('dynamic load fails', '4+4', 8, 7, b'R007 ', caller)
    run('mask exceeds extent', '4+4', 8, 15, b'R007 ', both)
    run('unproven in range', '5', 8, 15, 26, caller)
    run('larger extent', '5', 16, 15, 26, both)
    run('different offset', '14+1', 16, 15, 26, caller)
    assert run('restore', '1', 8, 7, 26, both) == original
    return audit.passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', type=Path, default=cc)
    args = parser.parse_args()
    if not __debug__:
        raise SystemExit('Assertions required')
    with TemporaryDirectory() as directory:
        audit = Audit(args.compiler.resolve(strict=True), Path(directory))
        print(json.dumps(dict(passed=verify(audit))))


if __name__ == '__main__':
    main()
