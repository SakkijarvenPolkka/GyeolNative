"""Independently check the emitted ABI, signature, contract and leaf identities.
These structural checks require only the native compiler.
"""
from pathlib import Path
from struct import pack
from tempfile import TemporaryDirectory
import json, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, suffix
from coff import validate_coff
from exports import changed_contract, validate_elf

source = (root/'examples/affine.gy').read_text('ascii')
plain = source.split('\n', 1)[1].split('fn main')[0]
short = """@spec { range0: 0 31 range1: 0 31 result: mul(x0,x1) }
@machine_contract { target: x86_64 max_bytes: 32 max_stack: 0 max_branches: 0 }
fn affine(value:i64,factor:i64)->i64 { return value * factor; }
"""
limit = '@machine_contract {target:x86_64 max_bytes:32}\n'
wide = """@spec { range0: 0 0 result: mul(x0,4294967297) }
fn affine(value:i64)->i64 { return value; }
"""
effects = plain.replace('max_stack: 0','max_stack: 0 allow_calls:false')
fixtures = {
    'full': source,
    'equivalent': source.replace('value','renamed').replace('range0: 0 31 range1: 0 31',
                  'range1: 0 31 // same domain\n range0: 0 0x1F')
                  .replace('max_bytes: 32 max_stack: 0','max_stack: 0 max_bytes: 0x20'),
    'short': short,
    'domain': source.replace('range2: 0 63','range2: 0 62'),
    'formula': source.replace('add(mul(x0, x1), x2)','add(x2, mul(x0, x1))'),
    'budget': source.replace('max_bytes: 32','max_bytes: 31'),
    'stack': source.replace('max_stack: 0','max_stack: 16'),
    'forbid': effects,
    'allow': effects.replace('allow_calls:false','allow_calls:true'),
    'wide': wide,
    'higher': wide.replace('4294967297','8589934593'),
    'plain': plain,
    'body': plain.replace('product + bias','product - bias'),
    'signed': limit+'fn affine(a:i64,b:i64)->i64 {return a*b;}\n',
    'unsigned': limit+'fn affine(a:u32,b:u32)->u32 {kernel u32 {return sub_sat(a,b);}}\n',
    'slice': ('@machine_contract {target:x86_64 max_bytes:320 max_branches:8}\n'
              'fn affine(data:*mut u8,n:usize)->i32 {asm bytes {'
              'loop 1 {ld u8 eax,data,0; st u8 data,0,eax;} ret;}}\n'),
    'vector': limit+'fn affine(a:u16x8,b:u16x8)->u16x8 {asm u16x8 {paddw xmm0,xmm1; ret;}}\n',
    'packed': limit+'fn affine(a:[i64;2],b:[i64;2])->[i64;2] {asm u16x8 {paddw xmm0,xmm1; ret;}}\n',
}


def fnv(data):
    value = 0xcbf29ce484222325
    for byte in data:
        value = ((value ^ byte) * 0x100000001b3) % (1 << 64)
    return f'{value:016x}'


def generate(work, target):
    windows = target == 'windows-x64'
    work.mkdir()
    records = {}
    cases = {'full':65536, 'equivalent':65536, 'domain':64512, 'short':1024,
             'formula':65536, 'budget':65536, 'stack':65536, 'wide':1, 'higher':1}
    for label, text in fixtures.items():
        src = work/(label+'.gy')
        src.write_bytes(text.encode())
        invoke([cc,'dev','check','--export',src,'--json','--target',target], work)
        obj = src.with_suffix('.obj' if windows else '.o')
        header, proof = src.with_suffix('.h'), src.with_suffix('.json')
        for verb, path in [('header',header),('object',obj),('proof',proof)]:
            invoke([cc,'dev',verb,src,'-o',path,'--target',target], work)
        report = json.loads(proof.read_bytes())
        row, = report['exports']
        link = row['linkSymbol']
        assert row['symbol'] == 'affine'
        declaration = header.read_text('ascii')
        assert f'__asm__("{link}");' in declaration
        assert '#define' not in declaration and '#undef' not in declaration
        assert link.split('_')[4] == fnv(bytes.fromhex(row['hex'])), row
        if windows:
            validate_coff(obj.read_bytes(), report, header.read_text('ascii'))
        else:
            results = {'affine':cases[label]} if label in cases else {}
            validate_elf(obj.read_bytes(), report, results=results)
        records[label] = (header, obj, link)

    # Independent encoding of the checked affine declaration. Field flags,
    # limits, effects, layout, domain, scalar mode and five postfix terms.
    fields = [15,32,2**63-1,0,0,0,0,0,7,0,31,0,31,0,63,5,0,5,-1,-2,-66,-3,-64]
    contract = fnv(pack('<'+'q'*len(fields), *fields))
    abi = 'w' if windows else 's'
    full = records['full']
    assert full[2].startswith(f'gyeol_v1_{abi}iiii_{contract}_')
    assert full[2].endswith('_affine')
    assert len({v[2] for v in records.values()}) == len(records)-1
    for i in (0,1):
        assert full[i].read_bytes() == records['equivalent'][i].read_bytes()
        for label in ('domain','formula','budget','stack','plain'):
            original = full[i].read_bytes()
            variant = records[label][i].read_bytes()
            if i == 0 and label == 'plain':
                assert b'gyeol_valid_affine' in original and b'gyeol_valid_affine' not in variant
                continue
            if i == 0 and label == 'domain':
                assert b'>62u)' in variant
                variant = variant.replace(b'>62u)',b'>63u)')
            assert changed_contract(original,variant), label
        for a,b in [('forbid','allow'), ('wide','higher')]:
            assert changed_contract(records[a][i].read_bytes(),records[b][i].read_bytes()), (a,b)
    assert records['plain'][2].split('_')[3] == records['body'][2].split('_')[3]
    # Both vector profiles have the same XMM code and C type. Preserve
    # the distinction in the checked signature even when both hashes match.
    assert records['vector'][2].split('_')[3:] == records['packed'][2].split('_')[3:]
    for label, shape in [('signed','iii'),('unsigned','uuu'),('vector','vvv'),('packed','ddd'),('slice','bpn')]:
        assert records[label][2].startswith(f'gyeol_v1_{abi}{shape}_')

    # A rejected implementation or over-budget leaf must never publish a
    # callable symbol, matching header or proof.
    invalid = work/'invalid.gy'
    out = work/'rejected'
    for text in (source.replace('product + bias','product - bias'),
                 source.replace('max_bytes: 32','max_bytes: 10')):
        invalid.write_bytes(text.encode())
        for verb in ('object','header','proof'):
            p = invoke([cc,'dev',verb,invalid,'-o',out,'--target',target],work,1)
            assert json.loads(p.stdout)['code'] == 'S324' and not out.exists()
    return records


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('enable assertions')
    with TemporaryDirectory(dir=root/'build',prefix='export-link-') as tmp:
        work = Path(tmp)
        targets = ('linux-x64','windows-x64')
        records = {t:generate(work/t,t) for t in targets}
        for label in fixtures:
            elf, coff = (records[t][label][2] for t in targets)
            assert elf.replace('gyeol_v1_s','gyeol_v1_w',1) == coff
        exe = work/('affine'+suffix)
        invoke([cc,'dev','build',work/host/'full.gy','-o',exe],work)
        assert invoke([exe],work).stdout.strip() == b'41'
        print(json.dumps(dict(passed=len(targets)*(len(fixtures)+6)+1,host=host)))
