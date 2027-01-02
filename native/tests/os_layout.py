"""Compare x64 Gyeol firmware consumers with C11 layouts. See os_layout.md."""
from difflib import unified_diff
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple
import argparse
import json
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from efi_pages import driver, examples
from freestanding import efi
from variants import cc, host, invoke, root, suffix, win, dev_success

source = root/'tests/os_layout_oracle.c'
snapshot = root/'tests/os_layout_x64.txt'


class Layout(NamedTuple):
    size: int
    align: int
    fields: dict

    def put(self, data, field, value, base=0):
        offset, width = self.fields[field]
        start = base + offset
        assert 0 <= start <= len(data) - width, (field, start, len(data))
        data[start:start+width] = value.to_bytes(width, 'little')


def layouts(text):
    """Read a complete partition of every record, including implicit holes."""
    records = {}
    current = None
    cursor = 0
    for line in text.splitlines():
        name, x, y = line.split()
        a, b = int(x), int(y)
        if not line.startswith(' '):
            assert not current or cursor == current.size, (current, cursor)
            assert name not in records and a > 0 and b in (1, 2, 4, 8) and not a % b, line
            current = records[name] = Layout(a, b, {})
            cursor = 0
        else:
            assert current and a == cursor and b > 0 and a+b <= current.size, line
            if name != '-':
                assert name not in current.fields, line
                current.fields[name] = (a, b)
            cursor += b
    assert current and cursor == current.size, (current, cursor)
    return records


def check_c(work, options, expected, records):
    """Regenerate using a host C driver, or check the actual UEFI target without linking."""
    extra = []
    if options.edk2:
        inc = options.edk2.resolve()/'MdePkg/Include'
        if not (inc/'Uefi.h').is_file():
            raise ValueError('expected an EDK II checkout containing MdePkg/Include/Uefi.h')
        if options.msvc:
            extra = ['/DOS_LAYOUT_EDK2', '/I'+str(inc/'X64'), '/I'+str(inc)]
        else:
            extra = ['-DOS_LAYOUT_EDK2', '-fshort-wchar', '-isystem', inc/'X64', '-isystem', inc]
    if options.zig:
        # The firmware target has no stdio or host runtime. Compile every
        # C fact as a static assertion, including each record's array stride.
        unit = work/'check_uefi.c'
        lines = ['#define OS_LAYOUT_TYPES_ONLY', '#include "os_layout_oracle.c"']
        def require(expr, value):
            lines.append(f'_Static_assert({expr} == {value}, "{expr}");')
        for name, row in records.items():
            require(f'sizeof({name})', row.size)
            require(f'_Alignof({name})', row.align)
            for member, (offset, width) in row.fields.items():
                require(f'offsetof({name}, {member})', offset)
                require(f'sizeof((({name} *)0)->{member})', width)
        unit.write_bytes(('\n'.join(lines)+'\n').encode('ascii'))
        obj = work/'check_uefi.obj'
        subprocess.run([options.zig.resolve(), 'cc', '-target', 'x86_64-uefi-msvc',
                        '-std=c11', '-ffreestanding', '-nostdlib', '-nostdlibinc', '-Werror',
                        '-I', source.parent, *extra, '-c', unit, '-o', obj],
                       cwd=work, check=True, timeout=90)
        assert obj.read_bytes()[:2] == b'\x64\x86', 'expected x64 COFF'
        return 'x86_64-uefi-msvc'
    exe = work/('oracle'+suffix)
    if options.msvc:
        cmd = ['cl.exe', '/nologo', '/std:c11', '/O2', *extra, source, '/Fe'+str(exe)]
    else:
        cmd = [options.cc, '-std=c11', '-Wall', '-Wextra', '-Werror', '-O2', *extra, source, '-o', exe]
    subprocess.run(cmd, cwd=work, check=True, timeout=90, stdout=sys.stderr)
    actual = invoke([exe], work).stdout.decode('ascii').replace('\r\n', '\n')
    if expected != actual:
        diff = unified_diff(expected.splitlines(), actual.splitlines(), snapshot.name, source.name, lineterm='')
        raise AssertionError('C layout mismatch\n'+'\n'.join(diff))
    return 'host-c11'


def compile_unit(work, name, units, firmware=False):
    output = work/(name+('.efi' if firmware else suffix))
    flags = ['--target', 'uefi-x64'] if firmware else []
    many = len(units) > 1
    check = ['check-many' if many else 'check', *units, '--json']
    build = ['build-many', '-o', output, *units] if many else ['build', *units, '-o', output]
    for args in (check, build):
        info = json.loads(invoke([cc, 'dev', *args, *flags], work).stdout)
        assert info == dev_success(), (args, info)
    if firmware:
        efi(output.read_bytes())
    return output


def header_cases(work, records):
    # Exercise the example itself. Only change the entry name so a hosted
    # caller can give it a live allocation instead of a firmware address.
    example = examples/'efi.gy'
    compile_unit(work, 'header', [example], firmware=True)
    source_text = example.read_text('utf8')
    assert source_text.count('fn main(') == 1
    probe = work/'header.gy'
    probe.write_bytes((source_text.replace('fn main(', 'fn from_firmware(') + """
@unsafe fn main()->i64 {
    let data=stdin_bytes();
    return from_firmware(1,addr(data));
}
""").encode())
    exe = compile_unit(work, 'header', [probe])
    header, table = records['EFI_TABLE_HEADER'], records['EFI_SYSTEM_TABLE']
    offset, width = table.fields['Hdr']
    assert width == header.size
    signature = int.from_bytes(b'IBI SYST', 'little')
    invalid = -(1 << 63) + 2
    cases = [(signature, header.size, 0), (signature, table.size, 0),
             (signature, 1 << 31, 0), (signature, header.size-1, invalid),
             (signature, 0, invalid), (signature ^ (1 << 56), table.size, invalid)]
    for sig, size, expected in cases:
        image = bytearray([0xa5] * table.size)
        header.put(image, 'Signature', sig, offset)
        header.put(image, 'HeaderSize', size, offset)
        # Reading either neighbor instead of the 32-bit HeaderSize reverses the answer.
        for field in ('Revision', 'CRC32'):
            header.put(image, field, 0 if size >= header.size else table.size, offset)
        actual = invoke([exe], work, raw=image).stdout.splitlines()
        assert actual == [str(expected).encode()], (sig, size, expected, actual)
    return len(cases)


def descriptor_cases(work, records):
    allocator = examples/'pages.gy'
    compile_unit(work, 'loader', [allocator, examples/'efi-services.gy', examples/'efi-pages.gy'], firmware=True)
    unit = work/'os_map.gy'
    unit.write_bytes(driver.encode())
    exe = compile_unit(work, 'os_map', [allocator, unit])
    row = records['EFI_MEMORY_DESCRIPTOR']
    page = 4096
    high = (1 << 32) + page

    def descriptor(stride, kind, physical, count, flags):
        # Leave both the implicit hole after Type and any extension bytes
        # nonzero. VirtualStart is a valid page distinct from PhysicalStart.
        data = bytearray([0xa5] * stride)
        for key, value in [('Type', kind), ('PhysicalStart', physical), ('VirtualStart', 9*page),
                           ('NumberOfPages', count), ('Attribute', flags)]:
            row.put(data, key, value)
        return data

    def run(stride, data, expected):
        stdout = invoke([exe, str(stride), str(len(expected)+1), '0', '0'], work, raw=data).stdout
        assert stdout.endswith(data), 'descriptor or padding modified'
        actual = list(map(int, stdout[:-len(data)].splitlines()))
        assert actual == expected+[0], (stride, actual, expected)

    examples_checked = 0
    for extra in (0, row.align, 3*row.align):
        stride = row.size + extra
        data = (descriptor(stride, 7, page, 1, 1 << 63) +
                descriptor(stride, 7, high, 3, 8) +
                descriptor(stride, 2, high+page, 1, 0))
        run(stride, data, [high, high+2*page])
        run(stride, data[:-1], [])
        examples_checked += 2
    short = row.size - row.align
    run(short, descriptor(row.size, 7, page, 1, 0)[:short], [])
    return examples_checked + 1


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    c = cli.add_mutually_exclusive_group()
    c.add_argument('--cc', help='host C11 compiler, e.g. gcc or clang')
    c.add_argument('--msvc', action='store_true', help='use an x64 developer shell')
    c.add_argument('--zig', type=Path, help='verify offsets with Zig cc targeting x86_64-uefi-msvc')
    cli.add_argument('--edk2', type=Path, help='use a local EDK II checkout for the selected C check')
    options = cli.parse_args()
    if not __debug__ or (options.msvc and not win):
        cli.error('enable assertions and use --msvc only on Windows')
    external = options.cc or options.msvc or options.zig
    if options.edk2 and not external:
        cli.error('--edk2 needs --cc, --msvc or --zig')
    expected = snapshot.read_text('ascii')
    records = layouts(expected)
    with TemporaryDirectory(prefix='os-layout-', dir=root/'build') as directory:
        work = Path(directory)
        compiler = check_c(work, options, expected, records) if external else None
        headers = header_cases(work, records)
        maps = descriptor_cases(work, records)
        from os_layout_probe import run_layout
        queries = run_layout(work, records)
    print(json.dumps(dict(host=host, records=len(records), fields=sum(len(r.fields) for r in records.values()),
                          paddingSpans=expected.count('\n  - '), external=compiler, edk2=bool(options.edk2),
                          headers=headers, maps=maps, layoutQueries=queries,
                          passed=headers+maps+queries)))


if __name__ == '__main__':
    main()
