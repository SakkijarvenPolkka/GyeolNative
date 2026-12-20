"""Render the same type and arity records in both native command-line hosts."""
from x64 import *
from target import ARENA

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
        for i,label in [(-2,'i64|bool|str'),(-1,'[i64;N]'),(0,'unit'),(1,'i64'),(2,'bool'),(3,'str'),(4097,'Result')]:
            nxt=a.unique(); get(A,cell); a.branch(A,cc.notEqual,i,nxt)
            string('"'+label+'"'); a.jump(done); a.mark(nxt)
        arr=a.unique()
        get(A,cell); a.branch(A,cc.less,5000,arr)
        a.subI(A,5000); get(C,84); a.cmp(A,C); a.jumpIf(cc.aboveEqual,arr)
        string('"')
        get(A,cell); a.subI(A,5000); a.mulI(A,56*8); a.add(A,R14)
        a.load(R8,A,ARENA+(1085000+3)*8); a.load(D,A,ARENA+(1085000+4)*8)
        a.add(R8,R12)
        if linux:
            a.mov(C,R8); a.imm(R8,1); a.call('write')
        else:
            a.ripAddress(C,a.literal('%.*s')); a.imported('printf')
        string('"'); a.jump(done)
        a.mark(arr); string('"[i64;'); number(cell,-4); string(']"')
        a.mark(done)
    return get,string,number,type_name

def report_details(a,linux):
    get,string,number,type_name=json_fields(a,linux)
    done=a.unique(); arity=a.unique(); noarg=a.unique(); after=a.unique()
    names=a.unique(); have_name=a.unique(); no_suggestion=a.unique()
    other=a.unique()
    get(A,59); a.branch(A,cc.notEqual,5,other)
    string(',"span":{"start":'); number(57); string(',"end":'); number(58); string('}')
    a.jump(done); a.mark(other)
    get(A,59); a.branch(A,cc.notEqual,4,have_name)
    string(',"span":{"start":'); number(57); string(',"end":'); number(58); string('}')
    string(',"symbol":"main","expected_signature":"fn main([0..4 i64 | 1..4 str]) -> i64 | unit"')
    string(',"hint":"Use homogeneous arguments, or main() with arg_count() and arg_text(i)."')
    a.jump(done); a.mark(have_name)
    get(A,52); a.zero(A,done); a.branch(A,cc.above,128,done)
    get(C,53); a.add(C,A); a.cmp(C,R13); a.jumpIf(cc.above,done)
    string(',"symbol":"')
    if linux:
        get(C,53); a.add(C,R12); get(D,52); a.imm(R8,1); a.call('write')
    else:
        get(D,52); get(R8,53); a.add(R8,R12)
        a.ripAddress(C,a.literal('%.*s')); a.imported('printf')
    get(A,59); a.branch(A,cc.aboveEqual,2,names)
    string('","argIndex":')
    get(A,56); a.zero(A,noarg); number(56); a.jump(after)
    a.mark(noarg); string('null'); a.mark(after)
    string(',"span":{"start":'); number(57); string(',"end":'); number(58)
    string('},"expected":'); get(A,59); a.nonzero(A,arity)
    type_name(54); string(',"actual":'); type_name(55)
    string(',"hint":"Use an expression of the expected type. Conversions are explicit."')
    a.jump(done)
    a.mark(arity); number(54); string(',"actual":'); number(55)
    get(A,54); get(C,55); a.cmp(A,C); missing=a.unique(); a.jumpIf(cc.above,missing)
    string(',"hint":"Remove extra arguments starting at argIndex."'); a.jump(done)
    a.mark(missing); string(',"hint":"Supply the missing argument at argIndex."')
    a.jump(done); a.mark(names)
    string('","span":{"start":'); number(57); string(',"end":'); number(58)
    string('}')
    untyped=a.unique(); get(A,90); a.branch(A,cc.less,1,untyped)
    string(',"expected":'); type_name(90); a.mark(untyped)
    string(',"suggestions":[')
    a.imm(A,0); a.store(R14,ARENA+91*8,A)
    loop=a.unique(); first=a.unique(); a.mark(loop)
    get(A,91); get(C,88); a.cmp(A,C); a.jumpIf(cc.aboveEqual,no_suggestion)
    a.zero(A,first); string(','); a.mark(first)
    string('{"name":"')
    text=a.unique(); ready=a.unique()
    get(A,91); a.mulI(A,32); a.add(A,R14)
    a.load(R8,A,ARENA+1102000*8); a.load(D,A,ARENA+1102001*8)
    a.load(R10,A,ARENA+1102003*8); a.store(R14,ARENA+96*8,R10)
    a.branch(R8,cc.greaterEqual,0,text)
    a.neg(R8); a.mulI(R8,32); a.ripAddress(C,'grammar'); a.add(R8,C); a.jump(ready)
    a.mark(text); a.add(R8,R12); a.mark(ready)
    if linux:
        a.mov(C,R8); a.imm(R8,1); a.call('write')
    else:
        a.ripAddress(C,a.literal('%.*s')); a.imported('printf')
    string('","distance":1,"compatible":')
    yes,no,end=a.unique(),a.unique(),a.unique()
    get(A,96); a.zero(A,yes); a.branch(A,cc.equal,2,no)
    string('null}'); a.jump(end); a.mark(yes); string('true}'); a.jump(end)
    a.mark(no); string('false}'); a.mark(end)
    get(A,91); a.addI(A,1); a.store(R14,ARENA+91*8,A); a.jump(loop)
    a.mark(no_suggestion); string('],"auto_fix":false,"ambiguous":')
    single=a.unique(); get(A,88); a.branch(A,cc.below,2,single)
    string('true'); a.jump(done); a.mark(single); string('false')
    a.mark(done)

def say(a,linux,msg):
    if linux: a.message(msg)
    else:
        a.ripAddress(C,a.literal(msg)); a.imported('printf')

def check_success(a,linux):
    plain=a.unique()
    a.load(A,R14,ARENA+86*8); a.zero(A,plain)
    say(a,linux,'{"ok":true,"diagnostics":[]}\n')
    if linux: a.quit(0)
    else: a.imm(A,0); a.jump('finish')
    a.mark(plain)

def begin_errors(a,linux):
    # The only entry to recovery mode is a check command. A build or a
    # rebuild always stops immediately, without attempting any recovery.
    a.store(R14,ARENA+93*8,A)
    a.load(C,R14,ARENA+86*8); a.zero(C,'report-one')
    a.imm(C,2); a.store(R14,ARENA+86*8,C)
    a.imm(C,1); a.store(R14,ARENA+94*8,C)
    say(a,linux,'{"ok":false,"diagnostics":[')
    a.mark('report-one'); a.load(A,R14,ARENA+93*8)

def next_error(a,linux,code):
    plain,end,limit=a.unique(),a.unique(),a.unique()
    a.load(A,R14,ARENA+86*8); a.zero(A,plain)
    say(a,linux,'}')
    a.load(A,SP,code); a.branch(A,cc.aboveEqual,400,end)
    a.load(A,R14,ARENA+94*8); a.branch(A,cc.aboveEqual,16,limit)
    a.addI(A,1); a.store(R14,ARENA+94*8,A)
    a.call('fn:parse_program'); a.branch(A,cc.greaterEqual,0,end)
    a.store(R14,ARENA+93*8,A); say(a,linux,','); a.jump('report-one')
    a.mark(limit); say(a,linux,'],"limitReached":true'); closed=a.unique(); a.jump(closed)
    a.mark(end); say(a,linux,'],"limitReached":false')
    a.mark(closed); say(a,linux,',"recovery":"statement-or-function","complete":false}\n')
    if linux: a.quit(1)
    else: a.imm(A,1); a.jump('finish')
    a.mark(plain)

def selector(a,linux):
    # D points at ASCII argv (Linux) or UTF-16 argv (Windows). At most
    # 128 + 1 + 128 characters for a fully qualified name.
    a.imm(C,0); a.lea(R11,R14,ARENA+201*8)
    loop,end=a.unique(),a.unique(); a.mark(loop)
    if linux: a.loadByte(A,D)
    else: a.load16(A,D)
    a.zero(A,end); a.branch(A,cc.above,127,'usage'); a.branch(C,cc.aboveEqual,257,'usage')
    a.store(R11,0,A); a.addI(R11,8); a.addI(D,1 if linux else 2); a.addI(C,1); a.jump(loop)
    a.mark(end); a.zero(C,'usage'); a.store(R14,ARENA+200*8,C)

def extract(a,linux):
    # Write exact source bytes without newline translation. Avoid the
    # Windows CRT text mode even when stdout is a redirected regular file.
    a.load(SI,R14,ARENA+157*8); a.add(SI,R12); a.load(DI,R14,ARENA+158*8)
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
    get(A,101); a.zero(A,ordinary)
    def setcell(which,value):
        a.imm(A,value); a.store(R14,ARENA+8*which,A)
    def inc(which):
        get(A,which); a.addI(A,1); a.store(R14,ARENA+8*which,A)
    def query(mode,item=None):
        get(C,102); a.imm(D,mode)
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
        setcell(cell,0); a.mark(loop); get(A,cell); get(C,limit)
        a.cmp(A,C); a.jumpIf(cc.aboveEqual,end); comma(cell)
        body(); inc(cell); a.jump(loop); a.mark(end)
    def param(field=False):
        query(4 if field else 1,103)
        string('{"name":'); name(150); string(',"type":'); type_name(152)
        if field: string(',"offsetBytes":'); number(153)
        string('}')
    def header():
        string('{"index":'); number(102); string(',"name":'); name(128)
        string(',"fileIndex":'); number(132); string(',"span":'); span(130,131)
    def record():
        query(3); header()
        string(',"payloadBytes":'); number(148)
        string(',"fields":['); rows(103,142,lambda:param(True)); string(']}')
    def function():
        query(0); header()
        string(',"module":'); name(133); string(',"id":'); name(135)
        string(',"intent":'); name(137)
        string(',"body":'); span(139,131); string(',"form":')
        block,form_end=a.unique(),a.unique()
        get(A,140); a.zero(A,block); string('"equation"'); a.jump(form_end)
        a.mark(block); string('"block"'); a.mark(form_end)
        string(',"result":'); type_name(141)
        string(',"parameters":['); rows(103,142,param)
        string('],"machine":{"body":'); span(144,145); string(',"leaf":')
        no_leaf,leaf_end=a.unique(),a.unique()
        get(A,146); a.zero(A,no_leaf); span(146,147); a.jump(leaf_end)
        a.mark(no_leaf); string('null'); a.mark(leaf_end)
        string(',"reservedWords":'); number(148); string('},"calls":[')
        loop,end=a.unique(),a.unique()
        setcell(103,0); a.mark(loop); get(A,143); a.zero(A,end)
        query(2,143); comma(103); string('{"target":'); number(154)
        string(',"span":'); span(155,156); string('}')
        inc(103); a.jump(loop); a.mark(end); string(']}')
    def related(flag,mode):
        loop,end,skip=a.unique(),a.unique(),a.unique()
        setcell(102,0); setcell(103,0); a.mark(loop)
        get(A,102); get(C,4); a.cmp(A,C); a.jumpIf(cc.aboveEqual,end)
        query(7); get(A,flag)
        if mode=='direct': a.branch(A,cc.notEqual,1,skip)
        else: a.zero(A,skip)
        comma(103); query(0)
        string('{"index":'); number(102); string(',"module":'); name(133)
        string(',"name":'); name(128); string(',"id":'); name(135); string('}')
        inc(103); a.mark(skip); inc(102); a.jump(loop); a.mark(end)
    target='linux-x64' if linux else 'windows-x64'
    intro='{"ok":true,"schema":1,"target":"'+target+'"'
    all_rows,chosen,details,success=a.unique(),a.unique(),a.unique(),a.unique()
    get(A,101); a.branch(A,cc.equal,1,all_rows)
    a.imm(C,0); a.imm(D,5); a.imm(R8,0); a.call('fn:describe'); a.zero(A,chosen)
    string('{"ok":false,"code":"S509"}\n')
    if linux: a.quit(1)
    else: a.imm(A,1); a.jump('finish')
    a.mark(chosen); get(A,101); a.branch(A,cc.equal,3,details)
    extract(a,linux)
    a.mark(details); get(A,159); a.store(R14,ARENA+102*8,A); query(6)
    string(intro+',"symbol":'); function()
    string(',"dependencies":['); related(160,'direct')
    string('],"callers":['); related(161,'direct')
    string('],"impact":['); related(161,'all')
    string(']}\n'); a.jump(success)
    a.mark(all_rows); string(intro+',"functions":[')
    rows(102,4,function); string('],"structs":[')
    rows(102,84,record); string(']}\n')
    a.mark(success)
    if linux: a.quit(0)
    else: a.imm(A,0); a.jump('finish')
    a.mark(ordinary)
