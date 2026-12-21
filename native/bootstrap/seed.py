"""Independent stage zero for trusted compiler sources.

Accepts the integer, boolean and immutable record subset used by src/*.gy. It emits deliberately
plain stack code; the installed compiler replaces it with Gyeol-generated code.
This file does not execute source text as Python or call another compiler.
"""
from x64 import *
from target import *
from platform13 import link,dword,core_work
import re
TOKEN=re.compile(r'\s+|//[^\r\n]*|[a-zA-Z_][a-zA-Z_0-9]*|[0-9]+|->|==|!=|<=|>=|&&|\|\||>>>|<<|>>|[.(){}:;,=<>+*/%!&|^~-]')
NAME=re.compile(r'[a-zA-Z_][a-zA-Z_0-9]*')
ORDER={'||':1,'&&':2,'==':3,'!=':3,'<':4,'>':4,'<=':4,'>=':4,'|':5,'^':6,'&':7,'<<':8,'>>':8,'>>>':8,'+':9,'-':9,'*':10,'/':10,'%':10}
COMPARE={'==':cc.equal,'!=':cc.notEqual,'<':cc.less,'>':cc.greater,'<=':cc.lessEqual,'>=':cc.greaterEqual}
SAVED=[B,SI,DI,R12,R13,R14,BP]

def tokens(path):
    text=path.read_text('utf-8-sig')
    if len(text.encode())>1048576: raise ValueError('oversized compiler unit')
    at=0
    while at<len(text):
        found=TOKEN.match(text,at)
        if not found: raise SyntaxError(f'{path.name} at offset {at}: invalid bootstrap token')
        word=found.group()
        if not word.isspace() and not word.startswith('//'): yield word
        at=found.end()

class Parser:
    def __init__(self,toks,label,records,constants):
        self.constants=constants
        self.records=records
        self.toks=toks+['']
        self.label=label
        self.pos=0
    def need(self,ok,reason):
        if not ok: raise SyntaxError(f'{self.label} token {self.pos}: {reason} near {self.toks[self.pos:self.pos+4]!r}')
    def peek(self): return self.toks[self.pos]
    def take(self,tok):
        if self.peek()!=tok: return False
        self.pos+=1
        return True
    def require(self,tok): self.need(self.take(tok),'expected '+tok)
    def pop(self):
        t=self.peek(); self.need(t,'unexpected end'); self.pos+=1; return t
    def name(self):
        t=self.pop(); self.need(NAME.fullmatch(t),'expected identifier'); return t
    def type(self):
        ty=self.pop(); self.need(ty in ('i64','bool') or ty in self.records,'unsupported type'); return ty
    def functions(self,decls):
        while self.peek():
            if self.take('const'):
                name=self.name(); self.require('=')
                sign=-1 if self.take('-') else 1
                token=self.pop(); self.require(';')
                self.need(token.isdigit() and name not in self.constants,'invalid constant')
                value=int(token)*sign
                self.need(-(1<<63)<=value<(1<<63),'constant too large')
                self.constants[name]=value
                continue
            if self.take('struct'):
                name=self.name()
                self.need(name not in decls and name not in self.records,'duplicate record')
                self.require('{')
                fields={}
                while True:
                    key=self.name(); self.require(':'); field=self.type()
                    self.need(field in ('i64','bool') and key not in fields and len(fields)<16,'bad record field')
                    fields[key]=(len(fields)+1,field)
                    if self.take('}'): break
                    self.require(',')
                self.records[name]=fields
                continue
            self.require('fn'); name=self.name(); self.require('(')
            self.need(name not in self.records,'record/function conflict')
            self.need(name not in decls,'duplicate function '+name)
            params={}
            if not self.take(')'):
                while True:
                    n=self.name(); self.require(':')
                    self.need(n not in params and len(params)<127,'invalid parameters')
                    params[n]=self.type()
                    if self.take(')'): break
                    self.require(',')
            self.require('->'); ty=self.type(); start=self.pos
            self.require('{'); depth=1
            while depth:
                t=self.pop(); depth+=(t=='{')-(t=='}')
                self.need(depth<=48,'excessive nesting')
            decls[name]=(params,ty,self.toks[start:self.pos])

def stack(index):
    if not 0<=index<128: raise ValueError('stack slot out of range')
    return 32+index*8

class Emitter(Parser):
    def __init__(self,a,decls,name,records,constants):
        params,self.ty,toks=decls[name]
        super().__init__(toks,name,records,constants)
        self.words=0
        self.a=a; self.decls=decls; self.env={}
        self.exit=a.unique()
        while a.pos%32: a.emit(0x90)
        f=a.begin('gy:'+name,SAVED,128)
        for dst,src in zip(SAVED,args): a.mov(dst,src)
        # Word 127 is outside the temporary range. A checked stack delta of
        # at most 512 KiB maps to a private slice in 16 MiB of RW storage.
        a.ripAddress(A,'seed-work')
        a.mov(R10,SP); a.sub(R10,R15); a.mulI(R10,32); a.add(A,R10)
        a.store(SP,stack(127),A)
        for i,(n,ty) in enumerate(params.items()):
            self.env[n]=(i,ty,False)
            reg=args[i] if i<len(args) else R10
            if i>=len(args):
                if len(params)<=8: a.load(R10,SP,1120+8*(i-len(args)))
                else:
                    a.load(R10,SP,1120)
                    a.load(R10,R10,8*i)
            a.store(SP,stack(i),reg)
        self.need(self.block(),'missing return')
        self.need(not self.peek(),'trailing tokens')
        a.mark(self.exit); a.end(f)
        self.need(f.end-f.start<=65536,'bootstrap body too large')

    def temp(self,index):
        index+=len(self.env)
        self.need(index<127,'seed work frame exhausted')
        return stack(index)

    def block(self):
        self.require('{'); saved=self.env.copy(); returns=False
        while not self.take('}'):
            self.need(not returns,'unreachable statement')
            returns=self.statement()
        self.env=saved
        return returns

    def statement(self):
        a=self.a
        if self.take('return'):
            self.need(self.expr()==self.ty,'return type mismatch')
            self.require(';'); a.jump(self.exit); return True
        if self.peek() in ('let','var'):
            mutable=self.pop()=='var'; n=self.name()
            self.need(n not in self.env and len(self.env)<127,'invalid binding')
            self.require(':'); ty=self.type(); self.require('=')
            self.need(not mutable or ty not in self.records,'seed records are immutable')
            self.need(self.expr()==ty,'initializer type mismatch')
            self.require(';'); index=len(self.env)
            a.store(SP,stack(index),A); self.env[n]=(index,ty,mutable)
        elif self.take('while'):
            body=a.unique(); done=a.unique(); a.mark(body)
            self.need(self.expr()=='bool','expected loop condition')
            a.zero(A,done); self.block(); a.jump(body); a.mark(done)
        elif self.take('if'):
            no=a.unique(); done=a.unique()
            self.need(self.expr()=='bool','expected condition')
            a.zero(A,no); yes_returns=self.block()
            if self.take('else'):
                a.jump(done); a.mark(no)
                no_returns=self.statement() if self.peek()=='if' else self.block()
                a.mark(done)
                return yes_returns and no_returns
            a.mark(no)
        else:
            n=self.name(); self.need(n in self.env,'unknown binding')
            index,ty,mutable=self.env[n]; self.need(mutable,'immutable binding')
            self.require('='); self.need(self.expr()==ty,'assignment type mismatch')
            self.require(';'); a.store(SP,stack(index),A)
        return False

    def reserve(self,ty):
        first=self.words
        self.words+=1+len(self.records[ty])
        self.need(self.words<=FRAME_WORDS,'record area exhausted')
        return first*8

    def term(self,d):
        ty=self.atom(d)
        if self.take('.'):
            key=self.name()
            self.need(ty in self.records and key in self.records[ty],'unknown field')
            index,ty=self.records[ty][key]
            self.a.load(A,A,8*index)
        return ty

    def atom(self,d):
        self.need(d<90,'expression too deep')
        a=self.a; t=self.pop()
        if t=='(':
            ty=self.expr(1,d+1); self.require(')'); return ty
        if t in ('-','!','~'):
            ty=self.term(d+1)
            if t=='-':
                self.need(ty=='i64','unary integer expected'); a.neg(A)
            elif t=='~':
                self.need(ty=='i64','integer expected'); a.emit(0x48,0xf7,0xd0)
            else:
                self.need(ty=='bool','boolean expected'); a.test(A); a.boolean(cc.equal)
            return ty
        if t in ('true','false'):
            a.imm(A,int(t=='true')); return 'bool'
        if t.isdigit():
            self.need(int(t)<2**63,'literal outside seed range')
            a.imm(A,int(t)); return 'i64'
        if self.take('('):
            if t in self.records:
                first=self.reserve(t)
                for i,field in self.records[t].values():
                    if i>1: self.require(',')
                    self.need(self.expr(1,d+1)==field,'record field type')
                    a.load(R11,SP,stack(127)); a.store(R11,first+8*i,A)
                self.require(')')
                a.imm(A,len(self.records[t])); a.store(R11,first,A); a.lea(A,R11,first)
                return t
            self.need(t in self.decls,'unknown function '+t)
            params,ty,_=self.decls[t]
            for i,expected in enumerate(params.values()):
                if i: self.require(',')
                self.need(self.expr(1,d+i+1)==expected,'parameter type mismatch')
                a.store(SP,self.temp(d+i),A)
            self.require(')')
            for i,reg in enumerate(args[:len(params)]): a.load(reg,SP,self.temp(d+i))
            if len(params)>8:
                a.lea(R10,SP,self.temp(d)); a.store(SP,0,R10)
            else:
                for i in range(len(args),len(params)):
                    a.load(R10,SP,self.temp(d+i)); a.store(SP,(i-len(args))*8,R10)
            a.lea(R10,SP,-1120); a.cmp(R10,R15); a.jumpIf(cc.below,'stack-fault')
            a.call('gy:'+t)
            if ty in self.records:
                # A callee slice can be reused by the very next call.
                first=self.reserve(ty)
                a.load(R11,SP,stack(127))
                for i in range(1+len(self.records[ty])):
                    a.load(R10,A,8*i); a.store(R11,first+8*i,R10)
                a.lea(A,R11,first)
            return ty
        if t not in self.env and t in self.constants:
            a.imm(A,self.constants[t]); return 'i64'
        self.need(t in self.env,'unknown name '+t)
        index,ty,_=self.env[t]; a.load(A,SP,stack(index)); return ty

    def expr(self,precedence=1,d=0):
        a=self.a; ty=self.term(d)
        while ORDER.get(self.peek(),0)>=precedence:
            op=self.pop()
            if op in ('&&','||'):
                self.need(ty=='bool','logical condition expected')
                done=a.unique(); a.test(A)
                a.jumpIf(cc.equal if op=='&&' else cc.notEqual,done)
                self.need(self.expr(ORDER[op]+1,d+1)=='bool','boolean expected')
                a.mark(done); continue
            a.store(SP,self.temp(d),A)
            other=self.expr(ORDER[op]+1,d+1)
            self.need(ty==other and (ty=='i64' or op in ('==','!=')),'operand mismatch')
            a.mov(R10,A); a.load(A,SP,self.temp(d))
            if op in COMPARE:
                a.cmp(A,R10); a.boolean(COMPARE[op]); ty='bool'
            elif op in ('&','|','^'):
                a.rr({'&':0x21,'|':0x09,'^':0x31}[op],A,R10)
            elif op in ('<<','>>','>>>'):
                a.mov(C,R10); a.emit(0x48,0xd3,{'<<':0xe0,'>>':0xf8,'>>>':0xe8}[op])
            elif op in ('+','-','*'):
                {'+':a.add,'-':a.sub,'*':a.mul}[op](A,R10)
            else:
                ordinary=a.unique(); done=a.unique()
                a.zero(R10,'zero-fault'); a.branch(R10,cc.notEqual,-1,ordinary)
                if op=='/': a.neg(A)
                else: a.imm(A,0)
                a.jump(done); a.mark(ordinary); a.divide(R10)
                if op=='%': a.mov(A,D)
                a.mark(done)
        return ty

def core_object():
    """Assemble only the compiler core, then link the checked platform ABI."""
    decls={}; records={}; constants={}
    for unit in UNITS: Parser(list(tokens(ROOT/unit)),unit,records,constants).functions(decls)
    names=list(decls)
    if len(names)>MEM.N_FUNCTIONS or names[0]!='main': raise ValueError('invalid compiler interface')
    for i,expected in HOST.items():
        if names[i]!=expected: raise ValueError('platform slot mismatch')
    if [names[i] for i in EXPORTS]!=['main','unit_of','byte_of','where_at','link_self','describe']:
        raise ValueError('entry slot mismatch')
    a=Assembler()
    a.bytes.extend(bytes(2528))
    a.symbols['zero-fault']=1093; a.symbols['stack-fault']=1365
    for name in names: Emitter(a,decls,name,records,constants)
    length=align(a.pos,512)
    # Internal object with just the fields consumed by the reference linker.
    obj=bytearray(1024+length+120+12*len(names))
    for off,n in [(408,length),(404,4096),(412,1024),(492,1024+length),(292,12*(len(names)+10))]:
        dword(obj,off,n)
    obj[1024:1024+a.pos]=a.resolve(0,{'seed-work':core_work()-CORE_RVA})
    for i,f in enumerate(a.functions):
        pack_into('<III',obj,1024+length+120+12*i,4096+f.start,4096+f.end,0)
    return obj

def initial(lib):
    return link(lib,core_object())
