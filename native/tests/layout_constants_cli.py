"""Host-neutral checks of the inspect output and GNU as include writer."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import layout_constants as cli
from variants import cc, host, invoke, root, suffix


def expected():
    # Compare the public example with this separate layout calculation.
    values = {}
    records = [
        ('Packet', [('tag', 1, 0), ('flags', 2, 0), ('length', 4, 0),
                    ('sample', 8, 0), ('crc', 1, 0)]),
        ('Marker', [('code', 1, 0), ('value', 4, 16), ('tail', 2, 0)]),
    ]
    for record, fields in records:
        top, end = 1, 0
        for field, width, offset in fields:
            top = max(top, width)
            begin = offset or (end + width - 1) // width * width
            assert end <= begin and begin % width == 0
            values[f'GYEOL_OFFSET_{record}_{field}'.upper()] = begin
            end = begin + width
        values['GYEOL_ALIGN_'+record.upper()] = top
        values['GYEOL_SIZE_'+record.upper()] = (end + top - 1) // top * top
    return ''.join(f'.equiv {key}, {values[key]}\n' for key in sorted(values)).encode()


if __name__ == '__main__':
    with TemporaryDirectory(dir=root/'build', prefix='layout-cli-') as temp:
        cli.work = work = Path(temp)
        cli.writer = work/('layout-constants'+suffix)
        invoke([cc, 'dev', 'check-many', *cli.sources, '--json'], work)
        invoke([cc, 'dev', 'build-many', '-o', cli.writer, *cli.sources], work)
        cli.check(b'NEW.inc' in invoke([cli.writer, '--help'], work).stdout, 'help')
        cli.check(b'usage' in invoke([cli.writer], work, 2).stderr, 'missing arguments')
        for target in ('linux-x64', 'windows-x64'):
            report = cli.inspect(cli.fixture, target=target)
            name = target + '.inc'
            artifact = cli.export(report, name)
            cli.check(artifact == expected(), (artifact, expected()))
            cli.export(report, name, b'output already exists')
        cli.malformed(report)
        cli.boundaries()
    print(json.dumps(dict(passed=cli.checks, host=host, targets=2)))
