"""Audit the P37 -> P38 Linux host handoff. Never used for application files.

Run after the native bootstrap. Re-issue each first image into disposable
storage to bind the files to their actual kind, issuer and source tree.
No part of this test writes to the bootstrap output or edits an ELF image.
"""
from hashlib import sha256
from pathlib import Path
from struct import unpack_from
from tempfile import TemporaryDirectory
import argparse
import json
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[1]
VERSION = '0.2.0-preview.38-dev'
# Public Linux release pins. No compiler output hashes are generated or reset here.
ISSUERS = {
    'full': ('gyeol-linux-x64', 'rebuild',
             '124c4221049d55dbf29ffd471dd16fd45ef22f4a35379e2e85dea374e1eba96f'),
    'seed': ('gyeol-seed-linux-x64', 'rebuild-seed',
             '425fff583f12f46e97ca009954719391424f1c3c5e9b1ebdaf3108e60f4b29b3'),
}
WORK = 13_381_632
# P37 reserves the extra word arena in its last LOAD. P38 maps pages on demand.
OLD = 79_691_776 + 86_671_360 * 8 - WORK
NEW = 36_704_256 - WORK


def require(ok, why):
    if not ok:
        raise ValueError(why)


def digest(data):
    return sha256(data).hexdigest()


def workspace(image, size):
    """Read the ELF64 program table independently of the native image writer."""
    require(len(image) >= 64 and image[:16] == b'\x7fELF\x02\x01\x01' + bytes(9), 'ELF64 LE')
    kind, machine, abi, entry, start, sh, flags, eh, width, count = unpack_from('<HHIQQQIHHH', image, 16)
    require((kind, machine, abi, entry, start, sh, flags, eh, width, count)
            == (3, 62, 1, 4096, 64, 0, 0, 64, 56, 6), 'Linux x64 host header')
    require(start + width * count <= len(image), 'truncated program table')
    writable = []
    end = 0
    for i in range(count):
        at = start + width * i
        ptype, perm, off, va, pa, files, mem, alignment = unpack_from('<II6Q', image, at)
        if i == 5:
            require((ptype, perm, off, va, pa, files, mem, alignment)
                    == (0x6474e551, 6, 0, 0, 0, 0, 0, 16), 'GNU stack')
            continue
        require(ptype == 1 and perm == (4, 5, 4, 5, 6)[i], 'LOAD permissions')
        require(va == pa and alignment == 4096 and va % alignment == off % alignment,
                'LOAD address or alignment')
        require(off + files <= len(image) and files <= mem and end <= va, 'LOAD bounds')
        end = va + mem
        if perm & 2:
            require((va, off, files, mem) == (WORK, 0, 0, size), 'workspace reservation')
            writable.append(at + 40)  # Elf64_Phdr.p_memsz
    require(writable == [328], 'unique workspace LOAD')
    return writable[0]


def first_pair(one, two):
    field = workspace(one, OLD)
    require(workspace(two, NEW) == field, 'field moved')
    # Compare the entire file, including all five unchanged bytes in p_memsz.
    require(one[:field] == two[:field] and one[field+8:] == two[field+8:], 'non-reservation byte')
    changed = [p for p in range(field, field + 8) if one[p] != two[p]]
    require(changed == [329, 330, 331], 'wrong delta')
    return dict(offset=field, changed=changed, expected=[OLD, NEW],
                observed=[unpack_from('<Q', data, field)[0] for data in (one, two)])


def audit_pair(role, issuer, one, two):
    require(sys.platform == 'linux' and role in ISSUERS, 'Linux host transition only')
    require(json.loads((ROOT/'docs/language.json').read_bytes())['version'] == VERSION, 'wrong successor')
    name, verb, pin = ISSUERS[role]
    require(digest(issuer.read_bytes()) == pin, 'wrong P37 issuer for ' + name)
    result = first_pair(one, two)
    # These are independent test copies. The real stages were made directly by Gyeol.
    with TemporaryDirectory(prefix='p37-issuer-') as folder:
        check = Path(folder)/role
        p = subprocess.run([issuer.resolve(), verb, '-o', check, '--target', 'linux-x64'],
                           cwd=ROOT, env={}, input=b'', capture_output=True, timeout=150)
        require(p.returncode == 0 and not p.stderr and json.loads(p.stdout) == {'ok': True},
                'independent reissue failed')
        require(check.read_bytes() == one, 'not the P37-issued ' + role + ' for this tree')
    return dict(result, issuer=pin, first=digest(one), second=digest(two))


def controls(one, two):
    """Mutate copies in memory only. Include common-mode malformed headers."""
    def flip(data, pos):
        bad = bytearray(data)
        bad[pos] ^= 1
        return bad
    def invalid():
        yield two, one
        yield one, one
        yield two, two
        yield one[:320], two[:320]
        yield one, two[:-1]
        yield one, two + b'\0'
        for pos in [0, 4, 16, 18, 32, 54, 56, 68, 288, 292, 296, 304, 312, 320, 336, 348]:
            yield flip(one, pos), flip(two, pos)
        for pos in [*range(328, 336), 327, 344, 4096, len(one)-1]:
            yield flip(one, pos), two
            yield one, flip(two, pos)
    rejected = 0
    for pair in invalid():
        try:
            first_pair(*pair)
        except ValueError:
            rejected += 1
            continue
        raise ValueError(f'accepted negative control {rejected}')
    return rejected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--issuer', type=Path, required=True, help='released P37 native/build directory')
    parser.add_argument('--stages', type=Path, required=True, help='full1..4, seed1..4, optimized')
    args = parser.parse_args()
    report = {}
    for role, (name, _, _) in ISSUERS.items():
        one, two, three, four = [(args.stages/f'{role}{i}').read_bytes() for i in range(1, 5)]
        row = audit_pair(role, args.issuer/name, one, two)
        require(two == three == four, role + ' changed after generation 2')
        if role == 'full':
            require(two == (args.stages/'optimized').read_bytes(), 'seed optimization mismatch')
        report[role] = dict(row, third=digest(three), fourth=digest(four), rejected=controls(one, two))
    print(json.dumps(report, sort_keys=True))


if __name__ == '__main__':
    main()
