"""The checked-in language.json feeds docs and both standalone --json CLIs."""
from pathlib import Path
from hashlib import sha256
import json,sys,re
ROOT=Path(__file__).resolve().parents[1]
if __name__=='__main__':
    sys.path[:0]=[str(ROOT/'bootstrap'),str(ROOT/'win64')]
from diagnostics import DIAGNOSTICS
from arena import validate as validate_memory
from x64 import A,B,C,D,SI,DI,R8,R10,R11,cc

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
            'bootstrap/arena.py','bootstrap/x64.py','bootstrap/catalog.py','bootstrap/seed.py','bootstrap/platform13.py','bootstrap/portable.py','linux64/elf.py','bootstrap/report.py','win64/diagnostics.py',
            'win64/cli.py','win64/target.py','win64/runtime.py','linux64/compiler.py','bootstrap/extended.py','bootstrap/localio.py','bootstrap/builder.py','bootstrap/collection.py','linux64/text.py']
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

def snippets(s):
    yield s['name']+' '+s['version']
    yield 'Program: check FILE --json. Export: check --export FILE --json (no output file); proof FILE -o NEW.json. Keep @spec (arithmetic) and @machine_contract (machine limits).'
    yield first_contract(s)
    yield 'Keep the contract when fixing the body. Read contractFailure inputs, expected, actual, instruction and origin. S324 also covers a proof budget. S325 reports register pressure.'
    yield s['examples'][0]['source']
    yield 'UTF8 .gy | '+', '.join(s['types'])
    for i in s['compactExamples']: yield s['examples'][i]['source']
    yield 'check FILE --json --fix-suggestions | build FILE -o NEW [--target OS] | spec --json'
    yield 'Optional local and result types. A final outer expression returns. Annotate cycles. End statements with ; or line break. var arrays support a[i]=v.'
    yield 'Local vec and map owners never escape. Use vec_len/vec_get/vec_push/vec_pop/vec_set, map_len/map_get/map_has/map_get_or/map_put. Clear reuses storage. See stdlib --json.'
    yield s['semantics'][1]
    yield s['semantics'][2]
    yield s['semantics'][4]
    yield ' '.join(s['intrinsics'])
    yield s['semantics'][3]
    yield s['semantics'][6]
    yield 'No '+', '.join(s['unsupported'])
    yield 'limits '+compact(s['limits'])
    yield 'spans '+compact(s['spans'])
    yield 'machine '+compact(s['machine'])
    yield from s['grammar']+s['exportGrammar']

def contents():
    s=canonical()
    lib={'intrinsics':s['intrinsics'],'files':libraries()}
    caps={k:s[k] for k in ('version','targets','types','cli','limits','unsupported','machine')}
    return {('spec','--json'):compact(s),('capabilities','--json'):compact(caps),
            ('stdlib','--json'):compact(lib),('examples','--compact'):compact(s['examples']),
            ('explain','array'):next(row for row in s['semantics'] if row.startswith('Arrays hold'))+' '+s['examples'][3]['source']}

def emit_catalog(a,linux):
    # Both hosts retain argc in RSI and argv in RBX. Each branch either exits
    # with a complete document or rejoins ordinary option parsing.
    def match(index,name,other):
        a.load(C,B,index*8)
        if linux:
            a.string(D,name); a.call('same-string'); a.zero(A,other)
        else:
            a.ripAddress(D,a.wide(name)); a.imported('wcscmp'); a.nonzero(A,other)
    def output(body):
        if linux:
            a.message(body+'\n'); a.quit(0)
        else:
            a.ripAddress(D,a.literal(body)); a.ripAddress(C,a.literal('%s\n'))
            a.imported('printf'); a.imm(A,0); a.jump('finish')
    done=a.unique(); context=a.unique()
    a.branch(SI,cc.notEqual,3,context)
    for (name,flag),text in contents().items():
        miss=a.unique(); match(1,name,miss); match(2,flag,miss); output(text); a.mark(miss)
    a.jump(done)
    a.mark(context); a.branch(SI,cc.notEqual,4,done)
    match(1,'context',done); match(2,'--budget','usage')
    a.load(C,B,24); a.imm(D,0); a.imm(R11,0)
    loop=a.unique(); end=a.unique(); a.mark(loop)
    if linux: a.loadByte(A,C)
    else: a.load16(A,C)
    a.zero(A,end); a.subI(A,48); a.branch(A,cc.above,9,'usage')
    a.mulI(D,10); a.add(D,A); a.branch(D,cc.above,1000000,'usage')
    a.addI(R11,1); a.branch(R11,cc.above,7,'usage')
    a.addI(C,1 if linux else 2); a.jump(loop)
    a.mark(end); a.branch(D,cc.below,32,'usage')
    parts=list(snippets(canonical()))
    # Keep a single catalog string. Only a complete UTF-8 prefix is printed.
    # Windows CRT text output expands each LF to CRLF, including the last LF.
    block='\n'.join(parts)
    ready=a.unique()
    for i in range(len(parts),0,-1):
        size=len('\n'.join(parts[:i]).encode())
        skip=a.unique()
        a.branch(D,cc.below,size+1+(0 if linux else i),skip)
        a.imm(D,size); a.jump(ready); a.mark(skip)
    a.jump('usage'); a.mark(ready)
    if linux:
        a.string(C,block); a.imm(R8,1); a.call('write'); a.message('\n'); a.quit(0)
    else:
        a.ripAddress(R8,a.literal(block)); a.ripAddress(C,a.literal('%.*s\n'))
        a.imported('printf'); a.imm(A,0); a.jump('finish')
    a.mark(done)

if __name__=='__main__':
    if sys.argv[1:] not in (['--check'],['--write']): raise SystemExit('catalog.py --check | --write')
    validate(write=sys.argv[1]=='--write')
    print(compact(dict(ok=True,version=canonical()['version'],generated=list(docs()))))
