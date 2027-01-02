"""Release labels are used as archive members, directories and Git tag names."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bootstrap'))
from package import release_version


def main():
    good = ['0.0.0', '0.2.0', '12.100.2048', '1.0.3-preview.9',
            '1.0.3-preview.10.2-dev', '1.0.3-rc.2', '1.0.3-rc.4.cert-dev.10']
    bad = [None, True, 1, [], {}, '', 'v0.2.0', '0.2', '2', '1.1.1.0',
           '0.2.00', '01.2.3', '1.02.3', '1.2.3-alpha', '1.2.3-rc.0',
           '1.2.3-rc.01', '1.2.3-rc.2.cert-dev.0', '1.2.3-preview.',
           '1.2.3-rc.3-dev', '1.2.3+metadata', '1.2.3 ', ' 1.2.3',
           '1.2.3\n', '1.2.3\x00', '../1.2.3', '1.2.3/../2.2.2',
           '1.2.3\\x', '1.２.3', '1a2b3']
    for label in good:
        if release_version(label) != label:
            raise RuntimeError(f'altered release label {label!r}')
    for label in bad:
        try:
            release_version(label)
        except ValueError:
            continue
        raise RuntimeError(f'invalid release label {label!r}')
    print(json.dumps(dict(ok=True, accepted=len(good), rejected=len(bad))))


if __name__ == '__main__':
    main()
