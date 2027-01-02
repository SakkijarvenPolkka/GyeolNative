"""Check G03 byte counts in a private copy through the published compiler."""
from pathlib import Path
import json,re,sys,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import invoke,cc,copy_compiler,root,suffix,host

sys.path.insert(0,str(root/'bootstrap'))
from arena import layout

# Each mutation changes exactly one field and must fail validation.
schema=(root/'src/arena.gy').read_text('ascii')
state,_=layout(schema)
maximum=state.K_LAYOUT_BYTES
assert 'K_BODY_BYTES' not in schema and 'K_CODE_BYTES' not in schema
mutations={'K_LAYOUT_BYTES':state.K_PE_BYTES,'K_PE_BYTES':1<<32,
           'C_CODE_LARGE':553,'C_DIAGNOSTIC_OFFSET':543,'C_LINK_DELTA':562,
           'C_H_SYMBOL_COUNT':583,'K_PAGE_SECTION':112}
for key,value in mutations.items():
    wrong,n=re.subn('^const '+key+r' = [0-9]+;',f'const {key} = {value};',schema,flags=re.M)
    assert n==1,key
    try:layout(wrong)
    except ValueError:continue
    raise AssertionError(key)

checks=[]
def check(value):
    checks.append('    if !('+value+') { return false; }')
# Compare arbitrary-precision mathematical arithmetic to the real Gyeol
# helpers before narrowing to a packed coordinate. Width is always positive.
hi=2**63-1
for first,items,width,limit in [
    (0,0,1,0),(0,0,1,-1),(-1,0,1,hi),(0,-1,1,hi),(1,0,0,hi),(0,1,-1,hi),
    (0,hi,1,hi),(hi,0,hi,hi),(1,hi,1,hi),(1,hi//2,2,hi),(2,hi//2,2,hi),
    (1,2**32-1,2**31,hi),(1,2**32,2**31,hi),(2**32,2**32,2**32,hi),
    (0,2**63-1,2**63-1,hi),(-2**63,1,1,hi),(0,-2**63,1,hi),(0,1,-2**63,hi)]:
    end=first+items*width
    ok=first>=0 and items>=0 and width>0 and end<=limit
    args=','.join('(-9223372036854775807-1)' if n==-2**63 else str(n) for n in (first,items,width,limit))
    check(f'arena_end({args}) == {end if ok else -1}')
for cap,limit in [(65536,'65536'),(131072,'131072'),(4<<20,'4194304'),
                  (64<<20,'67108864'),(1<<30,'1073741824'),
                  (state.K_PE_BYTES,'K_PE_BYTES'),(maximum,'K_LAYOUT_BYTES')]:
    for required in (cap-1,cap,cap+1):
        check(f'arena_end({cap//2},{required-cap//2},1,{limit}) == {required if required<=cap else -1}')
for initial,need,want in [(0,0,0),(0,1,1),(1,2,2),(0,65537,131072),(0,131073,262144),
                          (4<<20,(4<<20)+1,8<<20),(0,1<<30,1<<30),(0,(1<<30)+1,1<<31),(0,(1<<31)+1,1<<32),
                          (0,(1<<32)+1,1<<33),(0,(1<<62)+1,maximum),
                          (1<<30,1,1<<30),((1<<31)+1,1,(1<<31)+1),
                          (0,maximum,maximum),(maximum,1,maximum),(-1,0,-1),(0,-1,-1)]:
    check(f'arena_grow({initial},{need},K_LAYOUT_BYTES) == {want}')
check('arena_end(K_LAYOUT_BYTES/2,K_LAYOUT_BYTES-K_LAYOUT_BYTES/2,1,K_LAYOUT_BYTES) == K_LAYOUT_BYTES')
check('arena_end(K_LAYOUT_BYTES/2,K_LAYOUT_BYTES-K_LAYOUT_BYTES/2+1,1,K_LAYOUT_BYTES) == -1')
for required in ((1<<31)-1,1<<31,(1<<31)+1,(1<<32)-1,1<<32,(1<<32)+1):
    check(f'arena_end(0,{required},1,K_LAYOUT_BYTES) == {required}')
check('arena_grow(4611686018427387904,9223372036854775807,9223372036854775807) == 9223372036854775807')
with tempfile.TemporaryDirectory(prefix='size-g03-',dir=root/'build') as d:
    work=Path(d)
    copy_compiler(work)
    p=work/'src/statements.gy'
    src=p.read_text('ascii')
    header='fn parse_program() -> i64 {'
    assert src.count(header)==1
    src=src.replace(header,header+'\n    if !check_math() { return fault(501,0); }')
    # Several short functions keep this test independent of a body budget.
    groups=[]
    for i in range(0,len(checks),10):
        groups.append('math_group_'+str(i))
        src+='\nfn '+groups[-1]+'()->bool {\n'+'\n'.join(checks[i:i+10])+'\n    return true;\n}\n'
    src+='\nfn check_math()->bool { return '+' && '.join(f+'()' for f in groups)+'; }\n'
    p.write_bytes(src.encode('ascii'))
    probe=work/('probe'+suffix)
    invoke([cc,'rebuild','-o',probe],work,timeout=150)
    path=work/'sample.gy'
    path.write_bytes(b'fn main()->i64{return 42;}')
    assert json.loads(invoke([probe,'dev','check',path,'--json'],work).stdout)['ok']
    app=work/('app'+suffix)
    assert json.loads(invoke([probe,'dev','build',path,'-o',app],work).stdout)['ok']
    assert invoke([app],work).stdout.strip()==b'42'
    # Damage the overflow boundary of the copied helper. Reject exact fit.
    arena=work/'src/arena.gy'
    raw=arena.read_bytes()
    marker=b'return count <= (limit-first)/width;'
    assert raw.count(marker)==1
    arena.write_bytes(raw.replace(marker,b'return count < (limit-first)/width;'))
    damaged=work/('mutant'+suffix)
    invoke([cc,'rebuild','-o',damaged],work,timeout=150)
    artifact=work/('rejected'+suffix)
    report=json.loads(invoke([damaged,'dev','build',path,'-o',artifact],work,1).stdout)
    assert report['code']=='S501' and not artifact.exists()
print(json.dumps(dict(passed=len(checks)+len(mutations)+2,host=host,arithmetic=len(checks),mutations=len(mutations),counterexample=report['code'],executed=42)))
