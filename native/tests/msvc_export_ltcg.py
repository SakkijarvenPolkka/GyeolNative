"""MSVC mixed translation units and same-name versioned entry checks."""
from pathlib import Path
from hashlib import sha256
from subprocess import run
import argparse,sys,re,json,shutil
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'tests'))
from link_header_pairs import emit, examples
from variants import win, cc

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--p36',type=Path,required=True)
parser.add_argument('--legacy',type=Path,required=True)
parser.add_argument('--out',type=Path,required=True)
args=parser.parse_args()
if not win or not __debug__:
    parser.error('run with assertions in an MSVC x64 prompt')
prev,old=args.p36.resolve(strict=True),args.legacy.resolve(strict=True)
out=args.out.resolve()
out.mkdir()
fixtures=examples()
def digest(x): return sha256(x.read_bytes()).hexdigest()
artifacts={}
refs={}
for target,ext in (('windows-x64','.obj'),('linux-x64','.o')):
    folder=out/target
    folder.mkdir()
    for label,exe,key in [('base',cc,'base'),('short',cc,'short'),('narrow',cc,'narrow'),
                          ('p36',prev,'base'),('p35',old,'base')]:
        row=emit(folder,exe,label,fixtures[key],target,ext)
        refs[label]=row.get('linkSymbol',row['symbol'])
        artifacts[target+'/'+label]=dict(entry=refs[label],object=digest(folder/(label+ext)),proof=digest(folder/(label+'.json')))
    assert refs['base']==refs['p36'] and len(set(refs.values()))==4 and refs['p35']=='affine'
    assert artifacts[target+'/base']==artifacts[target+'/p36']
    assert b'gyeol_v1_' not in (folder/('p35'+ext)).read_bytes()
work=out/'windows-x64'
refs={k:artifacts['windows-x64/'+k]['entry'] for k in refs}
tool=shutil.which('cl.exe')
cases=[]
def issue(cmd,name,missing=None):
    r=run(cmd,cwd=work,capture_output=True,timeout=100)
    raw=r.stdout+r.stderr
    (work/(name+'.log')).write_bytes(raw)
    if missing is None:
        assert r.returncode==0,(name,raw[-1000:])
        return
    errors=re.findall(rb'(?m)^.*?LNK(?:2019|2001)[^\n]+',raw)
    assert r.returncode!=0 and len(errors)==1 and re.search(rb'\b'+missing.encode()+rb'\b',errors[0]),(name,missing,raw[-1200:])
shadow='''#include <stdint.h>
int64_t affine(int64_t a,int64_t b,int64_t c) {return a*b-c;}
'''
(work/'shadow.c').write_text(shadow,'ascii')
issue(['cl.exe','/nologo','/std:c11','/WX','/Zl','/c','shadow.c','/Foshadow.obj'],'shadow')
shadow=(work/'shadow.obj').read_bytes()
assert b'affine' in shadow and b'gyeol_v1_' not in shadow and b'FAILIFMISMATCH' not in shadow.upper()
issue(['lib.exe','/nologo','/OUT:pair.lib','shadow.obj','base.obj','short.obj'],'pair-archive')
for optimise in (True,False):
    cflags=['/O2','/GL','/Gy','/Gw'] if optimise else ['/Od','/Ob0']
    lflags=['/LTCG','/OPT:ICF'] if optimise else ['/OPT:NOICF']
    for lang,std in [('c','/std:c11'),('cpp','/std:c++17')]:
        for debug in (False,True):
            mode=lang+('-debug' if debug else '-release')+('-ltcg' if optimise else '-noinline')
            opts=['cl.exe','/nologo',std,'/WX','/Zc:preprocessor','/c',*cflags]+(['/DGYEOL_DEBUG'] if debug else [])
            def unit(key,source):
                path=mode+'-'+key+'.'+lang
                name=mode+'-'+key
                (work/path).write_text(source,'ascii')
                issue([*opts,path,'/Fo'+name+'.obj'],name)
                return name+'.obj'
            def consume(key):
                args='x,3' if key=='short' else 'x,3,5'
                types='int64_t,int64_t' if key=='short' else 'int64_t,int64_t,int64_t'
                name='read_short' if key=='short' else 'read_base'
                want=fixtures['short' if key=='short' else 'base'].expected
                source=f'''#include "{key}.h"
int {name}(void) {{
    volatile int64_t x=12;
    int64_t (*volatile cb)({types})=&affine;
    return (affine({args})=={want} && cb({args})=={want}) ? 0 : 1;
}}
'''
                return unit(key+'-caller',source)
            clients={key:consume(key) for key in ('base','short','p36','p35')}
            main=unit('main','int read_base(void);\nint main(void){return read_base();}\n')
            both=unit('both','int read_base(void); int read_short(void);\nint main(void){return read_base() || read_short();}\n')
            def pair(label,callers,providers,missing=None):
                name=mode+'-'+label
                exe=work/(name+'.exe')
                units=[both if len(callers)==2 else main]+[clients[k] for k in callers]
                wanted=refs[missing] if missing else None
                issue(['link.exe','/nologo','/WX','/INCREMENTAL:NO','/OPT:REF',*lflags,
                       '/OUT:'+exe.name,*units,*providers],name,wanted)
                assert exe.exists()==(wanted is None),(label,wanted)
                if not wanted:
                    result=run([exe],cwd=work,capture_output=True,timeout=10)
                    assert result.returncode==0 and not result.stderr,(label,result)
                cases.append(dict(mode=mode,case=label,ran=not wanted,missing=wanted))
            for label,a,b in [('p36-to-current','p36','base'),('current-to-p36','base','p36'),
                              ('current','base','base'),('legacy-control','p35','p35')]:
                pair(label,[a],[b+'.obj'])
            pair('matching-dual',['base','short'],['base.obj','short.obj'])
            pair('archive-with-shadow',['base','short'],['pair.lib'])
            pair('missing-three-arg',['base','short'],['short.obj','shadow.obj'],'base')
            pair('missing-two-arg',['base','short'],['base.obj','shadow.obj'],'short')
            pair('wrong-contract',['base'],['narrow.obj'],'base')
            pair('p35-to-current',['p35'],['base.obj'],'p35')
            pair('current-to-p35',['base'],['p35.obj'],'base')
            pair('unmarked',['base'],['shadow.obj'],'base')
            print(mode,'ok',flush=True)
summary=dict(compiler=digest(cc),tool=Path(tool).name,toolDigest=digest(Path(tool)),cases=cases,artifacts=artifacts,
             linkedAndRan=sum(r['ran'] for r in cases),expectedRejects=sum(not r['ran'] for r in cases))
(out/'report.json').write_text(json.dumps(summary,indent=2)+'\n','ascii')
print(json.dumps({k:summary[k] for k in ('linkedAndRan','expectedRejects')}))
