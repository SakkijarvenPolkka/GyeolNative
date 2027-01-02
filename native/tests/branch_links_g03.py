"""Check pending control-flow links without allocating a multi-gigabyte input."""
from pathlib import Path
import json,sys,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import cc,invoke,root,host,copy_compiler,suffix

# Exercise production storage and resolution for values above the width
# of a machine displacement. Never pass a synthetic site to the encoder.
probe_source="""
fn control_probe()->bool {
    let token:i64 = 4294967307;
    let site:i64 = 8589934603;
    let prior:i64 = 4294967299;
    _ = jump_link(token,token+1,site,prior);
    _ = jump_link(prior,prior+2,2147483649,0);
    if get(auxiliary(token)) != site || get(auxiliary(token+1)) != prior { return false; }
    if get(auxiliary(prior)) != 2147483649 || get(auxiliary(prior+2)) != 0 { return false; }
    let a:i64 = 4294967317;
    let b:i64 = 4294967331;
    let join:i64 = 4294967345;
    let head:i64 = ir_defer_join(b,ir_defer_join(0,ir_defer_join(a,0)));
    if head != b || ir_successor(b,0) != a || ir_successor(a,0) != 0 { return false; }
    _ = ir_finish_joins(head,join);
    if ir_successor(a,0) != join || ir_successor(b,0) != join { return false; }
    let saved:i64 = get(C_IR_TRUNCATED);
    _ = put(C_IR_TRUNCATED,1);
    let refused:i64 = ir_defer_join(a,0);
    _ = ir_finish_joins(b,0);
    _ = put(C_IR_TRUNCATED,saved);
    return refused == 0 && ir_successor(a,0) == join && ir_successor(b,0) == join;
}
"""

with tempfile.TemporaryDirectory(prefix='joins-g03-',dir=root/'build') as tmp:
    work=Path(tmp)
    copy_compiler(work)
    src=work/'src/statements.gy'
    code=src.read_text('ascii')
    entry='fn parse_program() -> i64 {'
    assert code.count(entry)==1
    code=code.replace(entry,entry+'\n    if !control_probe() { return fault(501,0); }')
    src.write_bytes((code+probe_source).encode('ascii'))
    compiler=work/('probe'+suffix)
    invoke([cc,'rebuild','-o',compiler],work,timeout=150)
    # Two continues and two breaks create independent lists. Include a
    # wrapped arm, a returning arm, and a nested conditional with a join.
    path=work/'links.gy'
    path.write_bytes(b"""fn main(n:i64)->i64 {
    var value:i64 = 0;
    for i in 0..n {
        if i == 1 { continue; }
        else if i == 3 { continue; }
        else { if i == 6 && n != 9 { break; }
            else if i == 8 { break; }
            else if i == 4 { if n == 5 { return 42; } value = value+10; }
            else { value = value+i; } }
    }
    return value;
}
""")
    exe=work/('links'+suffix)
    assert json.loads(invoke([compiler,'dev','check',path,'--json'],work).stdout)['ok']
    assert json.loads(invoke([compiler,'dev','build',path,'-o',exe],work).stdout)['ok']
    results=[]
    for n in (0,1,2,3,4,5,6,7,9,10):
        expected=0
        for i in range(n):
            if i in (1,3):continue
            if (i==6 and n!=9) or i==8:break
            if i==4 and n==5:
                expected=42
                break
            expected+=10 if i==4 else i
        value=int(invoke([exe,str(n)],work).stdout)
        assert value==expected,(n,value,expected)
        results.append(value)
    # An implementation that truncates the previous token loses bit 32.
    src=work/'src/control.gy'
    text=src.read_bytes()
    marker=b'return put(auxiliary(link),previous);'
    assert text.count(marker)==1
    src.write_bytes(text.replace(marker,b'return put(auxiliary(link),previous & 4294967295);'))
    mutant=work/('narrow'+suffix)
    invoke([cc,'rebuild','-o',mutant],work,timeout=150)
    artifact=work/('rejected'+suffix)
    error=json.loads(invoke([mutant,'dev','build',path,'-o',artifact],work,1).stdout)
    assert error['code']=='S501' and not artifact.exists()
print(json.dumps(dict(passed=len(results)+2,host=host,results=results,counterexample=error['code'])))
