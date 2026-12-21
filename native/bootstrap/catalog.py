"""The checked-in language.json feeds docs and both standalone --json CLIs."""
from pathlib import Path
from hashlib import sha256
import json,sys,re
ROOT=Path(__file__).resolve().parents[1]
if __name__=='__main__':
    sys.path.insert(0,str(ROOT/'bootstrap'))
from arena import validate as validate_memory


def compact(o): return json.dumps(o,separators=(',',':'),ensure_ascii=True)
def canonical(root=ROOT): return json.loads((root/'docs/language.json').read_bytes())
def libraries(root=ROOT):
    return {p.stem:re.findall(r'^fn ([^\n{]+)',p.read_text('utf8'),re.M)
            for p in sorted((root/'stdlib').glob('*.gy'))}

def first_contract(s):
    return next(row['source'] for row in s['examples'] if row['source'].startswith('@spec'))

def docs(root=ROOT):
    s=canonical(root)
    lib=libraries(root)
    lines=['# 결 / Gyeol '+s['version']+' · GPT', '',
           'Generated from [language.json](docs/language.json). Run `python -I -B -S bootstrap/catalog.py --write` after an intentional spec update.',
           '', '## Start', '',
           'Use `build/gyeol.exe` on Windows x64 and `build/gyeol-linux-x64` on Linux x64. Run `context --budget 2000` before generating source.',
           'Use `check FILE --json` for programs or `check --export FILE --json` for exports. Keep `@spec` and `@machine_contract`. Use `proof FILE -o NEW.json` for verified exports. Inspect the first diagnostic. Apply byte offsets to the original UTF-8 bytes. Check the source again before building.',
           '', '## First contract', '', '~~~gy',first_contract(s),'~~~','',
           'The executable prints 41. The same source can produce an object, header or proof for affine. Its reference covers 65,536 input tuples.',
           'Read contractFailure and origin before editing. Preserve the declared ranges, result formula and resource limits unless the requested behavior changes.',
           '', '## Language', '']
    lines+=['- '+x for x in s['semantics']]
    lines+=['','## CLI','']
    for key in ('both','windowsOnly'):
        lines+=['### '+key,'','~~~text',*s['cli'][key],'~~~','']
    lines+=s['cli']['notes']+['','## Spans','']
    lines+=['- `'+k+'` '+v for k,v in s['spans'].items()]
    lines+=['','## Limits','','~~~json',json.dumps(s['limits'],indent=2),'~~~','',
            '## Grammar','','~~~ebnf',*s['grammar'],'~~~','',
            'Precedence from lowest to highest, `'+'`, `'.join(s['precedenceLowToHigh'])+'`.',
            '','## Export grammar','','~~~ebnf',*s['exportGrammar'],'~~~',
            '','## Intrinsics','','~~~text',*s['intrinsics'],'~~~','',
            '## Source libraries for build-many','']
    for key,functions in lib.items():
        lines+=['### stdlib/'+key+'.gy','','~~~text',*[v.strip() for v in functions],'~~~','']
    lines+=['## Machine kernels','','~~~json',json.dumps(s['machine'],indent=2),'~~~','',
            '## Examples','']
    for row in s['examples']:
        lines+=['~~~text',row['source'],'~~~',compact({k:v for k,v in row.items() if k!='source'}),'']
    lines+=['## Unsupported by the core','',', '.join(s['unsupported']),'']
    if s.get('tools'): lines+=['## Optional project tools','','~~~json',json.dumps(s['tools'],indent=2),'~~~','']
    # A reviewed generation locks the actual API sources, not just two copies
    # of the same document. It is intentionally independent of wall-clock time.
    locked=['docs/language.json','platform/words.txt','platform/sources.txt',
            'seed/sources.txt','host/history.gya','bootstrap/arena.py','bootstrap/catalog.py',
            'bootstrap/x64.py','bootstrap/seed.py','bootstrap/portable.py']
    locked+=(root/'seed/sources.txt').read_text('ascii').splitlines()
    locked+=['platform/inputs.txt']+(root/'platform/inputs.txt').read_text('ascii').splitlines()
    locked+=(root/'platform/sources.txt').read_text('ascii').splitlines()
    locked+=[p.relative_to(root).as_posix() for p in (root/'stdlib').glob('*.gy')]
    locked+=[p.relative_to(root).as_posix() for p in (root/'driver').glob('*.py')]
    digest={p:sha256((root/p).read_bytes()).hexdigest() for p in sorted(locked)}
    return {'GPT.md':'\n'.join(lines),'docs/grammar.ebnf':'\n'.join(s['grammar']+s['exportGrammar'])+'\n',
            'docs/spec-lock.json':json.dumps(digest,indent=2)+'\n'}

def validate(root=ROOT,write=False):
    try: validate_memory(root)
    except ValueError as exc:
        raise SystemExit(compact(dict(ok=False,code='ARENA_LAYOUT',reason=str(exc))))
    failures=[]
    for path,content in docs(root).items():
        out=root/path
        want=content.encode('utf8')
        if write: out.write_bytes(want)
        if not out.exists() or out.read_bytes()!=want: failures.append(path)
    if failures:
        raise SystemExit(compact(dict(ok=False,code='SPEC_DRIFT',paths=failures,
                         hint='Review language.json, regenerate the guide and run the spec tests.')))

if __name__=='__main__':
    if sys.argv[1:] not in (['--check'],['--write']): raise SystemExit('catalog.py --check | --write')
    validate(write=sys.argv[1]=='--write')
    print(compact(dict(ok=True,version=canonical()['version'],generated=list(docs()))))
