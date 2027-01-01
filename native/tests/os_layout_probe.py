"""Differential probes for Gyeol @layout. Called by os_layout.py."""
import json

from variants import cc, invoke, ModuleBuilder
from efi_pages import examples

# The declarations are inputs. No offsets, sizes or alignments come from
# the expected results. Use integer storage for pointers and signed fields.
declarations = {
    'ByteRun': 'a:u8,b:u8,c:u8',
    'HalfTail': 'a:u8,b:u16,c:u8',
    'WordTail': 'a:u16,b:u32,c:u8',
    'Mixed': 'tag:u8,value:i64,code:u16,count:u32,end:u8',
    'Pointers': 'tag:u8,object:i64,entry:i64,flags:u32',
    'EFI_TABLE_HEADER': 'Signature:i64,Revision:u32,HeaderSize:u32,CRC32:u32,Reserved:u32',
    'EFI_MEMORY_DESCRIPTOR': 'Type:u32,PhysicalStart:i64,VirtualStart:i64,NumberOfPages:i64,Attribute:i64',
    'EFI_TIME': ('Year:u16,Month:u8,Day:u8,Hour:u8,Minute:u8,Second:u8,Pad1:u8,'
                 'Nanosecond:u32,TimeZone:u16,Daylight:u8,Pad2:u8'),
}
widths = {'u8': 1, 'u16': 2, 'u32': 4, 'i64': 8}


def check(ok, details):
    if not ok:
        raise AssertionError(details)


def inspect(work, *files):
    data = json.loads(invoke([cc, 'inspect', *files, '--json'], work).stdout)
    return {row['name']: row for row in data['structs']}


def compare(info, size, align, fields):
    actual = [(f['name'], f['offsetBytes'], widths[f['type']]) for f in info['fields']]
    expected = [(key, *value) for key, value in fields.items()]
    check((info['payloadBytes'], info['alignmentBytes']) == (size, align), (info, size, align))
    check(actual == expected, (info['name'], actual, expected))


def firmware(work, records):
    # Check the declarations actually used by the shipped loader. A prefix
    # ends at the last consumed member, before the rest of the C table.
    info = inspect(work, examples/'pages.gy', examples/'efi-services.gy', examples/'efi-pages.gy')
    descriptor = records['EFI_MEMORY_DESCRIPTOR']
    aliases = {'Type': 'kind', 'NumberOfPages': 'pages', 'Attribute': 'attributes',
               'CRC32': 'crc', 'FirmwareVendor': 'vendor', 'ConsoleInHandle': 'inHandle',
               'ConsoleOutHandle': 'outHandle', 'StandardErrorHandle': 'errorHandle',
               'RaiseTPL': 'raiseTpl', 'RestoreTPL': 'restoreTpl'}

    def named(fields):
        return {aliases.get(k, k[0].lower()+k[1:]): v for k, v in fields.items()}

    compare(info['EfiMemoryDescriptor'], descriptor.size, descriptor.align, named(descriptor.fields))
    header = records['EFI_TABLE_HEADER']
    for cname, name, through, last in [
            ('EFI_SYSTEM_TABLE', 'SystemPrefix', 'BootServices', 'BootServices'),
            ('EFI_BOOT_SERVICES', 'BootPrefix', 'FreePool', 'ExitBootServices')]:
        table = records[cname]
        assert table.fields['Hdr'] == (0, header.size)
        fields = dict(header.fields)
        for key, value in table.fields.items():
            if key != 'Hdr':
                fields[key] = value
            if key == through:
                break
        fields[last] = table.fields[last]
        offset, width = fields[last]
        compare(info[name], offset+width, table.align, named(fields))


def store_case(work, build, records):
    # A nominal value-record header, an over-wide store or a missing tail
    # pad would corrupt a neighbor or a canary in this three-element array.
    row = records['Mixed']
    body = ['let data=stdin_bytes();',
            'if array_len(data)!=3*sizeof(Mixed) || addr(data)%alignof(Mixed)!=0 { return; }',
            'let base=addr(data)+sizeof(Mixed);']
    original = bytes([0xa5]) * (3*row.size)
    expected = bytearray(original)
    values = dict(tag=0x123, value=-81985529216486896, code=0xfedc, count=0x89abcdef, end=0x42)
    for item in declarations['Mixed'].split(','):
        field, ty = item.split(':')
        body.append(f'let p_{field}=ptr(*mut {ty},base+offsetof(Mixed,{field}));')
        body.append(f'p_{field}[0]= {values[field]};')
        width = row.fields[field][1]
        row.put(expected, field, values[field] % (1 << (8*width)), row.size)
    body.append('write_bytes(data);')
    program = ('struct Mixed @layout {'+declarations['Mixed']+'}\n'
               '@unsafe fn main()->unit {\n'+'\n'.join(body)+'\n}')
    app = build(program)
    actual = invoke([app], work, raw=original).stdout
    check(actual == expected, (actual.hex(), expected.hex()))
    check(not invoke([app], work, raw=original[:-1]).stdout, 'short buffer')


def run_layout(work, records):
    build = ModuleBuilder(work, check)
    definitions, expressions, expected = [], [], []
    for name, decl in declarations.items():
        row = records[name]
        definitions.append(f'struct {name} @layout {{ {decl} }}')
        expressions.extend([f'sizeof({name})', f'alignof({name})'])
        expected.extend([row.size, row.align])
        for member, (offset, _) in row.fields.items():
            expressions.append(f'offsetof({name},{member})')
            expected.append(offset)
    source = '\n'.join(definitions + ['fn main()->unit {'] +
                       [f'print({expr});' for expr in expressions] + ['}'])
    build(source, 'check')
    unit = work/'os_layout_inspect.gy'
    unit.write_bytes(source.encode())
    info = inspect(work, unit)
    for name in declarations:
        compare(info[name], *records[name])
    actual = list(map(int, invoke([build(source)], work).stdout.splitlines()))
    check(len(actual) == len(expected), (len(actual), len(expected)))
    for expr, got, want in zip(expressions, actual, expected):
        check(got == want, (expr, got, want))
    firmware(work, records)
    store_case(work, build, records)

    # An ABI error can preserve size and alignment. A deliberate swap must
    # be observable in the emitted code, even if both size checks pass.
    row = records['EFI_MEMORY_DESCRIPTOR']
    decl = declarations['EFI_MEMORY_DESCRIPTOR'].replace(
        'PhysicalStart:i64,VirtualStart:i64', 'VirtualStart:i64,PhysicalStart:i64')
    head = f'struct Descriptor @layout({row.size},{row.align}) {{ {decl} }}\n'
    bad = head+'fn main()->i64{return offsetof(Descriptor,PhysicalStart);}'
    observed = int(invoke([build(bad)], work).stdout)
    check(observed == row.fields['VirtualStart'][0] != row.fields['PhysicalStart'][0], observed)
    # A firmware stride larger than the prefix is valid, but it is not sizeof.
    for size, align in [(row.size+row.align, row.align), (row.size, row.align//2)]:
        wrong = f'struct Descriptor @layout({size},{align}) {{ {decl} }}\nfn main()->unit{{}}'
        for verb in ('check', 'build'):
            build(wrong, verb, 'S370')
    return len(expected)
