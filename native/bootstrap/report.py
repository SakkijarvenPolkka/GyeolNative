"""Render the same type and arity records in both native command-line hosts."""
from x64 import *
from target import ARENA

def report_details(a,linux):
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
        for i,label in [(-2,'i64|bool|str'),(-1,'[i64;N]'),(0,'unit'),(1,'i64'),(2,'bool'),(3,'str')]:
            nxt=a.unique(); get(A,cell); a.branch(A,cc.notEqual,i,nxt)
            string('"'+label+'"'); a.jump(done); a.mark(nxt)
        string('"[i64;'); number(cell,-4); string(']"')
        a.mark(done)
    done=a.unique(); arity=a.unique(); noarg=a.unique(); after=a.unique()
    get(A,52); a.zero(A,done); a.branch(A,cc.above,128,done)
    get(C,53); a.add(C,A); a.cmp(C,R13); a.jumpIf(cc.above,done)
    string(',"symbol":"')
    if linux:
        get(C,53); a.add(C,R12); get(D,52); a.imm(R8,1); a.call('write')
    else:
        get(D,52); get(R8,53); a.add(R8,R12)
        a.ripAddress(C,a.literal('%.*s')); a.imported('printf')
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
    a.mark(done)
