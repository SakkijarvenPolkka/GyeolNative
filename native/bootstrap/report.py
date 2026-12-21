"""Render the same type and arity records in both native command-line hosts."""
from x64 import *
from target import ARENA,MEM

def checking(a,linux,explicit=False):
    if linux: a.ripAddress(R14,'arena-start')
    a.imm(A,2 if explicit else 1); a.store(R14,ARENA+8*MEM.C_CHECK_ONLY,A)

def check_args(a,linux,first,end=None,errors=None):
    # Both hosts use B=argv, SI=argc. Export checks stop before publication.
    def option(index,flag,miss):
        a.load(C,B,index*8)
        if linux:
            a.string(D,flag); a.call('same-string'); a.zero(A,miss)
        else:
            a.ripAddress(D,a.wide(flag)); a.imported('wcscmp'); a.nonzero(A,miss)
    def source(index):
        a.imm(A,index); a.store(SP,first,A)
        if linux:
            a.addI(A,1); a.store(SP,end,A); a.jump('prepare')
        else: a.jump('load')
    checking(a,linux)
    a.branch(SI,cc.above,5,'usage')
    option(2,'--export','file-first')
    a.branch(SI,cc.below,4,'usage')
    a.branch(SI,cc.equal,4,'export-first')
    option(4,'--json','usage')
    a.mark('export-first'); checking(a,linux,True); source(3)
    a.mark('file-first'); a.branch(SI,cc.equal,3,'program-check')
    option(3,'--export','check-json')
    a.branch(SI,cc.equal,4,'check-export')
    option(4,'--json','usage')
    a.mark('check-export'); checking(a,linux,True); source(2)
    a.mark('check-json'); option(3,'--json','usage')
    a.branch(SI,cc.equal,4,'program-check')
    option(4,'--fix-suggestions','maybe-export')
    a.imm(A,1)
    if linux: a.store(SP,errors,A)
    else: a.store(R14,ARENA+8*MEM.C_DIAGNOSTIC_MODE,A)
    a.jump('program-check')
    a.mark('maybe-export'); option(4,'--export','usage'); a.jump('check-export')
    a.mark('program-check'); source(2)

def json_fields(a,linux):
    def get(r,cell): a.load(r,R14,ARENA+8*cell)
    def string(s):
        if linux: a.message(s)
        else:
            a.ripAddress(C,a.literal(s.replace('%','%%')))
            a.imported('printf')
    def number(cell,delta=0):
        reg=C if linux else D
        get(reg,cell)
        if delta: a.addI(reg,delta)
        if linux:
            a.imm(R8,1); a.call('decimal')
        else:
            a.ripAddress(C,a.literal('%I64d')); a.imported('printf')
    def type_name(cell):
        done=a.unique()
        for i,label in [(-4,'*mut u8'),(-3,'[i64;N]|[f64;N]'),(-2,'i64|bool|str'),(-1,'[i64;N]'),(0,'unit'),(1,'i64'),(2,'bool'),(3,'str'),(MEM.K_F64,'f64'),(4096,'builder'),(4097,'Result'),(4098,'vec'),(4099,'map'),(MEM.K_MUT_BYTES,'[]mut u8'),(MEM.K_READ_BYTES,'[]u8'),(MEM.K_BYTE_COUNT,'usize'),(MEM.K_BYTE_STATUS,'i32')]:
            nxt=a.unique(); get(A,cell); a.branch(A,cc.notEqual,i,nxt)
            string('"'+label+'"'); a.jump(done); a.mark(nxt)
        for base,label in [(MEM.K_STR_ARRAY,'str'),(MEM.K_FLOAT_ARRAY,'f64'),(MEM.K_BOOL_ARRAY,'bool')]:
            nxt=a.unique(); get(A,cell); a.branch(A,cc.less,base,nxt)
            string('"['+label+';'); number(cell,-base); string(']"'); a.jump(done); a.mark(nxt)
        def nominal(is_array):
            get(A,cell)
            if is_array:
                a.subI(A,MEM.K_RECORD_ARRAY_TAG)
                a.shiftRight(A,MEM.K_RECORD_ARRAY_SHIFT)
            else: a.subI(A,MEM.K_NOMINAL_BASE)
            get(C,MEM.C_STRUCT_COUNT); a.cmp(A,C); a.jumpIf(cc.aboveEqual,'io')
            a.mulI(A,MEM.W_STRUCTS*8); a.add(A,R14)
            a.load(R8,A,ARENA+(MEM.A_STRUCTS+3)*8); a.load(D,A,ARENA+(MEM.A_STRUCTS+4)*8)
            a.add(R8,R12)
            if linux:
                a.mov(C,R8); a.imm(R8,1); a.call('write')
            else:
                a.ripAddress(C,a.literal('%.*s')); a.imported('printf')
        arr,records=a.unique(),a.unique()
        get(A,cell); a.branch(A,cc.less,MEM.K_NOMINAL_BASE,arr)
        a.branch(A,cc.aboveEqual,MEM.K_RECORD_ARRAY_TAG,records)
        string('"'); nominal(False); string('"'); a.jump(done)
        a.mark(records); string('"['); nominal(True); string(';')
        reg=C if linux else D
        get(reg,cell); a.andI(reg,MEM.K_RECORD_ARRAY_MASK)
        if linux:
            a.imm(R8,1); a.call('decimal')
        else:
            a.ripAddress(C,a.literal('%I64d')); a.imported('printf')
        string(']"'); a.jump(done)
        a.mark(arr); string('"[i64;'); number(cell,-4); string(']"')
        a.mark(done)
    return get,string,number,type_name

def report_details(a,linux):
    get,string,number,type_name=json_fields(a,linux)
    unmapped=a.unique()
    get(A,MEM.C_ORIGIN_FILE); a.zero(A,unmapped)
    string(',"origin":{"file":'); number(MEM.C_ORIGIN_FILE)
    string(',"start":'); number(MEM.C_ORIGIN_START)
    string(',"end":'); number(MEM.C_ORIGIN_END); string('}')
    a.mark(unmapped)
    # The live definition offsets are in XMM order. Emit them on the
    # actual allocation failure, never on expression nesting errors.
    with a.label_group('register-pressure'):
        skip=a.unique(); close=a.unique()
        get(A,MEM.C_ERROR_FORM); a.branch(A,cc.notEqual,7,skip)
        string(',"span":{"start":'); number(MEM.C_SPAN_START)
        string(',"end":'); number(MEM.C_SPAN_END)
        string('},"registerPressure":{"class":"xmm","available":'); number(MEM.C_EXPECTED_TYPE)
        string(',"requiredAtSite":'); number(MEM.C_ACTUAL_TYPE)
        string(',"pinnedMask":'); number(MEM.C_XMM_FROZEN)
        string(',"phase":"')
        done=a.unique()
        for phase,name in enumerate(('leaf','init','vector','tail')):
            miss=a.unique(); get(A,MEM.C_XMM_PHASE); a.branch(A,cc.notEqual,phase,miss)
            string(name); a.jump(done); a.mark(miss)
        a.mark(done)
        string('","liveDefinitions":[')
        for i in range(8):
            get(A,MEM.C_EXPECTED_TYPE); a.branch(A,cc.belowEqual,i,close)
            if i: string(',')
            number(MEM.C_QUERY_NAME+i)
        a.mark(close); string(']}'); a.mark(skip)
    # Terminal object diagnostics use dedicated fields in the shared error record.
    no_contract=a.unique()
    get(A,MEM.C_ERROR_FORM); a.branch(A,cc.notEqual,6,no_contract)
    string(',"span":{"start":'); number(MEM.C_SPAN_START)
    string(',"end":'); number(MEM.C_SPAN_END); string('},"contractFailure":{"reason":"')
    reason_done=a.unique()
    for k,msg in enumerate(('max_bytes','max_branches','require_simd','unexpected_instruction',
                            'branch_target','memory_operand','unverified_instruction','loop_requires_vector_path',
                            'spec_path','spec_dependency','spec_mismatch','spec_budget','spec_domain'),1):
        with a.label_group('spec-reason-'+str(k) if k>=9 else None):
            another=a.unique(); get(A,MEM.C_ARG_NUMBER); a.branch(A,cc.notEqual,k,another)
            string(msg); a.jump(reason_done); a.mark(another)
    string('unsupported_contract')
    a.mark(reason_done)
    string('","objectOffset":'); number(MEM.C_ERROR_NAME)
    string(',"opcodeByte":'); number(MEM.C_ERROR_WIDTH)
    string(',"instruction":"')
    printed=a.unique()
    for k,op in enumerate(('ret','call rel32','push','je rel32','jne rel32','jb rel32',
                           'jae rel32','cmp rsi, imm8','test','movdqu','pshuflw','packed shift','movd',
                           'add r64','sub r64','imul r64','and r64','or r64','xor r64','mov r64'),1):
        with a.label_group('spec-op-'+str(k) if k>=13 else None):
            skip=a.unique(); get(A,MEM.C_QUERY_ITEM_TYPE); a.branch(A,cc.notEqual,k,skip)
            string(op); a.jump(printed); a.mark(skip)
    string('unclassified')
    a.mark(printed); string('","byteWindow":[')
    end_window=a.unique()
    for i in range(8):
        get(A,MEM.C_QUERY_OFFSET); a.branch(A,cc.belowEqual,i,end_window)
        if i: string(',')
        number(MEM.C_QUERY_NAME+i)
    a.mark(end_window); string(']')
    measured=a.unique(); close=a.unique()
    get(A,MEM.C_ARG_NUMBER); a.branch(A,cc.belowEqual,3,measured)
    a.branch(A,cc.notEqual,8,close); a.mark(measured)
    string(',"actual":'); number(MEM.C_ACTUAL_TYPE)
    string(',"limit":'); number(MEM.C_EXPECTED_TYPE)
    a.mark(close)
    # Separate an unsupported proof from a concrete output counterexample.
    with a.label_group('spec-detail'):
        for reason,fields in [
            (10,[('pathBytes',MEM.C_SPEC_WIDTH),('outputByte',MEM.C_SPEC_INDEX),
                 ('inputMask',MEM.C_ACTUAL_TYPE),('allowedMask',MEM.C_EXPECTED_TYPE)]),
            (11,[('pathBytes',MEM.C_SPEC_WIDTH),('outputByte',MEM.C_SPEC_INDEX),
                 ('c',MEM.C_SPEC_COLOR),('a',MEM.C_SPEC_ALPHA),
                 ('actual',MEM.C_ACTUAL_TYPE),('expected',MEM.C_EXPECTED_TYPE)]),
            (12,[('actual',MEM.C_ACTUAL_TYPE),('limit',MEM.C_EXPECTED_TYPE)]),
            (13,[('c',MEM.C_SPEC_COLOR),('a',MEM.C_SPEC_ALPHA)])]:
            skip=a.unique()
            get(A,MEM.C_ARG_NUMBER); a.branch(A,cc.notEqual,reason,skip)
            for key,cell in fields:
                if key=='a': continue
                if key=='c':
                    rgba=a.unique(); pcm=a.unique(); shown=a.unique()
                    get(A,MEM.C_SPEC_STYLE); a.branch(A,cc.equal,1,rgba)
                    a.branch(A,cc.equal,2,pcm)
                    # Bit i selects logical lane i. Inputs follow increasing lane order.
                    scalar=a.unique(); a.branch(A,cc.equal,5,scalar)
                    string(',"laneMask":'); number(MEM.C_SPEC_BINDINGS)
                    a.mark(scalar)
                    string(',"inputs":[')
                    none=a.unique()
                    get(A,MEM.C_SPEC_BINDINGS); a.branch(A,cc.equal,0,none)
                    number(MEM.C_SPEC_COLOR)
                    get(A,MEM.C_SPEC_BINDINGS)
                    for lane in range(4): a.branch(A,cc.equal,1<<lane,none)
                    string(','); number(MEM.C_SPEC_ALPHA)
                    get(A,MEM.C_SPEC_BINDINGS)
                    for pair in (3,5,6,9,10,12): a.branch(A,cc.equal,pair,none)
                    string(','); number(MEM.C_SPEC_THIRD)
                    a.mark(none); string(']'); a.jump(shown)
                    a.mark(pcm); string(',"sample":'); number(MEM.C_SPEC_COLOR); a.jump(shown)
                    a.mark(rgba); string(',"c":'); number(MEM.C_SPEC_COLOR)
                    string(',"a":'); number(MEM.C_SPEC_ALPHA); a.mark(shown)
                else:
                    omit=a.unique()
                    if key in ('pathBytes','outputByte'):
                        get(A,MEM.C_SPEC_STYLE); a.branch(A,cc.equal,5,omit)
                    string(',"'+key+'":'); number(cell)
                    a.mark(omit)
            a.mark(skip)
    string('}')
    a.mark(no_contract)
    done=a.unique(); arity=a.unique(); noarg=a.unique(); after=a.unique()
    names=a.unique(); have_name=a.unique(); no_suggestion=a.unique()
    other=a.unique()
    get(A,MEM.C_ERROR_FORM); a.branch(A,cc.equal,6,done); a.branch(A,cc.notEqual,5,other)
    string(',"span":{"start":'); number(MEM.C_SPAN_START); string(',"end":'); number(MEM.C_SPAN_END); string('}')
    for code,helptext in [
        (350,'Use a contracted kernel or a straight-line i64 function with let and return.'),
        (351,'Choose a nonreserved ASCII C identifier.'),
        (352,'ELF layout, symbol bounds or artifact capacity check failed.'),
        (353,'Use rangeN: LOW HIGH per input. Scalar @spec needs all ranges within -32768..65535.'),
        (354,'Check the slice type, access width, displacement, read order and full store coverage.'),
        (355,'Use decreasing power-of-two loop strides followed by ret.'),
        (356,'Check the opcode and initialize each register before use. Preserve initializer registers.'),
        (357,'Use result: with x0..x2 for scalars, or a matching layout with each: x or lanes: [x1,x0].'),
        (358,'Use widen(slice) and pack_sat for bytes or load(slice) for words. Check the group size.'),
        (359,'Reduce the kernel to 128 names and 512 unique expression nodes.'),
        (109,'Quote exactly one Unicode scalar or one escape in single quotes.'),
        (110,'Use a finite f64 decimal such as 1.0 or 2e-3. Supply digits on both sides of the decimal point.'),
        (341,'Use print(real.text(value)) with import real and stdlib/real.gy, or convert explicitly.'),
        (201,'Check punctuation, braces and separators at this position.'),
        (203,'Start a statement or return the final expression.'),
        (204,'Supply an expression here.'),
        (329,'Use a named field of a record.'),
        (338,'End the binding with a semicolon before a negative result, or place subtraction on the preceding line.'),
        (340,'Use direct self calls as entire returns and include a base case, or remove @tailrec.'),
        (339,'Replace let mut with var. A let binding is immutable.')]:
        with a.label_group('kernel-hint-'+str(code) if code in (357,358,359) else None):
            nxt=a.unique(); get(A,MEM.C_QUERY_HINT); a.branch(A,cc.notEqual,code,nxt)
            string(',"hint":"'+helptext+'"'); a.jump(done); a.mark(nxt)
    a.jump(done); a.mark(other)
    get(A,MEM.C_ERROR_FORM); a.branch(A,cc.notEqual,4,have_name)
    string(',"span":{"start":'); number(MEM.C_SPAN_START); string(',"end":'); number(MEM.C_SPAN_END); string('}')
    string(',"symbol":"main","expected_signature":"fn main([0..4 i64 | 1..4 str]) -> i64 | unit"')
    string(',"hint":"Return i64 for decimal output or unit for explicit output. Use homogeneous i64 or str arguments, or main() with arg_count() and arg_text(i)."')
    a.jump(done); a.mark(have_name)
    get(A,MEM.C_ERROR_WIDTH); a.zero(A,done); a.branch(A,cc.above,128,done)
    get(C,MEM.C_ERROR_NAME); a.add(C,A); a.cmp(C,R13); a.jumpIf(cc.above,done)
    string(',"symbol":"')
    if linux:
        get(C,MEM.C_ERROR_NAME); a.add(C,R12); get(D,MEM.C_ERROR_WIDTH); a.imm(R8,1); a.call('write')
    else:
        get(D,MEM.C_ERROR_WIDTH); get(R8,MEM.C_ERROR_NAME); a.add(R8,R12)
        a.ripAddress(C,a.literal('%.*s')); a.imported('printf')
    get(A,MEM.C_ERROR_FORM); a.branch(A,cc.aboveEqual,2,names)
    string('","argIndex":')
    get(A,MEM.C_ARG_NUMBER); a.zero(A,noarg); number(MEM.C_ARG_NUMBER); a.jump(after)
    a.mark(noarg); string('null'); a.mark(after)
    string(',"span":{"start":'); number(MEM.C_SPAN_START); string(',"end":'); number(MEM.C_SPAN_END)
    string('},"expected":'); get(A,MEM.C_ERROR_FORM); a.nonzero(A,arity)
    type_name(MEM.C_EXPECTED_TYPE); string(',"actual":'); type_name(MEM.C_ACTUAL_TYPE)
    string(',"hint":"Use an expression of the expected type. Conversions are explicit."')
    a.jump(done)
    a.mark(arity); number(MEM.C_EXPECTED_TYPE); string(',"actual":'); number(MEM.C_ACTUAL_TYPE)
    get(A,MEM.C_EXPECTED_TYPE); get(C,MEM.C_ACTUAL_TYPE); a.cmp(A,C); missing=a.unique(); a.jumpIf(cc.above,missing)
    string(',"hint":"Remove extra arguments starting at argIndex."'); a.jump(done)
    a.mark(missing); string(',"hint":"Supply the missing argument at argIndex."')
    a.jump(done); a.mark(names)
    string('","span":{"start":'); number(MEM.C_SPAN_START); string(',"end":'); number(MEM.C_SPAN_END)
    string('}')
    untyped=a.unique(); get(A,MEM.C_LOOKUP_TYPE); a.branch(A,cc.less,1,untyped)
    string(',"expected":'); type_name(MEM.C_LOOKUP_TYPE); a.mark(untyped)
    string(',"suggestions":[')
    a.imm(A,0); a.store(R14,ARENA+MEM.C_REPORT_CANDIDATE*8,A)
    loop=a.unique(); first=a.unique(); a.mark(loop)
    get(A,MEM.C_REPORT_CANDIDATE); get(C,MEM.C_SUGGESTION_COUNT); a.cmp(A,C); a.jumpIf(cc.aboveEqual,no_suggestion)
    a.zero(A,first); string(','); a.mark(first)
    string('{"name":"')
    text=a.unique(); ready=a.unique()
    # The candidate table is sparse on both hosts. Keep the argument
    # registers independent of the arena reader's clobber set.
    def field(offset):
        get(C,MEM.C_REPORT_CANDIDATE); a.mulI(C,MEM.W_SUGGESTIONS)
        a.addI(C,MEM.A_SUGGESTIONS+offset); a.call('fn:get')
    field(3); a.store(R14,ARENA+MEM.C_REPORT_RANK*8,A)
    field(1); a.store(SP,32,A)
    field(0); a.mov(R8,A); a.load(D,SP,32)
    a.branch(R8,cc.greaterEqual,0,text)
    a.neg(R8); a.mulI(R8,32); a.ripAddress(C,'grammar'); a.add(R8,C); a.jump(ready)
    a.mark(text); a.add(R8,R12); a.mark(ready)
    if linux:
        a.mov(C,R8); a.imm(R8,1); a.call('write')
    else:
        a.ripAddress(C,a.literal('%.*s')); a.imported('printf')
    string('","distance":1,"compatible":')
    yes,no,end=a.unique(),a.unique(),a.unique()
    get(A,MEM.C_REPORT_RANK); a.zero(A,yes); a.branch(A,cc.equal,2,no)
    string('null}'); a.jump(end); a.mark(yes); string('true}'); a.jump(end)
    a.mark(no); string('false}'); a.mark(end)
    get(A,MEM.C_REPORT_CANDIDATE); a.addI(A,1); a.store(R14,ARENA+MEM.C_REPORT_CANDIDATE*8,A); a.jump(loop)
    a.mark(no_suggestion); string('],"auto_fix":false,"ambiguous":')
    single=a.unique(); get(A,MEM.C_SUGGESTION_COUNT); a.branch(A,cc.below,2,single)
    string('true'); a.jump(done); a.mark(single); string('false')
    a.mark(done)

def say(a,linux,msg):
    if linux: a.message(msg)
    else:
        a.ripAddress(C,a.literal(msg)); a.imported('printf')

def check_success(a,linux):
    plain=a.unique()
    a.load(A,R14,ARENA+MEM.C_DIAGNOSTIC_MODE*8); a.zero(A,plain)
    say(a,linux,'{"ok":true,"diagnostics":[]}\n')
    if linux: a.quit(0)
    else: a.imm(A,0); a.jump('finish')
    a.mark(plain)

def begin_errors(a,linux):
    # The only entry to recovery mode is a check command. A build or a
    # rebuild always stops immediately, without attempting any recovery.
    a.store(R14,ARENA+MEM.C_REPORT_CODE*8,A)
    a.load(C,R14,ARENA+MEM.C_DIAGNOSTIC_MODE*8); a.zero(C,'report-one')
    a.imm(C,2); a.store(R14,ARENA+MEM.C_DIAGNOSTIC_MODE*8,C)
    a.imm(C,1); a.store(R14,ARENA+MEM.C_REPORT_COUNT*8,C)
    say(a,linux,'{"ok":false,"diagnostics":[')
    a.mark('report-one'); a.load(A,R14,ARENA+MEM.C_REPORT_CODE*8)

def next_error(a,linux,code):
    plain,end,limit=a.unique(),a.unique(),a.unique()
    a.load(A,R14,ARENA+MEM.C_DIAGNOSTIC_MODE*8); a.zero(A,plain)
    say(a,linux,'}')
    a.load(A,SP,code); a.branch(A,cc.aboveEqual,400,end)
    a.load(A,R14,ARENA+MEM.C_REPORT_COUNT*8); a.branch(A,cc.aboveEqual,16,limit)
    a.addI(A,1); a.store(R14,ARENA+MEM.C_REPORT_COUNT*8,A)
    a.call('fn:parse_program'); a.branch(A,cc.greaterEqual,0,end)
    a.store(R14,ARENA+MEM.C_REPORT_CODE*8,A); say(a,linux,','); a.jump('report-one')
    a.mark(limit); say(a,linux,'],"limitReached":true'); closed=a.unique(); a.jump(closed)
    a.mark(end); say(a,linux,'],"limitReached":false')
    a.mark(closed); say(a,linux,',"recovery":"statement-or-function","complete":false}\n')
    if linux: a.quit(1)
    else: a.imm(A,1); a.jump('finish')
    a.mark(plain)

def selector(a,linux):
    # D points at ASCII argv (Linux) or UTF-16 argv (Windows). At most
    # 128 + 1 + 128 characters for a fully qualified name.
    a.imm(C,0); a.lea(R11,R14,ARENA+MEM.C_SELECTOR_BYTES*8)
    loop,end=a.unique(),a.unique(); a.mark(loop)
    if linux: a.loadByte(A,D)
    else: a.load16(A,D)
    a.zero(A,end); a.branch(A,cc.above,127,'usage'); a.branch(C,cc.aboveEqual,257,'usage')
    a.store(R11,0,A); a.addI(R11,8); a.addI(D,1 if linux else 2); a.addI(C,1); a.jump(loop)
    a.mark(end); a.zero(C,'usage'); a.store(R14,ARENA+MEM.C_SELECTOR_SIZE*8,C)

def extract(a,linux):
    # Write exact source bytes without newline translation. Avoid the
    # Windows CRT text mode even when stdout is a redirected regular file.
    a.load(SI,R14,ARENA+MEM.C_EXTRACT_AT*8); a.add(SI,R12); a.load(DI,R14,ARENA+MEM.C_EXTRACT_SIZE*8)
    if linux:
        a.mov(C,SI); a.mov(D,DI); a.imm(R8,1); a.call('write'); a.quit(0)
    else:
        a.imm(C,-11); a.imported('GetStdHandle'); a.mov(B,A)
        loop,send=a.unique(),a.unique(); a.mark(loop)
        a.mov(C,B); a.mov(D,SI); a.mov(R8,DI); a.branch(R8,cc.belowEqual,16384,send)
        a.imm(R8,16384); a.mark(send); a.lea(R9,SP,104)
        a.imm(A,0); a.store(SP,32,A); a.imported('WriteFile'); a.zero(A,'io')
        a.load32(A,SP,104); a.zero(A,'io'); a.add(SI,A); a.sub(DI,A)
        a.jumpIf(cc.notEqual,loop); a.imm(A,0); a.jump('finish')

def inspect_symbols(a,linux):
    """Emit a typed, native source index. No lexical rescanning in this adapter."""
    get,string,number,type_name=json_fields(a,linux)
    ordinary=a.unique()
    get(A,MEM.C_QUERY_MODE); a.zero(A,ordinary)
    legacy=a.unique()
    get(A,MEM.C_GIR_FORMAT); a.zero(A,legacy)
    string('{"ok":true,"ir":{"version":1')
    for label,cell in (
            ('functions',MEM.C_GIR_FUNCTIONS),('blocks',MEM.C_GIR_BLOCKS),
            ('operations',MEM.C_GIR_INSNS),('values',MEM.C_GIR_VALUES),
            ('loopDepth',MEM.C_GIR_DEPTH),('hoisted',MEM.C_GIR_HOISTS),
            ('spills',MEM.C_GIR_SPILLS),('constants',MEM.C_GIR_FOLDS),
            ('calls',MEM.C_GIR_CALLS),('reducedDivisions',MEM.C_GIR_DIVIDES)):
        string(',"'+label+'":'); number(cell)
    string('}}\n')
    if linux: a.quit(0)
    else: a.imm(A,0); a.jump('finish')
    a.mark(legacy)
    def setcell(which,value):
        a.imm(A,value); a.store(R14,ARENA+8*which,A)
    def inc(which):
        get(A,which); a.addI(A,1); a.store(R14,ARENA+8*which,A)
    def query(mode,item=None):
        get(C,MEM.C_QUERY_CURSOR); a.imm(D,mode)
        if item is None: a.imm(R8,0)
        else: get(R8,item)
        a.call('fn:describe'); a.nonzero(A,'io')
    def name(cell):
        # Only lexer-validated identifiers or quote/backslash-free
        # metadata are allowed in these unescaped string fields.
        empty,end=a.unique(),a.unique()
        get(A,cell+1); a.zero(A,empty)
        string('"')
        get(D,cell+1); get(R8,cell); a.add(R8,R12)
        if linux:
            a.mov(C,R8); a.imm(R8,1); a.call('write')
        else:
            a.ripAddress(C,a.literal('%.*s')); a.imported('printf')
        string('"'); a.jump(end); a.mark(empty); string('null'); a.mark(end)
    def span(left,right):
        string('{"start":'); number(left); string(',"end":'); number(right); string('}')
    def comma(cell):
        first=a.unique(); get(A,cell); a.zero(A,first); string(','); a.mark(first)
    def rows(cell,limit,body):
        loop,end=a.unique(),a.unique()
        if limit==MEM.C_FUNCTION_COUNT:
            get(A,MEM.C_QUERY_FIRST); a.store(R14,ARENA+8*cell,A)
        else: setcell(cell,0)
        a.mark(loop); get(A,cell); get(C,limit)
        a.cmp(A,C); a.jumpIf(cc.aboveEqual,end)
        if limit==MEM.C_FUNCTION_COUNT:
            first=a.unique(); get(C,MEM.C_QUERY_FIRST); a.cmp(A,C); a.jumpIf(cc.equal,first)
            string(','); a.mark(first)
        else: comma(cell)
        body(); inc(cell); a.jump(loop); a.mark(end)
    def param(field=False):
        query(4 if field else 1,MEM.C_QUERY_SUBITEM)
        string('{"name":'); name(MEM.C_QUERY_ITEM_NAME); string(',"type":'); type_name(MEM.C_QUERY_ITEM_TYPE)
        if field: string(',"offsetBytes":'); number(MEM.C_QUERY_OFFSET)
        string('}')
    def header():
        string('{"index":'); number(MEM.C_QUERY_CURSOR); string(',"name":'); name(MEM.C_QUERY_NAME)
        string(',"fileIndex":'); number(MEM.C_QUERY_FILE); string(',"span":'); span(MEM.C_QUERY_START,MEM.C_QUERY_END)
    def record():
        query(3); header()
        string(',"payloadBytes":'); number(MEM.C_QUERY_WORDS)
        string(',"fields":['); rows(MEM.C_QUERY_SUBITEM,MEM.C_QUERY_ARITY,lambda:param(True)); string(']}')
    def function():
        query(0); header()
        string(',"module":'); name(MEM.C_QUERY_MODULE); string(',"id":'); name(MEM.C_QUERY_ID)
        string(',"intent":'); name(MEM.C_QUERY_INTENT)
        string(',"body":'); span(MEM.C_QUERY_BODY_START,MEM.C_QUERY_END); string(',"form":')
        block,form_end=a.unique(),a.unique()
        get(A,MEM.C_QUERY_EQUATION); a.zero(A,block); string('"equation"'); a.jump(form_end)
        a.mark(block); string('"block"'); a.mark(form_end)
        string(',"result":'); type_name(MEM.C_QUERY_RESULT)
        string(',"parameters":['); rows(MEM.C_QUERY_SUBITEM,MEM.C_QUERY_ARITY,param)
        string('],"machine":{')
        app=a.unique(); get(A,MEM.C_QUERY_FIRST); a.zero(A,app)
        string('"offsetBasis":"object",'); a.mark(app)
        string('"body":')
        empty,body_end=a.unique(),a.unique()
        get(A,MEM.C_QUERY_BODY); a.zero(A,empty)
        span(MEM.C_QUERY_BODY,MEM.C_QUERY_BODY_LIMIT); a.jump(body_end)
        a.mark(empty); string('null'); a.mark(body_end); string(',"leaf":')
        no_leaf,leaf_end=a.unique(),a.unique()
        get(A,MEM.C_QUERY_LEAF); a.zero(A,no_leaf); span(MEM.C_QUERY_LEAF,MEM.C_QUERY_LEAF_LIMIT); a.jump(leaf_end)
        a.mark(no_leaf); string('null'); a.mark(leaf_end)
        string(',"proof":')
        skip,done=a.unique(),a.unique()
        get(A,MEM.C_QUERY_LEAF); a.zero(A,skip)
        leaf,scope_end=a.unique(),a.unique()
        get(A,MEM.C_QUERY_SYMBOL); a.zero(A,leaf)
        string('{"scope":"function","arithmetic":')
        missing,tested=a.unique(),a.unique()
        get(A,MEM.C_QUERY_CASES); a.zero(A,missing)
        string('"exhaustive","casesPerPath":'); number(MEM.C_QUERY_CASES); a.jump(tested)
        a.mark(missing); string('"unverified"'); a.mark(tested); a.jump(scope_end)
        a.mark(leaf); string('{"scope":"leaf"'); a.mark(scope_end)
        string(',"bytes":'); number(MEM.C_QUERY_CODE_SIZE)
        string(',"instructions":'); number(MEM.C_QUERY_OPS)
        string(',"stackBytes":'); number(MEM.C_QUERY_STACK)
        string(',"branches":'); number(MEM.C_QUERY_BRANCHES)
        string(',"heapAllocations":'); number(MEM.C_QUERY_HEAP)
        string(',"calls":'); number(MEM.C_QUERY_CALLS)
        string(',"spills":'); number(MEM.C_QUERY_SPILLS)
        string(',"simdInstructions":'); number(MEM.C_QUERY_SIMD)
        string(',"checkedFields":'); number(MEM.C_QUERY_CONTRACT)
        string('}'); a.jump(done); a.mark(skip); string('null'); a.mark(done)
        string(',"reservedWords":'); number(MEM.C_QUERY_WORDS)
        string(',"tailTransfers":'); number(MEM.C_QUERY_TAIL)
        string(',"ir":{"instructions":'); number(MEM.C_QUERY_IR_COUNT)
        string(',"blocks":'); number(MEM.C_QUERY_IR_BLOCKS)
        string(',"scheduledLoops":'); number(MEM.C_QUERY_IR_LOOPS)
        string(',"unscheduledLoops":'); number(MEM.C_QUERY_IR_MISSES)
        string(',"spillSlots":'); number(MEM.C_QUERY_IR_SPILLS)
        string(',"inlinedCalls":'); number(MEM.C_QUERY_IR_INLINE)
        string(',"constantDivisions":'); number(MEM.C_QUERY_IR_FOLDS)
        string(',"flags":'); number(MEM.C_QUERY_IR_FLAGS)
        string('}')
        string(',"lifetimes":{"textLoops":'); number(MEM.C_QUERY_REGIONS)
        string(',"retainingLoops":'); number(MEM.C_QUERY_RETAINED)
        string(',"ownerLoops":'); number(MEM.C_QUERY_LOCAL_OWNERS)
        string('}},"calls":[')
        loop,end=a.unique(),a.unique()
        setcell(MEM.C_QUERY_SUBITEM,0); a.mark(loop); get(A,MEM.C_QUERY_EDGE); a.zero(A,end)
        query(2,MEM.C_QUERY_EDGE); comma(MEM.C_QUERY_SUBITEM); string('{"target":'); number(MEM.C_QUERY_TARGET)
        string(',"span":'); span(MEM.C_QUERY_CALL_START,MEM.C_QUERY_CALL_END); string('}')
        inc(MEM.C_QUERY_SUBITEM); a.jump(loop); a.mark(end); string(']}')
    def related(flag,mode):
        loop,end,skip=a.unique(),a.unique(),a.unique()
        setcell(MEM.C_QUERY_CURSOR,0); setcell(MEM.C_QUERY_SUBITEM,0); a.mark(loop)
        get(A,MEM.C_QUERY_CURSOR); get(C,MEM.C_FUNCTION_COUNT); a.cmp(A,C); a.jumpIf(cc.aboveEqual,end)
        query(7); get(A,flag)
        if mode=='direct': a.branch(A,cc.notEqual,1,skip)
        else: a.zero(A,skip)
        comma(MEM.C_QUERY_SUBITEM); query(0)
        string('{"index":'); number(MEM.C_QUERY_CURSOR); string(',"module":'); name(MEM.C_QUERY_MODULE)
        string(',"name":'); name(MEM.C_QUERY_NAME); string(',"id":'); name(MEM.C_QUERY_ID); string('}')
        inc(MEM.C_QUERY_SUBITEM); a.mark(skip); inc(MEM.C_QUERY_CURSOR); a.jump(loop); a.mark(end)
    target='linux-x64' if linux else 'windows-x64'
    intro='{"ok":true,"schema":1,"target":"'+target+'"'
    all_rows,chosen,details,success=a.unique(),a.unique(),a.unique(),a.unique()
    get(A,MEM.C_QUERY_MODE); a.branch(A,cc.equal,1,all_rows)
    a.imm(C,0); a.imm(D,5); a.imm(R8,0); a.call('fn:describe'); a.zero(A,chosen)
    string('{"ok":false,"code":"S509"}\n')
    if linux: a.quit(1)
    else: a.imm(A,1); a.jump('finish')
    a.mark(chosen); get(A,MEM.C_QUERY_MODE); a.branch(A,cc.equal,3,details)
    extract(a,linux)
    a.mark(details); get(A,MEM.C_QUERY_ROOT); a.store(R14,ARENA+MEM.C_QUERY_CURSOR*8,A); query(6)
    string(intro+',"symbol":'); function()
    string(',"dependencies":['); related(MEM.C_DIRECT_CALLER,'direct')
    string('],"callers":['); related(MEM.C_IMPACT,'direct')
    string('],"impact":['); related(MEM.C_IMPACT,'all')
    string(']}\n'); a.jump(success)
    a.mark(all_rows); string(intro+',"functions":[')
    rows(MEM.C_QUERY_CURSOR,MEM.C_FUNCTION_COUNT,function); string('],"structs":[')
    rows(MEM.C_QUERY_CURSOR,MEM.C_STRUCT_COUNT,record); string(']}\n')
    a.mark(success)
    if linux: a.quit(0)
    else: a.imm(A,0); a.jump('finish')
    a.mark(ordinary)
