"""COFF must classify each checked formal independently of the result."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from coff import validate_coff
from variants import cc, copy_compiler, invoke, root, suffix, dev_success


def instrument(tree):
    """Change just one metadata cell during emission or readback, after type checking."""
    tree.mkdir()
    copy_compiler(tree)
    # Perturb only the call under test. Changing the signature for the
    # entire layout would also change the external link name and would
    # turn an argument-mapping test into a different rejection.
    for file, func, params, args, parity in [
        ('coff', 'coff_adapter', 'id:i64', 'id', 0),
        ('coff_check', 'coff_args', 'at:i64,id:i64,frame:i64', 'at,id,frame', 1),
    ]:
        path = tree/'src'/(file+'.gy')
        signature = f'fn {func}({params})->i64 {{'
        text = path.read_text('ascii')
        assert text.count(signature) == 1
        wrapper = signature + f"""
    let base:i64 = signature(id);
    let mode:i64 = get(obj_meta(id)+OBJ_LIMIT)-200;
    var field:i64 = base+2;
    if mode >= 2 {{ field = formal(base,get(base+1)-1)+1; }}
    let original:i64 = get(field);
    var changed:i64 = OBJ_VEC;
    if array_kind(original) {{ changed = OBJ_REG; }}
    if mode >= 4 {{ changed = K_BYTE_STATUS; }}
    if (mode & 1) == {parity} {{ _ = put(field,changed); }}
    let result:i64 = tested_{func}({args});
    _ = put(field,original);
    return result;
}}
fn tested_{func}({params})->i64 {{"""
        path.write_bytes(text.replace(signature, wrapper).encode('ascii'))
    compiler = tree/('instrumented'+suffix)
    invoke([cc,'rebuild','-o',compiler],tree,timeout=180)
    return compiler


def regression(work):
    src = work/'formals.gy'
    passed = 0

    def export(body, mode=0, compiler=cc, error=None):
        nonlocal passed
        contract = '@machine_contract {target:x86_64 max_bytes:%d max_branches:8}\n'
        src.write_bytes(((contract % (200+mode))+body+'\n').encode('ascii'))
        files = {}
        for verb in ('check','object','header','proof'):
            out = work/(str(passed)+'.'+verb)
            args = ['check','--export',src,'--json'] if verb == 'check' else [verb,src,'-o',out]
            p = invoke([compiler,'dev',*args,'--target','windows-x64'],work,int(bool(error)))
            info = json.loads(p.stdout)
            if error:
                assert info.get('code') == error and not out.exists(), (mode,body,info)
            else:
                assert info == dev_success(), info
                if verb != 'check':
                    files[verb] = out.read_bytes()
            passed += 1
        if not error:
            validate_coff(files['object'],json.loads(files['proof']),files['header'].decode('ascii'))
            return files

    scalar = 'fn calc(a:i64,b:i64,c:i64)->i64 {return a*b+c;}'
    word = 'fn diff(a:u32,b:u32)->u32 {kernel u32 {return sub_sat(a,b);}}'
    vector = ('fn group(a:u16x8,b:u16x8,c:u16x8,d:u16x8)->u16x8 {'
              'asm u16x8 {paddw xmm0,xmm1; paddw xmm0,xmm2; paddw xmm0,xmm3; ret;}}')
    buffer = ('fn copy(p:*mut u8,n:usize)->i32 {'
              'asm bytes {loop 1 {ld u8 eax,p,0; st u8 p,0,eax;} ret;}}')
    packed = 'fn twice(a:[i64;2])->[i64;2] {asm u16x8 {paddw xmm0,xmm0; ret;}}'
    for body, code in [
        (scalar.replace('b:i64','b:u16x8'),'S350'),
        (word.replace('b:u32','b:u16x8'),'S320'),
        (vector.replace('d:u16x8','d:u32'),'S320'),
        (packed.replace('a:[i64;2]','a:[i64;8]'),'S320'),
        (buffer.replace('p:*mut u8,n:usize','n:usize,p:*mut u8'),'S354'),
        (buffer.replace('n:usize','n:u32'),'S354'),
    ]:
        export(body,error=code)

    # Alter a non-leading header parameter only. The independent parser
    # must not infer every move from the first parameter.
    references = {body: export(body) for body in (packed,word,buffer,scalar,vector)}
    ref = references[word]
    header = ref['header'].decode('ascii').replace('uint32_t gyeol_a1','__m128i gyeol_a1')
    try:
        validate_coff(ref['object'],json.loads(ref['proof']),header)
    except AssertionError:
        passed += 1
    else:
        raise AssertionError('second argument type was ignored')

    # The last formal spans every register position across arities 1 to 4.
    probe = instrument(work/'compiler')
    for body, reference in references.items():
        for mode in (0,1):
            # Only the result changed. The actual adapter bytes must stay identical.
            actual = export(body,mode,probe)
            # The budget selects the mutation. It is also part of the
            # external symbol, so build the control with the very same limit.
            control = export(body, mode) if mode else reference
            assert actual['object'] == control['object'], (body,mode)
        for mode in (2,3,4,5):
            # Last formal changed class or became a result-only status type.
            # Neither stage may accept an incorrect mapping or publish a file.
            export(body,mode,probe,'S352')
    return dict(passed=passed)


if __name__ == '__main__':
    with TemporaryDirectory(dir=root/'build',prefix='coff-formals-') as temp:
        print(json.dumps(regression(Path(temp))))
