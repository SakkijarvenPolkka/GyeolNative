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

def context(s):
    yield 'Gyeol '+s['version']
    yield 'Use check FILE --json before build FILE -o NEW. Recheck with verify FILE -o IMAGE.'
    yield 'Require reviewed gyeol.policy.json, @spec, @machine_contract, nmh:data and independent replay. Never auto-downgrade.'
    yield 'Use dev only for explicit uncertified work, including the standalone catalog examples.'
    yield 'Declare every parameter and result type. Use ->unit for procedures. Write blocks, explicit returns, semicolons and = updates.'
    yield 'Precedence, low to high, ' + ' / '.join(s['precedenceLowToHigh'])+'. Parenthesize mixed bit tests.'
    yield 'fn main(n:i64)->i64{var sum=0;for i in 0..n{sum=sum+i;}return sum;}'
    yield 'fn add(out:mut vec[i64],x:i64)->unit{vec_push(out,x);}'
    yield 'fn main()->unit{vec v:i64;add(v,42);print(v[0]);}'
    yield 'Use map m:str,i64; m[k]=map_get_or(m,k,0)+1;'
    yield 'Use read_bytes("src/data"), byte_slice(view,start,end) and write_bytes_new("build/out",view).'
    yield 'fn main()->unit{write_bytes(stdin_bytes());}'
    yield 'Report a failed command with eprint("error"); exit(2);'
    yield 'Use dev check --export FILE --json or dev proof FILE -o NEW.json for standalone exports. Keep each @spec and its machine limits.'
    yield from first_contract(s).splitlines()
    yield 'For S324, read contractFailure inputs, expected, actual, instruction and origin. S325 reports register pressure.'
    yield 'UTF-8 .gy | '+', '.join(s['types'])
    yield ' | '.join(s['intrinsics'])
    yield from s['semantics']
    yield 'Unsupported: '+', '.join(s['unsupported'])
    for key in ('limits','spans','machine'):
        yield key+' '+compact(s[key])
    yield from s['grammar']
    yield from s['exportGrammar']

def messages(root,s,lib):
    # Only the CLI data prefix is generated. Assembly and diagnostics
    # below the marker stay hand-written. The native rebuild reads the
    # checked-in text and has no dependency on this optional tool.
    def literal(line,newline=False):
        while len(line)>148:
            # Preserve spaces between chunks without leaving whitespace
            # at line ends in the assembly source.
            cut=len(line[:148].rstrip())
            if not cut: raise ValueError('unrepresentable literal padding')
            yield '>'+line[:cut]
            line=line[cut:]
        yield ('|' if newline else '>')+line
    caps={k:s[k] for k in ('version','targets','types','cli','limits','unsupported','machine')}
    rows=['# Shared CLI data from docs/language.json and public signatures. See bootstrap/catalog.py.']
    for name,data in [('spec',s),('caps',caps),('stdlib',dict(intrinsics=s['intrinsics'],files=lib)),('examples',s['examples'])]:
        rows.append(f'line {name}-json {name}-json-end')
        rows.extend(literal(compact(data)))
    rows.append('message guide guide-end')
    for row in context(s):
        rows.extend(literal(row,True))
    source=(root/'host/program.gya').read_text('utf8')
    return '\n'.join(rows)+'\n'+source[source.index('# Optional diagnostic fields.'):]


def menu(source,spec,windows):
    # Render the contiguous command list from the same rows that supply
    # spec and capabilities. Preserve the surrounding host ABI and help text.
    lines=source.splitlines(keepends=True)
    rows=[i for i,line in enumerate(lines) if re.match(r'^(?:bytes|text) \S+ Gyeol\\20',line)]
    if len(rows)!=1:raise ValueError('expected one native help message')
    index=rows[0]
    section=lines[index].split(r'\0a')
    usage=[i for i,x in enumerate(section) if re.match(r'^\\20\\20(?:[a-z]|--)',x)]
    if not usage or usage!=list(range(usage[0],usage[-1]+1)):
        raise ValueError('expected one contiguous command list')
    commands=list(spec['cli']['both'])
    if windows: commands.extend(spec['cli']['windowsOnly'])
    if commands[:2]!=['--version','--help'] or len(set(commands))!=len(commands):
        raise ValueError('invalid or repeated usage forms')
    if not all(re.fullmatch(r'[A-Za-z0-9 @._\[\]|\-]+',row) for row in commands):
        raise ValueError('unencodable usage form')
    forms=['|'.join(commands[:2]),*commands[2:]]
    section[usage[0]:usage[-1]+1]=[('  '+row).replace(' ',r'\20') for row in forms]
    lines[index]=r'\0a'.join(section)
    return ''.join(lines)

def banners(root, spec):
    # The CLI version and its target list belong to the same catalog as
    # --version and capabilities. Leave command decoding in the host source.
    for path in ('host/linux.gya','host/windows.gya'):
        raw=(root/path).read_text('utf8')
        previous,=re.findall(r'^(?:bytes|text) \S+ (\d+\.\d+\.\d+[\w.-]*)\\0a(?:\\00)?$',raw,re.M)
        if raw.count(previous)!=2:
            raise ValueError('expected version and help banners in '+path)
        names='|'.join(spec['targets'])
        raw,count=re.subn(r'(?<=TARGET\\20)[a-z0-9|-]+',names,raw)
        if count!=1:
            raise ValueError('expected target list in '+path)
        yield path,menu(raw.replace(previous,spec['version']),spec,path=='host/windows.gya')


def source_syntax(root,source):
    # Preserve the one-file verifier build. Import pure syntax definitions
    # through the bootstrap declaration parser. Never copy compiler state,
    # lowering, proof decisions, machine decoding or policy acceptance.
    from seed import NAME,Parser,tokens
    unit=root/'src/source.gy'
    functions={}
    Parser(list(tokens(unit)),unit.name,{},{}).functions(functions)
    shared=('digit','word_byte','paired','punctuation','priority')
    for name in shared:
        args,ty,body=functions[name]
        allowed=set(args) | set(shared) | {'if','else','return','true','false'}
        if any(NAME.fullmatch(word) and word not in allowed for word in body):
            raise ValueError('unexpected compiler dependency in '+name)
        params=','.join(k+':'+v for k,v in args.items())
        definition=f'fn {name}({params})->{ty} ' + ' '.join(body)
        source,count=re.subn(r'^fn '+name+r'\([^\n]*\}$',lambda _:definition,source,flags=re.M)
        if count!=1: raise ValueError('expected a unique standalone syntax declaration for '+name)
    return source


def policy_sources(root,spec):
    # Synchronize syntax and numeric policy declarations only. Arithmetic,
    # decoding, ABI constants and version selection stay independently coded.
    # The resulting standalone source files require no runtime catalog access.
    policy=spec['machine']['scalarChecks']
    values={**policy,**policy['readLimits'],**policy['observationReadLimits']}
    declarations={
        'src/spec_values.gy':dict(SV_AUTO_THRESHOLD='caseLimit',SV_UNIT='workUnitSize',
                                  SV_BUDGET='workUnits',SV_EXPANSION='expansionUnits',SV_PACKED_BITS='packedDefaultBits'),
        'recheck_scalar.gy':dict(WORK_UNIT='workUnitSize',DEFAULT_WORK='workUnits',
                                 STATEMENT_LIMIT='statementBytes',ROWS_LIMIT='rowsBytes'),
        'verify_scalar.gy':dict(AUTO_THRESHOLD='caseLimit',WORK_UNIT='workUnitSize',
                                DEFAULT_WORK='workUnits',REPORT_LIMIT='reportBytes',
                                OBJECT_LIMIT='objectBytes',MANIFEST_LIMIT='manifestBytes'),
        'bootstrap/scalar_proof.py':dict(JSON_LIMIT='reportBytes',OBJECT_LIMIT='objectBytes',
                                         MANIFEST_LIMIT='manifestBytes'),
    }
    high=(1<<63)-1
    for key in set(k for mapping in declarations.values() for k in mapping.values()):
        if type(values[key])!=int or not 1<=values[key]<=high:
            raise ValueError('expected a positive i64 resource limit in '+key)
    if max(values['workUnits'],values['expansionUnits'])*values['workUnitSize']>high:
        raise ValueError('default work must fit i64')
    for name,fields in declarations.items():
        source=(root/name).read_text('utf8')
        if name=='verify_scalar.gy': source=source_syntax(root,source)
        for symbol,key in fields.items():
            prefix=('const ' if name.endswith('.gy') else '')+symbol+' = '
            suffix=';' if name.endswith('.gy') else ''
            declaration=prefix+str(values[key])+suffix
            source,count=re.subn('^'+re.escape(prefix)+r'[0-9]+'+suffix+'$',declaration,source,flags=re.M)
            if count!=1: raise ValueError('expected a unique policy declaration for '+symbol)
        yield name,source

def docs(root=ROOT):
    s=canonical(root)
    lib=libraries(root)
    lines=['# 결 / Gyeol '+s['version']+' · GPT', '',
           'Generated from [language.json](docs/language.json). Run `python -I -B -S bootstrap/catalog.py --write` after an intentional spec update.',
           '', '## Start', '',
           'Use `build/gyeol.exe` on Windows x64 and `build/gyeol-linux-x64` on Linux x64. Run `context --budget 2000` before generating source.',
           'Use check FILE --json and verify FILE -o IMAGE with an independently approved policy. Read docs/closed-project.md. For standalone exports use dev check --export FILE --json. Keep `@spec` and `@machine_contract`. Use `proof FILE -o NEW.json` for closed projects. Inspect the first diagnostic. Apply byte offsets to the original UTF-8 bytes. Check the source again before building.',
           '', '## First contract', '', 'This standalone example uses dev check and dev build. See examples/certified-bill for a closed project.', '', '~~~gy',first_contract(s),'~~~','',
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
    locked+=['bootstrap/certify.py','cert/driver.gy','cert/paths.gy','cert/sha256.gy','cert/windows.gy','cert/linux.gy']
    locked+=['examples/certified-bill/gyeol.policy.json','examples/certified-parcel/gyeol.policy.json']
    locked+=(root/'seed/sources.txt').read_text('ascii').splitlines()
    locked+=['platform/inputs.txt']+(root/'platform/inputs.txt').read_text('ascii').splitlines()
    locked+=(root/'platform/sources.txt').read_text('ascii').splitlines()
    locked+=[p.relative_to(root).as_posix() for p in (root/'stdlib').glob('*.gy')]
    generated=dict(banners(root,s))
    policy=dict(policy_sources(root,s))
    generated.update(policy)
    locked+=list(policy)
    generated['host/program.gya']=messages(root,s,lib)
    def digest_of(p):
        raw=generated[p].encode('utf8') if p in generated else (root/p).read_bytes()
        return sha256(raw).hexdigest()
    digest={p:digest_of(p) for p in sorted(set(locked))}
    guide='\n'.join(lines)
    # Only the repository publishes a second entry point to this guide.
    # A standalone native/ package owns no files in its parent directory.
    if root.name=='native' and (root.parent/'.github/workflows/native-linux.yml').is_file():
        generated['../GPT.md']=('> Run these commands from the native directory.\n\n'+
                                guide.replace('](docs/language.json)','](native/docs/language.json)'))
    return {**generated,'GPT.md':guide,'docs/grammar.ebnf':'\n'.join(s['grammar']+s['exportGrammar'])+'\n',
            'docs/spec-lock.json':json.dumps(digest,indent=2)+'\n'}

def validate(root=ROOT,write=False):
    try: validate_memory(root)
    except ValueError as exc:
        raise SystemExit(compact(dict(ok=False,code='ARENA_LAYOUT',reason=str(exc))))
    failures=[]
    for path,content in docs(root).items():
        out=root/path
        want=content.encode('utf8')
        if out.is_symlink():
            failures.append(path)
            continue
        if write and (not out.is_file() or out.read_bytes()!=want): out.write_bytes(want)
        if not out.exists() or out.read_bytes()!=want: failures.append(path)
    if failures:
        raise SystemExit(compact(dict(ok=False,code='SPEC_DRIFT',paths=failures,
                         hint='Review language.json, regenerate the guide and run the spec tests.')))

if __name__=='__main__':
    if sys.argv[1:] not in (['--check'],['--write']): raise SystemExit('catalog.py --check | --write')
    validate(write=sys.argv[1]=='--write')
    print(compact(dict(ok=True,version=canonical()['version'],generated=list(docs()))))
