"""Check arena geometry, barriers, named cells, fixed structures and full graph limits."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,re,struct,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,win,suffix,invoke,host
sys.path.insert(0,str(root/'bootstrap'))
from arena import host_buffers,validate,layout,EXTRA_FIRST,LAST,named_access,language_limits
count=0
def check(ok,report=''):
    global count
    assert ok,report
    count+=1
# Validate spelling-to-key values without invoking any compiler parser.
vocabulary=(root/'src/spelling.gy').read_text('ascii')
keys=re.findall(r'^const KEY_(\w+) = 0x([0-9a-f]+);$',vocabulary,re.M)
check(len(keys)==vocabulary.count('const ') and len(keys)>0)
for word,bits in keys:
    check(1<=len(word)<=8 and word.encode('ascii')==bytes.fromhex(bits),word)
# The assembler concatenates messages in source order. Validate the names
# alongside their Gyeol constants so insertion cannot silently shift an ID.
program=(root/'host/program.gya').read_text('ascii')
messages=re.findall(r'^message phrase-([\w-]+) past-\1$',program,re.M)
hints=re.findall(r'^message (hint-[\w-]+) past-\1\n>([^\n]+)$',program,re.M)
keys={k for k,_ in hints}
check(len(keys)==len(hints)>0)
for key,fragment in hints:
    check(fragment.startswith(',') and '%' not in fragment and json.loads('{'+fragment[1:]+'}')['hint'],key)
rows=program.split('message syntax-hints past-syntax-hints\n')[1].split('message hint-entry')[0].splitlines()
codes=set()
for row in rows:
    key,fragment=row.split(' ',1)
    check(re.fullmatch(r'\|\d{3}',key) and key not in codes,key)
    codes.add(key)
    check(fragment.startswith(',') and json.loads('{'+fragment[1:]+'}')['hint'],key)
check({'|201','|350','|603'}<=codes,codes)
for target in ('windows','linux'):
    host_text=(root/'host'/(target+'.gya')).read_text('ascii')
    # The host exposes one contiguous NUL-terminated message bank. A new
    # phrase outside these labels would invalidate every lookup at startup.
    span=re.search(r'label output-text\n  addr r10 phrase-([\w-]+)\n  addr r11 past-([\w-]+)\n',host_text)
    check(span and span.groups()==(messages[0],messages[-1]),target)
    check(',"hint":' not in host_text and host_text.count('addr rcx syntax-hints')==1)
    check(set(re.findall(r'^  addr rcx (hint-[\w-]+)$',host_text,re.M))==keys)
    if target=='linux':
        check(set(re.findall(r'^  addr rcx (hint-[\w-]+)\n  addr rdx past-\1\n  jmp report-hint$',host_text,re.M))==keys)
labels={}
packed=[]
positions=[]
for path in (root/'src').glob('*.gy'):
    src=path.read_text('utf8')
    if re.search(r'\bimage_ascii\(\d+',src): packed.append(path)
    for name,index in re.findall(r'^const TXT_([A-Z_0-9]+) = (\d+);',src,re.M):
        positions.append(int(index))
        labels[int(index)]=name.lower().replace('_','-')
check(not packed,packed)
check(sorted(positions)==list(range(len(labels))),positions)
base=len(labels)-1
check(labels.pop(base)=='imports')
check(messages==[labels[i] for i in range(base)] +
      'command std-handle write exit query counter allocate release argv'.split(),messages)
check(f'const N_IMAGE_TEXT = {len(messages)};' in (root/'src/arena.gy').read_text('ascii'))
# Read the emitted Linux adapter even on a Windows build. Rebuild runs
# the same argument loader twice, so st_dev must not become a selector.
adapter=(root/'host/linux.gya').read_text('ascii')
frame=int(re.search(r'(?m)^  subi rsp (\d+)$',adapter)[1])
call=re.search(r'  lea rsi rsp (\d+)\n  imm rax 5\n  syscall\n',adapter)
stat=int(call[1])
slots=[int(x) for x in re.findall(r'(?m)^  (?:ld|st) \w+ rsp (\d+)$',adapter[:call.start()])]
check(slots and min(slots)>=32 and max(slots)+8<=stat and stat+144<=frame,
      ('Linux entry frame',max(slots),stat,frame))
check(int(re.search(r'  ld32 rax rsp (\d+)',adapter[call.end():])[1])==stat+24,
      'Linux struct stat mode')
state,ranges=validate()
for old in (f'cmpi rcx {state.N_UNITS}',f'imm r11 {state.K_PAGE_UNITS<<37}',
            'lea r8 r14 8520136','st rax r14 8520224','cmpi r13 524288','lea rcx r13 88375296',
            'imm rcx 1924144824320','ld rbx r14 8520152'):
    try: host_buffers(state,adapter.replace(old,old+'0'))
    except ValueError: check(True)
    else: raise AssertionError(('accepted corrupted host buffer access',old))
src=(root/'src/arena.gy').read_text('ascii')
check(all(x[1]<=y[0] for x,y in zip(ranges,ranges[1:])))
check(state.W_METADATA==3 and state.N_METADATA==state.N_FUNCTIONS)
check(state.A_LIFETIMES+state.W_LIFETIMES*state.N_LIFETIMES<=state.A_TOKENS)
check(state.A_LINE_OVERFLOW+state.N_LINE_OVERFLOW<=state.A_IR_SPILLS)
check(state.N_SOURCE_LINES+state.N_LINE_OVERFLOW==4*1024*1024+1)
check(state.N_LIFETIMES>48)
check(state.N_FUNCTIONS==1+(state.N_TOKENS+state.N_TOKEN_OVERFLOW)//6)
check(state.N_UNITS==state.N_SOURCE_LINES+state.N_LINE_OVERFLOW)
check(state.A_UNITS>=EXTRA_FIRST and state.A_FUNCTIONS>=EXTRA_FIRST)
for k,v in [('N_FUNCTIONS',2048),('N_UNITS',128),('A_IR_SPILLS',state.A_LINE_OVERFLOW+state.N_LINE_OVERFLOW-1),('N_GLOBAL_NAMES',205000),
            ('A_FUNCTIONS',state.A_LOCAL_BINDINGS),('A_SELECTOR',state.A_QUERY_OUTPUT),
            ('A_METADATA',state.A_REVERSE_EDGES),('C_TOKEN_CURSOR',state.C_ACTIVE_FN),
            ('C_LIMIT_INSTRUCTIONS',state.C_EXCESS_INSTRUCTION),('C_SELECTOR_BYTES',state.C_IMAGE_LAYOUT-1),
            ('A_OWNER_TYPES',LAST-1),('A_IR_BLOCKS',EXTRA_FIRST-1),
            ('K_REGION_VALUES',511),('K_REGION_VALUES',2048),('W_IR_SPANS',3),('N_IR_XMM',7),('K_LEAF_XMM',7),
            ('W_KERNEL_NAMES',1),('W_KERNEL_STATE',9),
            ('N_SPEC_TEMP',64),('N_SPEC_OUTPUTS',39),('N_SPEC_NODES',0),('N_DECODED',32767),('W_DECODED',6),('W_BUFFER_OPS',6),('N_TOKENS',0),('W_MACHINE_RANGES',1000000),
            ('W_STRUCTS',55),('K_NOMINAL_BASE',state.K_WORD_TABLE),('K_RECORD_ARRAY_TAG',state.K_NOMINAL_BASE),
            ('K_RECORD_ARRAY_MASK',2047),('K_PAGE_FIELD_NAMES',state.K_PAGE_FIELDS),
            ('W_FUNCTIONS',23),('W_FORMALS',1),('N_FORMALS',524287),('N_LOCAL_BINDINGS',4511),('W_METADATA',2),('W_REVERSE_EDGES',3),
            ('N_LIFETIME_FNS',2047),('N_MODULES',128),('N_LOCAL_ARRAYS',31),
            ('W_TOKEN_OVERFLOW',2),('N_IR_LOOPS',511),('N_IR_SPANS',4095),('W_IR_BLOCKS',15),
            ('K_PAGE_VALUES',state.K_PAGE_BLOCKS),('K_PAGE_BLOCKS',256),('C_PAGE_ROOT',49),('N_FLOW_FUNCTIONS',32),('W_FLOW_FUNCTIONS',9),('W_OWNER_TYPES',3),('C_ARTIFACT_BASE',123),('C_SOURCE_CAPACITY',124),('N_H_UNWIND',256),('K_STACK_HEADROOM',0),
            ('N_IR_VALUES',4095),('N_IR_ANALYSIS',8191),('W_IR_SCHEDULE',7),('W_LOCAL_NAMES',3),('W_LOCAL_BINDINGS',4),('K_VIEW_DATA',16),('K_VIEW_MARK',8),('K_VIEW_SIZE',8),('K_BYTE_CURSOR_OFFSET',524520),('N_IR_SCHEDULE',8191),
            ('N_IR_SPILLS',119),('W_IR_SPILLS',0),('A_IR_SPILLS',state.A_IR_INSTRUCTIONS-119),
            ('W_ORIGINS',4),('N_STABLE_IDS',2048),('K_EXTRA_WORDS',1),('N_SUGGESTIONS',2048),('C_QUERY_IR_FLAGS',187),('K_INVALID_ROW',17),('C_LOOP_DEPTH',state.A_FUNCTIONS)]:
    bad,n=re.subn(r'^const '+k+r' = \d+;',f'const {k} = {v};',src,flags=re.M)
    assert n==1,k
    try: layout(bad)
    except ValueError: check(True)
    else: raise AssertionError(('accepted corrupted state map',k,v))
for case in [src+'const C_TOKEN_CURSOR = 999;\n',src.replace('const W_LOCAL_BINDINGS = 5;','')]:
    try: layout(case)
    except ValueError: check(True)
    else: raise AssertionError('accepted duplicate or incomplete layout')
for source in ('return get(42);','return put (\n ( 42 ),1);','v = get(-1);',
               'selector_part(0,133)','put(A_FUNCTIONS + i*32,0)','get(A_IR_GPR+reg)'):
    try: named_access(source,'src/new.gy')
    except ValueError: check(True)
    else: raise AssertionError(('accepted unnamed or unbounded addressing',source))
named_access('// put(42,0)\nreturn get(C_ACTIVE_FN);','src/new.gy')
limits=json.loads((root/'docs/language.json').read_text('utf8'))['limits']
for limit in ('functions','sourceFiles','arguments','activeSlots','constants','computedArrayWordsPerFrame','structs','fields','recordArrayPayloadWords','constantArrayPoolBytes','collectionArenaBytes','vectorElements','mapEntries','tokensIncludingEOF','sourceBytes','stringLiteralPoolBytes','textBytes','textArenaBytes'):
    try: language_limits(state,{**limits,limit:(limits[limit] or 0)+1})
    except ValueError: check(True)
    else: raise AssertionError(('unchecked published limit',limit))
binary=cc.read_bytes()
if win:
    h=struct.unpack_from('<I',binary,60)[0]
    n=struct.unpack_from('<H',binary,h+6)[0]
    off=h+24+struct.unpack_from('<H',binary,h+20)[0]
    sections={}
    for i in range(n):
        p=off+i*40
        size,base=struct.unpack_from('<II',binary,p+8)
        sections[binary[p:p+8].rstrip(b'\0')]=(base,base+size,struct.unpack_from('<I',binary,p+36)[0])
    code,storage=sections[b'.core'],sections[b'.records']
    check(code[1]<=storage[0] and code[2]>>29==3 and storage[2]>>29==6,sections)
    check(storage[1]-storage[0]==16<<20)
else:
    h=struct.unpack_from('<Q',binary,32)[0]
    size,n=struct.unpack_from('<HH',binary,54)
    loads=[struct.unpack_from('<IIQQQQQQ',binary,h+i*size) for i in range(n)]
    check(all((row[1]&3)!=3 for row in loads))
    check(any(row[0]==1 and row[1]==6 and row[6]-row[5]>=16<<20 for row in loads))
with TemporaryDirectory(dir=root/'build') as d:
    w=Path(d); path=w/'layout.gy'
    def save(program): path.write_bytes(program.encode())
    def reject(program,err):
        save(program)
        diag=json.loads(invoke([cc,'check',path,'--json'],w,1).stdout)
        check(diag['code']==err,diag)
    def run(program,expected):
        save(program)
        exe=w/(str(count)+suffix)
        invoke([cc,'build',path,'-o',exe],w)
        check(invoke([exe],w).stdout.splitlines()==[str(expected).encode()])
    run('const A=12; fn main()->i64{let A=7; return A*B;} const B=6;',42)
    run('const LOW=-9223372036854775808; fn main()->i64 { return LOW; }',-2**63)
    constants=''.join(f'const K{i}={i};\n' for i in range(1024))
    run(constants+'fn main()->i64 { return K1023+K0; }',1023)
    run(constants+'const KX=0x2a; fn main()->i64 { return K1+KX; }',43)
    # Insert minus signs to put the name or '=' across a token page.
    many=''.join(f'const k{i}={i};\n' for i in range(52428))
    for pad in (0,2,3):
        mixed=many.replace('=','=-',pad)
        run(mixed+'const z=42;fn main()->i64{return k52427+z;}',52469)
    reject(many+'const k52427=8;fn main()->i64 { return 1; }','S335')
    # These spellings hash to the same slot in the current index. Exercise
    # both orders, lookup across entry kinds and a collision with a duplicate.
    run('const sym1620=40; fn sym4006()->i64 { return 2; }\nfn main()->i64 { return sym4006()+sym1620; }',42)
    run('fn sym4006()->i64 { return 2; }\nconst sym1620=40; fn main()->i64 { return sym1620+sym4006(); }',42)
    run('const sym4006=0x2; const sym1620=0x28;fn main()->i64 { return sym1620+sym4006; }',42)
    reject('const sym1620=4;const sym4006=2;const sym4006=6;fn main()->i64 { return 0; }','S335')
    run('const U=0x2a;fn r(x:i64)->i64 { return x+U; }\nfn main()->i64 { return r(0); }',42)
    reject('const V=42;fn main()->i64 { return V(); }','S306')
    reject('const X=7; const X=8; fn main()->i64 { return X; }','S335')
    reject('const X=7; fn X()->i64 { return 7; } fn main()->i64 { return X; }','S335')
    reject('const X=7; fn main()->i64{X=8;return X;}','S304')
    reject('const X=true; fn main()->i64 { return X; }','S335')
    run('const X=7+1; fn main()->i64 { return X; }',8)
    reject('const X=7 1; fn main()->i64 { return X; }','S201')
    source='fn main()->i64 { return f1(); }\n'+''.join(f'fn f{i}()->i64{{return f{i+1}();}}\n' for i in range(1,2047))+'fn f2047()->i64 { return 1; }\n'
    save(source)
    graph=json.loads(invoke([cc,'query',path,'--function','f2047'],w).stdout)
    check(len(graph['impact'])==2048 and graph['callers'][0]['name']=='f2046')
    full=json.loads(invoke([cc,'inspect',path,'--symbols'],w).stdout)
    check([f['result'] for f in full['functions']]==['i64']*2048)
    check([f['calls'][0]['target'] for f in full['functions'][:-1]]==list(range(1,2048)))
print(json.dumps(dict(passed=count,host=host,regions=len(ranges),stateWords=LAST,functions=2048)))
