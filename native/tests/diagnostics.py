"""The native CLI, not a source emulator, produces every diagnostic here."""
from pathlib import Path
from tempfile import TemporaryDirectory
from subprocess import run
import json,sys
root=Path(__file__).resolve().parents[1]
win=sys.platform=='win32'
cc=root/'build'/('gyeol.exe' if win else 'gyeol-linux-x64')
n=0
def invoke(*args,code=0):
    global n
    p=run(args,cwd=tmp,input=b'',capture_output=True,timeout=15)
    assert p.returncode==code,(args,p.returncode,p.stdout,p.stderr)
    n+=1
    return p
with TemporaryDirectory(prefix='p0-',dir=root/'build') as folder:
    tmp=Path(folder)
    for code in ('S403','S404','S410'):
        help_text=json.loads(invoke(cc,'explain',code).stdout)['message']
        if code=='S410':
            assert all(term in help_text for term in ('addressing range','locals','arguments','array')),help_text
        else:
            assert 'eight parameters' not in help_text and '32 slots' not in help_text,help_text
            if code=='S403':
                assert 'Legacy' in help_text and 'S410' in help_text,help_text
            else:
                assert code=='S404' and 'legacy' not in help_text.lower(),help_text
                assert all(term in help_text.lower() for term in ('seed','nesting','blocks','expression')),help_text
    def write(body,file='main.gy'):
        p=tmp/file
        p.write_bytes(body.encode())
        return p
    one=write('fn main()->i64{return 9;}')
    assert json.loads(invoke(cc,'dev','check-many',one,'--json').stdout)=={'ok': True, 'certified': False, 'mode': 'development'}
    libfile=write('fn score(x:i64)->i64{return x+1;}','math.gy')
    for expr,rc in [('41',0),('true',1)]:
        main=write('fn main()->i64{return score('+expr+');}')
        plain=json.loads(invoke(cc,'dev','check-many',libfile,main,code=rc).stdout)
        assert json.loads(invoke(cc,'dev','check-many',libfile,main,'--json',code=rc).stdout)==plain
        if rc: assert plain['code']=='S305'
        else: assert json.loads(invoke(cc,'dev','check-many',libfile,main,'--json','--fix-suggestions').stdout)['ok']
    for args in [('--json',),(main,'--fix-suggestions')]:
        assert json.loads(invoke(cc,'dev','check-many',*args,code=1).stdout)['code']=='S500'
    for i,helper in enumerate(['','fn assert(ok:bool)->unit{}','fn assert(ok:bool)->bool{return true;}']):
        a=write('fn main()->unit{assert(false);}')
        out=tmp/(str(i)+'.exe')
        if i:
            b=write(helper,'lib.gy')
            invoke(cc,'dev','build-many','-o',out,a,b)
        else: invoke(cc,'dev','build',a,'-o',out)
        p=invoke(out,code=2)
        assert p.stderr.startswith(b'R008 ') and not p.stdout
    s='fn assert(x:bool)->bool{return true;} fn main()->i64{if assert(false) {return 1;} return 0;}'
    assert json.loads(invoke(cc,'dev','check',write(s),code=1).stdout)['code']=='S317'
    def inspect(src,symbol,index,want,got,span,code='S305',lib=None):
        path=write(src)
        args=['check-many',write(lib,'rules.gy'),path] if lib else ['check',path,'--json']
        p=invoke(cc,'dev',*args,code=1)
        assert not p.stderr
        data=json.loads(p.stdout)
        assert data['code']==code and data['symbol']==symbol and data['argIndex']==index,data
        assert data['expected']==want and data['actual']==got and data['hint'],data
        if lib: assert data['fileIndex']==2
        r=data['span']
        assert r['start']==data['offset'] and r['start']<=r['end']<=len(src.encode()),data
        assert src.encode()[r['start']:r['end']].decode()==span,(data,span)
        return data
    d='fn double(n: i64) -> i64 {\n    return n * 2;\n}\n\n'
    main='fn main() -> i64 {\n    return double(false);\n}'
    example=inspect(d+main,'double',1,'i64','bool','false')
    assert (example['line'],example['column'])==(6,19)
    bom='\ufeff// 결🌱\r\n'
    nested=inspect(bom+main.replace('false','str_concat("결", "🌱")'),'double',1,'i64','str','str_concat("결", "🌱")',lib=d)
    assert (nested['line'],nested['column'])==(3,19)
    inspect(d+main.replace('false',''), 'double',1,1,0,'','S307')
    inspect(d+main.replace('false','1,max(1,2),[7,8]'), 'double',2,1,3,'max(1,2)','S307')
    inspect('fn main()->unit{print(true,2);}','print',2,1,2,'2','S307')
    inspect('fn main()->unit{assert();}','assert',1,1,0,'','S307')
    inspect('fn main()->unit{assert(123);}','assert',1,'bool','i64','123')
    inspect('fn main()->i64{return array_len(false);}','array_len',1,'[i64;N]','bool','false')
    inspect('fn main()->i64{return codepoint_at("👋",false);}','codepoint_at',2,'i64','bool','false')
    inspect('fn main()->i64{return max(1,false);}','max',2,'i64','bool','false')
    inspect('fn main()->i64{return true;}','main',None,'i64','bool','true')
    inspect('fn main()->i64{let a:[i64;2]=[1,2,3];return 0;}','main',None,'[i64;2]','[i64;3]','[1,2,3]')
    inspect('fn main()->unit{let a:str=str_slice("결",0);}','str_slice',3,3,2,'','S307')
    inspect('fn main()->unit{let a:str=stdin_text(42);}','stdin_text',1,0,1,'42','S307')
    longer='q'*128
    inspect((d+main).replace('double',longer),longer,1,'i64','bool','false')
    assert json.loads(invoke(cc,'dev','check',write(d+main.replace('false','21')),'--json').stdout)=={'ok': True, 'certified': False, 'mode': 'development'}
    for expr,left in [('true + 1','true'),('false * 2','false'),('1 && true','1'),
                      ('3 || true','3'),('1+2 && true','1+2'),('("결") - 1','("결")'),
                      ('[2,3] == [2,3]','[2,3]'),('true  // 주석\n + 4','true')]:
        data=inspect('fn main()->i64{return '+expr+';}','main',None,
                       'bool' if '||' in expr or '&&' in expr else 'i64|bool|str' if left=='[2,3]' else 'i64',
                       'i64' if '||' in expr or '&&' in expr else '[i64;2]' if left=='[2,3]' else 'str' if '결' in expr else 'bool',left)
    for body,sym,suggestions,code in [
        ('let total:i64=1;return totla;','totla',['total'],'S303'),
        ('return doube(1);','doube',['double'],'S306'),
        ('return byte_lne("x");','byte_lne',['byte_len'],'S306'),
        ('return nowhere;','nowhere',[],'S303'),
        ('return nothing_here(2);','nothing_here',[],'S306')]:
        src=d+'fn main()->i64{'+body+'}'
        data=json.loads(invoke(cc,'dev','check',write(src),'--json',code=1).stdout)
        assert data['code']==code and data['symbol']==sym and [s['name'] for s in data['suggestions']]==suggestions,data
        assert src.encode()[data['span']['start']:data['span']['end']].decode()==sym
    data=json.loads(invoke(cc,'dev','check',write('fn main(a:bool)->i64{return 1;}'),code=1).stdout)
    assert data['code']=='S308' and data['expected_signature'].startswith('fn main(')
    print(json.dumps(dict(passed=n,shadowedAssertion='R008',example=example,nested=nested)))
