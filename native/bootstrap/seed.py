"""Optional comparison compiler for trusted source trees, outside the build.

The independent parser and stack emitter below use Gyeol's native host
for file I/O, argument handling and image layout. Their input is the full
compiler manifest. A recompile with this reference core must converge on
the native compiler. This cannot detect shared faults in the host.
"""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import re, sys, subprocess, os, json
if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parent))
from x64 import *
from arena import layout

ROOT=Path(__file__).resolve().parents[1]
MEM,_=layout((ROOT/'src/arena.gy').read_text('ascii'))
UNITS=(ROOT/'platform/sources.txt').read_text('ascii').splitlines()
FRAME_WORDS=4480
CORE_RVA=8388608
HOST={1:'peek',
      2:'pattern',
      3:'get',
      4:'put',
      5:'pool_at',
      6:'pool_put',
      7:'open_image',
      8:'seal_arrays',
      9:'address',
      10:'packed_first',
      11:'packed_begin',
      12:'packed_end',
      13:'packed_seal',
      14:'select_fn',
      15:'pc',
      16:'emit',
      17:'fix',
      22:'object_at',
      23:'output_at',
      24:'write_word',
      25:'move_code'}
EXPORTS={0:'parse_program',18:'source_index',19:'local_offset',20:'diagnostic_location',21:'link_self',28:'describe'}

TOKEN=re.compile(r'\s+|//[^\r\n]*|[a-zA-Z_][a-zA-Z_0-9]*|0[xX][a-fA-F0-9]+|[0-9]+|->|==|!=|<=|>=|&&|\|\||>>>|<<|>>|[.(){}:;,=<>+*/%!&|^~-]')
NAME=re.compile(r'[a-zA-Z_][a-zA-Z_0-9]*')
ORDER={'||':1,'&&':2,'==':3,'!=':3,'<':4,'>':4,'<=':4,'>=':4,'|':5,'^':6,'&':7,'<<':8,'>>':8,'>>>':8,'+':9,'-':9,'*':10,'/':10,'%':10}
COMPARE={'==':cc.equal,'!=':cc.notEqual,'<':cc.less,'>':cc.greater,'<=':cc.lessEqual,'>=':cc.greaterEqual}
SAVED=[B,SI,DI,R12,R13,R14,BP]

def integer(token):
    hex_literal=token[:2].lower()=='0x'
    digits=(token[2:] if hex_literal else token).lstrip('0') or '0'
    if len(digits)>(16 if hex_literal else 19): raise SyntaxError('integer outside seed range')
    return int(digits,16 if hex_literal else 10)

def tokens(path):
    # No token in the bootstrap subset crosses a physical line.
    start=0
    with path.open(encoding='utf-8-sig',newline='') as stream:
        for line in stream:
            at=0
            while at<len(line):
                found=TOKEN.match(line,at)
                if not found:
                    offset=start+len(line[:at].encode())
                    raise SyntaxError(f'{path.name} at offset {offset}: invalid bootstrap token')
                word=found.group()
                if not word.isspace() and not word.startswith('//'): yield word
                at=found.end()
            start+=len(line.encode())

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
                self.need(token[0].isdigit() and name not in self.constants,'invalid constant')
                value=integer(token)*sign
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
        self.need(f.end-f.start<=128*1024,'bootstrap function exceeds 128 KiB')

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
            n=self.name()
            if n=='_' and n not in self.env and n not in self.constants:
                self.require('='); self.expr(); self.require(';')
                return False
            self.need(n in self.env,'unknown binding')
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
        # The most negative word has no positive i64 counterpart.
        if t=='-' and self.peek()[:1].isdigit() and integer(self.peek())==1<<63:
            self.need(d+1<90,'expression too deep')
            self.pop()
            a.imm(A,-(1<<63)); return 'i64'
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
        if t[0].isdigit():
            self.need(integer(t)<2**63,'literal outside seed range')
            a.imm(A,integer(t)); return 'i64'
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

def core_object(work):
    """Assemble only the compiler core, then link the checked platform ABI."""
    decls={}; records={}; constants={}
    for unit in UNITS: Parser(list(tokens(ROOT/unit)),unit,records,constants).functions(decls)
    names=list(decls)
    if len(names)<=max(*HOST,*EXPORTS) or names[0]!='main': raise ValueError('invalid compiler interface')
    for i,expected in HOST.items():
        if names[i]!=expected: raise ValueError('platform slot mismatch')
    if [names[i] for i in EXPORTS]!=['main','unit_of','byte_of','where_at','link_self','describe']:
        raise ValueError('entry slot mismatch')
    a=Assembler()
    # Six entry gates and two local fault stubs before the first function.
    a.bytes.extend(bytes(64))
    a.symbols['zero-fault']=48
    a.symbols['stack-fault']=56
    # The checked host reserves the core up to its writable section.
    # Bound the complete aligned image independently of any one body.
    limit=min(work-CORE_RVA,1<<30)
    for name in names:
        Emitter(a,decls,name,records,constants)
        if align(a.pos,512)>limit: raise ValueError('bootstrap core outside host layout')
    code=a.resolve(0,{'seed-work':work-CORE_RVA})
    code.extend(bytes(align(len(code),512)-len(code)))
    return code,a.functions

def reference(host,win):
    from struct import unpack_from
    def word(at):
        return unpack_from('<I',host,at)[0]
    def put(at,x):
        pack_into('<I',image,at,x)
    raw=word(680)
    assert 4096<=raw<=3145728 and word(684)==CORE_RVA
    assert word(692)==(13 if win else 14)
    # Never copy the candidate compiler core. Discard its unwind rows too.
    image=bytearray(host[:raw])
    code,funcs=core_object(word(696))
    assert CORE_RVA+len(code)<=word(696)
    def jump(at,target):
        assert 4096<=target<word(696)
        pack_into('<Bi',code,at,233,target-CORE_RVA-at-5)
    jump(48,word(688))
    jump(56,word(688))
    if win:
        table=word(492)
        rows=word(672)
        limit=word(292)//12
        assert rows<=limit and table+limit*12<=raw
        image[table+rows*12:table+limit*12]=bytes((limit-rows)*12)
    for idx,fn in enumerate(funcs):
        if idx in HOST:
            jump(fn.start,word(704+idx*4))
            continue
        if idx in EXPORTS:
            jump(list(EXPORTS).index(idx)*8,CORE_RVA+fn.start)
        if win:
            assert rows<limit
            pack_into('<III',image,table+rows*12,CORE_RVA+fn.start,CORE_RVA+fn.end,word(676))
            rows+=1
    if win:
        assert rows==limit and raw==word(612)
        put(156,word(156)-word(608)+len(code))
        put(608,len(code))
    else:
        segment=64+3*56
        assert word(segment+8)==raw
        put(segment+32,len(code))
        put(segment+40,len(code))
    return image+code

def compare():
    if not __debug__: raise RuntimeError('comparison requires assertions')
    win=sys.platform=='win32'
    name='gyeol.exe' if win else 'gyeol-linux-x64'
    host=(ROOT/'build'/name).read_bytes()
    seed=reference(host,win)
    env={'PATH':''}
    if win: env.update({k:os.environ[k] for k in ('SystemRoot','windir')})
    with TemporaryDirectory(dir=ROOT/'build',prefix='oracle-') as d:
        w=Path(d)
        cc=w/name
        cc.write_bytes(seed)
        if not win: cc.chmod(0o755)
        out=w/('observed.exe' if win else 'observed')
        r=subprocess.run([cc,'rebuild','-o',out],cwd=ROOT,env=env,input=b'',capture_output=True,timeout=120)
        assert r.returncode==0 and json.loads(r.stdout)=={'ok':True} and not r.stderr,(r.returncode,r.stdout[:300],r.stderr[:300])
        assert out.read_bytes()==host
    return dict(passed=1,sharedHost=True,independentCore=sha256(seed).hexdigest(),native=sha256(host).hexdigest())

if __name__=='__main__':
    print(json.dumps(compare()))
