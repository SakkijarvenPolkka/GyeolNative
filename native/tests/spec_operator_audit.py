"""Independent CLI audit for @spec operators. Run with -I -B -S.

Use --compiler PATH for a staged binary and --reference PATH for an
independent baseline. --report NEW.json preserves all observations, including
failures. Exit 1 means at least one contract or diagnostic check failed.
"""
import argparse
from codecs import BOM_UTF8
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import re
import sys
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, suffix, dev_success

if not __debug__:
    raise SystemExit('The native test helpers require assertions.')

# Infix and prefix pairs are specified independently of compiler internals.
# Division uses an exact multiple. Remainder uses a nonnegative domain.
PAIRS = [
    ('add','x0','+','3','add(x0,3)','x+3',lambda x:x+3),
    ('sub','x0','-','3','sub(x0,3)','x-3',lambda x:x-3),
    ('mul','x0','*','3','mul(x0,3)','x*3',lambda x:x*3),
    ('div','mul(x0,3)','/','3','div(mul(x0,3),3)','x',lambda x:x),
    ('mod','x0','%','2','mod(x0,2)','x&1',lambda x:x%2),
    ('band','x0','&','5','band(x0,5)','x&5',lambda x:x&5),
    ('bor','x0','|','2','bor(x0,2)','x|2',lambda x:x|2),
    ('bxor','x0','^','7','bxor(x0,7)','x^7',lambda x:x^7),
    ('left','x0','<<','1','mul(x0,2)','x*2',lambda x:x<<1),
    ('logical','mul(x0,2)','>>>','1','div(mul(x0,2),2)','x',lambda x:(x*2)>>1),
    ('signed','sub(mul(x0,2),1)','>>','1',
     'div(sub(sub(mul(x0,2),1),band(sub(mul(x0,2),1),1)),2)',
     'x-1',lambda x:(2*x-1)>>1),
]
EXPORTS = ('build','object','header','proof')
ALL = ('check','plain','export','fix',*EXPORTS)
MANY = ('check-many','fix-many','build-many')
# A valid first file with repeated tokens prevents a global byte search from
# accidentally finding the right file. No final newline precedes the join.
LEAD = BOM_UTF8+'// 앞 파일 🧭 << >> >>>\r\nfn prior(x:i64)->i64{return (x+3) << 1;}'.encode()
TRAIL = b'fn after(y:i64)->i64{return y ^ 7;}\n'
COMMENT = '// 결 🧪 + - * / % & | ^ << >> >>> abs mul(x0,2)'

def scalar(ref,body='x',domain='0 7',poly=False):
    mode='proof:poly ' if poly else ''
    return (f'@spec {{range0:{domain} {mode}result:{ref}}}\n'
            f'fn probe(x:i64)->i64{{return {body};}}\n'
            'fn main(n:i64)->i64{return probe(n);}\n')

def pair(body):
    return ('@spec {range0:0 3 range1:0 3 result:add(x0,x1)}\n'
            f'fn probe(x:i64,y:i64)->i64{{return {body};}}\n'
            'fn main(n:i64)->i64{return probe(n&3,(n >>> 2)&3);}\n')

def marked(text,first_line=False):
    """The expected site is part of the fixture. The compiler never sees the markers."""
    before,rest=text.split('«')
    token,after=rest.split('»')
    assert token and token.isascii()
    prefix='' if first_line else COMMENT+'\n'
    left=BOM_UTF8+(prefix+before).replace('\n','\r\n').encode()
    raw=left+token.encode()+after.replace('\n','\r\n').encode()
    start=len(left)
    line=left.count(b'\n')+1
    col=start-left.rfind(b'\n')-(len(BOM_UTF8) if line==1 else 0)
    return raw,dict(offset=start,line=line,column=col,span=dict(start=start,end=start+len(token)))

# Check meaning-bearing tokens, not complete English sentences or private IDs.
# Generic guidance about positional inputs does not explain an illegal operator.
# The description of a shift can appear in the contextual message.
# Its actionable rewrite and safety conditions must still be in the hint.
ROLES = {
    'signed':r'\bsigned\b|\barithmetic\b|\bsar\b',
    'logical':r'zero.fill|logical|\bshr\b',
}
HINTS = {
    'left':(r'<<|\bshl\b|left shift',r'\bmul\b|multipl',r'i64|overflow|fit|range'),
    'signed':(r'(?<!>)>>(?!>)|\bsar\b',r'round|negative|floor',r'\bband\b',r'\bdiv\b'),
    'logical':(r'>>>|\bshr\b',r'non.negative|nonnegative|unsigned',r'\bdiv\b'),
    'lane-left':(r'lane|kernel',r'\bmul\b',r'\bshl_words\b',r'saturat|255'),
    'lane-signed':(r'lane|kernel',r'\bdiv\b',r'\bband\b',r'\bsar_words\b'),
    'lane-logical':(r'lane|kernel',r'\bdiv\b',r'\bshr_words\b',r'u8|unsigned|nonnegative'),
    'poly':(r'poly',r'add|subtract|multipli|\bmul\b'),
    'word':(r'kernel|simd',r'16.bit|word|lane'),
    'literal':(r'integer|literal',r'shift|comput|evaluat'),
    'constant':(r'integer|literal',r'constant|comput|evaluat|expression'),
    'body-shift':(r'shift|>>>|>>',r'body|bodies|scalar',r'equivalent|cannot|unavailable|unsupported'),
    'body-div':(r'division|divide|/',r'body|bodies|scalar|supported|allowed'),
    'body-rem':(r'remainder|modulo|%',r'body|bodies|scalar|supported|allowed'),
    'unary':(r'operation|operator|prefix|binary|formula',r'allow|only|use|instead|supported'),
    'arity':(r'argument|operand|parameter',r'two|both|binary|first|second'),
    'group':(r'parenthes|group',r'remove|call|omit|use'),
    'unknown':(r'operator|call|function|formula|operation|prefix',r'use|only|supported|allow|valid|instead'),
    'comparison':(r'compar|boolean|predicate|operator|formula',r'use|only|supported|allow|instead'),
}

def check_hint(key,reply):
    hint=reply.get('hint') or ''
    message=reply.get('message') or ''
    if key in ROLES and not re.search(ROLES[key],message+' '+hint,re.I):
        return 'missing shift semantics for '+key
    if key=='earlier':
        return 'later shift stole the first error' if re.search(r'shift|<<|>>',hint,re.I) else ''
    rules=HINTS.get(key,(rf'\b{key}\b',))
    missing=[pattern for pattern in rules if not re.search(pattern,hint,re.I)]
    return ('need applicable guidance for '+key) if missing else ''

def digest(data):
    return sha256(data).hexdigest()

def identity(exe):
    return dict(path=str(exe),sha256=digest(exe.read_bytes()))

def issues_for(d,code,location,hint_key):
    problems=[]
    if not d.get('message'): problems.append('missing message')
    if d.get('code')!=code: problems.append('wrong error code')
    if any(d.get(k)!=v for k,v in location.items()): problems.append('wrong location')
    if hint_key:
        problem=check_hint(hint_key,d)
        if problem: problems.append(problem)
    return problems

class Audit:
    def __init__(self,exe,reference):
        self.exe=exe
        self.reference=reference
        self.rows=[]
        self.sources={}

    def launch(self,name,mode,sources,*,reject=False,target=None,reference=False,inputs=()):
        exe=self.reference if reference else self.exe
        row=dict(case=name,mode=mode,issues=[],units=[],reject=reject)
        if target: row['target']=target
        if reference: row['reference']=True
        self.rows.append(row)
        with TemporaryDirectory(prefix='g09-spec-') as tmp:
            folder=Path(tmp)
            units=[]
            for i,raw in enumerate(sources):
                key=digest(raw)
                self.sources[key]=raw.decode('utf8')
                row['units'].append(key)
                path=folder/f'part{i+1}.gy'
                path.write_bytes(raw)
                units.append(path)
            output=folder/('product'+(suffix if mode.startswith('build') else '.out'))
            if mode=='plain': args=['check',*units]
            elif mode=='export': args=['check','--export',*units,'--json']
            elif mode in ('check','check-many'): args=[mode,*units,'--json']
            elif mode in ('fix','fix-many'):
                args=['check' if mode=='fix' else 'check-many',*units,'--json','--fix-suggestions']
            elif mode=='build-many': args=[mode,'-o',output,*units]
            else: args=[mode,*units,'-o',output]
            if target: args+=['--target',target]
            try:
                p=invoke([exe,*([] if reference else ['dev']),*args],folder,None,timeout=60)
                msg=json.loads(p.stdout)
                if not isinstance(msg,dict): raise ValueError('expected a JSON object')
            except (AssertionError,OSError,ValueError,TimeoutExpired) as exc:
                row['issues'].append('CLI failure: '+str(exc))
                return row,{},None
            row.update(exit=p.returncode,reply=msg)
            if p.returncode!=int(reject) or msg.get('ok') is not (not reject):
                row['issues'].append('unexpected status')
            if any(not path.is_file() or path.read_bytes()!=raw for path,raw in zip(units,sources)):
                row['issues'].append('source changed')
            written=set(folder.iterdir())-set(units)
            want={output} if not reject and mode in (*EXPORTS,'build-many') else set()
            if written!=want:
                row['issues'].append('unexpected artifact set')
                row['written']=sorted(f.name for f in written)
            if mode in ('fix','fix-many'):
                ds=msg.get('diagnostics')
                if (not isinstance(ds,list) or len(ds)!=1 or not isinstance(ds[0],dict)
                    or msg.get('complete') is not False):
                    row['issues'].append('invalid recovery envelope')
                    return row,{},None
                msg=ds[0]
            data=None
            if output in want and not output.is_file():
                row['issues'].append('missing output file')
            if output in want and output.is_file():
                data=output.read_bytes()
                row['sha256']=digest(data)
                if inputs:
                    try:
                        row['values']=[int(invoke([output,str(i)],folder).stdout) for i in inputs]
                    except (AssertionError,OSError,ValueError,TimeoutExpired) as exc:
                        row['issues'].append('execution failure: '+str(exc))
            return row,msg,data

    def reject(self,name,text,key,code='S357',modes=('check',),*,first_line=False,index=2):
        raw,site=marked(text,first_line)
        for mode in modes:
            units=[raw]
            expected=site.copy()
            if mode in MANY:
                units=[LEAD,TRAIL]
                units.insert(index-1,raw)
                expected['fileIndex']=index
            row,d,_=self.launch(name,mode,units,reject=True)
            row.update(expectedCode=code,expected=expected,hintKind=key,
                       token=raw[site['offset']:site['span']['end']].decode())
            row['issues']+=issues_for(d,code,expected,key)

    def diagnostics(self):
        for name,left,op,right,_,body,_ in PAIRS:
            bad=f'{left} «{op}» {right}'
            domain='-4 3' if name=='signed' else '0 7'
            self.reject(name+'-direct',scalar(bad,body,domain),name,first_line=True)
            # The second argument used to blame the opening function name.
            modes=ALL+MANY if name in ('left','add','bxor') else ('check','fix-many')
            self.reject(name+'-nested',scalar(f'add(0,{bad})',body,domain),name,modes=modes)
        for name,ref,key in [
                ('grouped','add(0,(x0 «^» 1))','bxor'),
                ('deep','sub(0,add(0,x0 «|» 1))','bor'),
                ('first-arg','add(x0 «*» 2,0)','mul'),
                ('operand','add(x0,1) «+» 3','add'),
                ('cmp','add(0,x0 «<=» 2)','comparison'),
                ('bool','add(0,x0 «&&» 1)','comparison'),
                ('call','add(0,«abs»(x0))','unknown'),
                ('no-prefix-match','«shl_more»(x0,1)','unknown'),
                ('inner-shift','add(x0,(mul(x0,2) «>>» 1))','signed'),
                ('word','«shr_words»(x0,1)','word'),
                ('named','add(0,shl(x0,«64»))','body-shift'),
                ('signed-name','sar(x0,«64»)','body-shift'),
                ('logical-name','shr(x0,«64»)','body-shift'),
                ('before-later','add(0,x0 «^» (x0 << 1))','bxor'),
                ('multiline','add(0, // >> 결\n x0\n  «+» 2)','add'),
                ('comparison-first','add(0,x0 «!=» (x0 << 2))','comparison'),
                ('negative-literal','add(0,((x0) «-» -1))','sub'),
                ('unary','add(0,«~»x0)','unary'),
                ('extra-argument','add(x0,0«,»1)','arity'),
                ('missing-argument','add(x0«)»','arity'),
                ('group-only','«(»x0)','group'),
                ('unknown-in-group','add(0,(«bad»(x0 << 1)))','unknown'),
                ('unknown-input','add(«z»+x0,x0 << 1)','earlier'),
                ('earlier-error','«unknown»(x0 << 1)','earlier')]:
            self.reject(name,scalar(ref),key,modes=('check','check-many'),index=3)
        # These glyphs precede the token on the same physical line. A
        # code-point column (or counting the BOM as three columns) is wrong.
        glyphs="fn glyph()->i64{return '결'+'🧭';} "
        for kind,op in [('add','+'),('logical','>>>')]:
            self.reject('utf8-'+kind,glyphs+scalar(f'add(x0,x0 «{op}» 2)'),kind,
                        modes=('check','fix-many','build-many'),first_line=True,index=3)
        for name,fields,key in [
                ('each','u8 each:add(0,x «|» 2)','bor'),
                ('lanes','u8x2 lanes:[x1,add(x0 «+» 1,0)]','add'),
                ('byte-left','u8 each:add(0,x «<<» 1)','lane-left'),
                ('word-right','i16 each:add(0,x «>>» 1)','lane-signed'),
                ('byte-right','u8x2 lanes:[x0,add(x1 «>>>» 1,0)]','lane-logical'),
                ('word-name','u8 each:add(0,«shr_words»(x,1))','lane-logical')]:
            self.reject(name,f'@spec {{layout:{fields}}}\nfn main()->unit{{}}',key,
                        modes=('check','check-many'))
        self.reject('zero-shift',scalar('x0 «<<» 0','x << 0'),'left',modes=ALL)
        self.reject('poly',scalar('x0 «>>» 1',poly=True),'poly')
        self.reject('poly-rem',scalar('x0','x «%» 2',poly=True),'poly','S350')
        self.reject('poly-plus',scalar('x0 «+» 1','x+1',poly=True),'poly')
        self.reject('low-bound',scalar('x0',domain='1 «+» 1 3'),'constant','S353')
        self.reject('high-bound',scalar('x0',domain='0 1 «==» 3'),'constant','S353')
        self.reject('bound',scalar('x0',domain='0 1 «<<» 3'),'literal','S353')
        self.reject('budget','@spec {layout:u8 budget:8 «<<» 1 each:x}\nfn main()->unit{}','literal')
        self.reject('budget-product','@spec {layout:u8 budget:8 «*» 2 each:x}\nfn main()->unit{}','constant')
        self.reject('overflow-first',scalar('x0',domain='0 «9223372036854775808» << 1'),'earlier','S104')
        self.reject('overflow-in-group',scalar('add(0,(«9223372036854775808» << 1))'),'earlier','S104')
        for name,op,ref,key in [('body-left','<<','mul(x0,2)','body-shift'),
                                ('body-right','>>','div(x0,2)','body-shift'),
                                ('body-logical','>>>','div(x0,2)','body-shift'),
                                ('body-div','/','div(x0,2)','body-div'),
                                ('body-rem','%','mod(x0,2)','body-rem')]:
            body=f'x «{op}» 2' if op in ('/','%') else f'x {op} «64»'
            self.reject(name,scalar(ref,body),key,'S350',
                        ALL+MANY if op in ('<<','/') else ('check','fix-many'))
        self.reject('unknown-before-body',scalar('«unknown»(x0,2)','x << 1'),'earlier')
        self.reject('unused-shift',scalar('x0').replace('return x;','let dead=x << «x»;return x;'),
                    'body-shift','S350')

    def positives(self):
        # Each proposed prefix form is compiled with the same body, inputs
        # and surrounding expression as its rejected nested infix partner.
        for name,_,_,_,prefix,body,oracle in PAIRS:
            lo=-4 if name=='signed' else 0
            hi=lo+7
            formula=f'add(0,{prefix})'
            raw=scalar(formula,body,f'{lo} {hi}').encode()
            values=list(range(lo,hi+1))
            self.verify(name+'-fixed',raw,formula,values,oracle)
        # The ordinary caller uses a shift outside @spec. Its 16 possible
        # inputs enumerate both coordinates of the entire declared box.
        text=COMMENT+'\n'+pair('x+y')
        raw=BOM_UTF8+text.replace('\n','\r\n').encode()
        def expected(n): return n%4+n//4
        self.verify('pair-fixed',raw,'add(x0,x1)',range(16),expected)
        units=[LEAD,raw,TRAIL]
        for mode in ('check-many','build-many'):
            inputs=range(16) if mode=='build-many' else ()
            row,reply,data=self.launch('pair-many',mode,units,inputs=inputs)
            if inputs and row.get('values')!=[expected(n) for n in inputs]:
                row['issues'].append('multi-file output differs from independent arithmetic')
            if self.reference:
                _,baseline,old=self.launch('pair-many',mode,units,reference=True)
                if data!=old or baseline!={'ok':True} or reply!=dev_success():
                    row['issues'].append('multi-file output differs from reference')

    def verify(self,name,raw,formula,values,oracle):
        row,checked,_=self.launch(name,'check',[raw])
        if self.reference:
            _,baseline,_=self.launch(name,'check',[raw],reference=True)
            if baseline!={'ok':True} or checked!=dev_success(): row['issues'].append('check output differs from reference')
        for target in (host, 'linux-x64' if host=='windows-x64' else 'windows-x64'):
            results={}
            outputs={}
            for mode in EXPORTS:
                inputs=values if mode=='build' and target==host else ()
                row,_,data=self.launch(name,mode,[raw],target=target,inputs=inputs)
                results[mode]=data
                outputs[mode]=row
                if inputs and row.get('values')!=[oracle(x) for x in inputs]:
                    row['issues'].append('result differs from independent arithmetic')
                if self.reference:
                    _,_,old=self.launch(name,mode,[raw],target=target,reference=True)
                    if data!=old: row['issues'].append('output bytes differ from reference')
            if None in results.values(): continue
            # Read the reported leaf back from the actual target object.
            # The proof alone cannot establish what was emitted.
            try:
                entry,=json.loads(results['proof'])['exports']
                code=bytes.fromhex(entry['hex'])
                start=entry['offset']
                if type(start) is not int or start<0: raise ValueError('invalid offset')
                spec=entry['spec']
                if not isinstance(spec,dict): raise ValueError('invalid spec')
            except (ValueError,KeyError,TypeError) as exc:
                outputs['proof']['issues'].append('invalid proof: '+str(exc))
                continue
            if (entry.get('arithmetic')!='exhaustive' or spec.get('result')!=formula or
                spec.get('cases')!=len(values) or spec.get('evidence')!='decoded-x86-64'):
                outputs['proof']['issues'].append('missing or altered proof')
            if (not code or results['object'][start:start+len(code)]!=code or
                results['build'].count(code)!=1):
                outputs['object']['issues'].append('symbol bytes do not agree')
            if b'probe' not in results['header'] or b'int64_t' not in results['header']:
                outputs['header']['issues'].append('missing public declaration')

    def mutants(self):
        # These are real .gy input mutations. Neither the compiler nor the
        # expected arithmetic comes from the other side of the contract.
        # In the first two cases only the inclusive upper endpoint differs.
        for name,text,domains,expect,actual in [
            ('last-body',scalar('x0','x+max(0,x-6)'),(range(8),),lambda x:x,lambda x:x+max(0,x-6)),
            ('last-formula',scalar('add(x0,max(0,sub(x0,6)))'),(range(8),),lambda x:x+max(0,x-6),lambda x:x),
            ('last-pair',pair('x+y+max(0,x+y-5)'),(range(4),range(4)),
             lambda x,y:x+y,lambda x,y:x+y+max(0,x+y-5)),
            ('poly-false',scalar('x0','x+(x+2)*(x+1)*x','-2 5',True),(range(-2,6),),
             lambda x:x,lambda x:x+(x+2)*(x+1)*x),
            ('wrong-sign',scalar('div(sub(x0,band(x0,1)),2)','x','-3 3'),(range(-3,4),),
             lambda x:x//2,lambda x:x)]:
            witnesses={args:(expect(*args),actual(*args)) for args in product(*domains)
                       if expect(*args)!=actual(*args)}
            assert witnesses
            for mode in ALL+MANY:
                units=[LEAD,text.encode()] if mode in MANY else [text.encode()]
                row,d,_=self.launch(name,mode,units,reject=True)
                f=d.get('contractFailure',{})
                args=f.get('inputs',[])
                if mode in MANY and d.get('fileIndex')!=2:
                    row['issues'].append('wrong counterexample file')
                if d.get('code')!='S324' or f.get('reason')!='spec_mismatch':
                    row['issues'].append('wrong arithmetic was not rejected as a mismatch')
                elif (not isinstance(args,list) or len(args)!=len(domains) or
                      any(type(n) is not int for n in args+[f.get('expected'),f.get('actual')]) or
                      witnesses.get(tuple(args))!=(f.get('expected'),f.get('actual'))):
                    row['issues'].append('counterexample does not reproduce')
        for name,reason,text in [
            ('too-large','spec_domain',scalar('mul(x0,2)','x*2',f'{1<<62} {1<<62}')),
            ('zero-divisor','spec_domain',scalar('div(x0,0)')),
            ('poly-division','spec_path',scalar('div(x0,1)',poly=True)),
            ('poly-mask','spec_path',scalar('x0','x&7',poly=True)),
            ('past-budget','spec_budget',scalar('x0','x','0 65536 work:2 proof:exhaustive'))]:
            for mode in ('check',*EXPORTS):
                row,d,_=self.launch(name,mode,[text.encode()],reject=True)
                if d.get('code')!='S324' or d.get('contractFailure',{}).get('reason')!=reason:
                    row['issues'].append('wrong refusal for invalid proof')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',type=Path,default=cc)
    parser.add_argument('--reference',type=Path)
    parser.add_argument('--report',type=Path)
    opt=parser.parse_args()
    exe=opt.compiler.resolve(strict=True)
    other=opt.reference.resolve(strict=True) if opt.reference else None
    compiler=identity(exe)
    reference=identity(other) if other else None
    if reference and compiler['sha256']==reference['sha256']:
        parser.error('reference and compiler are identical')
    if opt.report and opt.report.exists():
        parser.error('use a new report path')
    audit=Audit(exe,other)
    audit.diagnostics()
    audit.positives()
    audit.mutants()
    bad=[row for row in audit.rows if row['issues']]
    if compiler!=identity(exe) or (other and reference!=identity(other)):
        raise SystemExit('a binary changed during the run')
    summary=dict(ok=not bad,host=host,compiler=compiler,reference=reference,
                 testSha256=digest(Path(__file__).read_bytes()),
                 invocations=len(audit.rows),failed=len(bad),passed=len(audit.rows)-len(bad))
    if opt.report:
        with opt.report.open('x',encoding='utf8',newline='\n') as stream:
            json.dump(dict(summary,sources=audit.sources,observations=audit.rows),
                      stream,ensure_ascii=False,indent=2)
            stream.write('\n')
    for row in bad:
        print(row['case'],row['mode'],row.get('target',''),row['issues'],file=sys.stderr)
    print(json.dumps(summary))
    return int(bool(bad))

if __name__=='__main__': raise SystemExit(main())
