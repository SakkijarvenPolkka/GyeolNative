"""Static checks for the native compiler memory map. Units are 64-bit cells."""
from pathlib import Path
from types import SimpleNamespace
import re,json
ROOT=Path(__file__).resolve().parents[1]
BASE_END=2218891
EXTRA_FIRST=2228224
EXTRA_WORDS=2645*32768
LAST=EXTRA_FIRST+EXTRA_WORDS

# Validate the consumers as well as the disjoint intervals. Shrinking a
# row can be unsafe without moving a single region into another interval.
# These are the minimum number of words read or written by each consumer.
MIN_ROW={
    'ORIGINS':5,'IMAGE_STATE':51,'FLOW_FUNCTIONS':10,
    'H_SYMBOLS':3,'H_FIXUPS':2,'H_UNWIND':16,'H_BINDINGS':2,
    'IMAGE_TEXT':1,'LOCAL_BINDINGS':5,'LOCAL_NAMES':4,'LIFETIMES':6,'FUNCTIONS':24,'FORMALS':2,'STRUCTS':56,'MODULES':2,
    'METADATA':3,'SUGGESTIONS':4,'REVERSE_EDGES':4,'MACHINE_RANGES':5,'UNITS':2,
    'LOCAL_CONSTANTS':2,'KERNEL_METRICS':12,'IR_SCHEDULE':8,'IR_SPILLS':2,
    'IR_INSTRUCTIONS':12,'IR_BLOCKS':16,'IR_LOOPS':6,'IR_VALUES':8,'IR_INLINE':128,
    'IR_ANALYSIS':8,'IR_SPANS':4,'IR_DEBUG':16,'OWNER_TYPES':4,
    'LIFETIME_FNS':4,'TAIL_FUNCTIONS':2,'IR_BINDINGS':8,'IR_GPR':4,'IR_XMM':4,
    'KERNEL_NAMES':2,'KERNEL_STATE':10,'KERNEL_DECLS':128,'EXPORTS':1,'SECTION':1,
    'INLINE_VALUES':1,'POLYNOMIAL':3,'SPEC_TEMP':8,'SPEC_NODES':8,'SPEC_OUTPUTS':10,'BUFFER_OPS':7,'DECODED':7
}
PER_FUNCTION=('METADATA','REVERSE_EDGES','MACHINE_RANGES','IR_INLINE',
              'IR_DEBUG','LIFETIME_FNS','KERNEL_METRICS','TAIL_FUNCTIONS','KERNEL_DECLS','EXPORTS')
def consumers(f):
    for k,n in MIN_ROW.items():
        if f['W_'+k]<n: raise ValueError('short row '+k)
    if any(f['W_'+k]>f['W_IR_INLINE'] for k in PER_FUNCTION+('FUNCTIONS',)):
        raise ValueError('function continuation too short')
    # Smallest declaration: fn name ( ) { }. One spare row for main.
    if (f['N_FUNCTIONS']!=1+(f['N_TOKENS']+f['N_TOKEN_OVERFLOW'])//6 or
        f['N_UNITS']!=f['N_SOURCE_LINES']+f['N_LINE_OVERFLOW'] or
        f['N_MODULES']!=1+f['N_UNITS']):
        raise ValueError('symbol tables do not cover the lexer domain')
    if any(f['N_'+k]<f['N_FUNCTIONS'] for k in PER_FUNCTION):
        raise ValueError('short function table')
    if (f['N_FORMALS']*2<f['N_TOKENS']+f['N_TOKEN_OVERFLOW'] or
        f['K_HOME_WORDS']*8+32!=f['K_FRAME_TEMP_BASE'] or
        f['N_LOCAL_BINDINGS']!=f['K_HOME_WORDS']+f['K_FRAME_WORDS']):
        raise ValueError('short formal table or frame home overlap')
    if any(f['N_'+k]<f['N_LOCAL_BINDINGS'] for k in ('LOCAL_ARRAYS','LOCAL_CONSTANTS','IR_BINDINGS','OWNER_TYPES')):
        raise ValueError('short local table')
    if (min(f['N_GLOBAL_NAMES'],f['N_STABLE_IDS'])<=f['N_FUNCTIONS'] or
        5*f['N_GLOBAL_NAMES']<f['N_TOKENS']+f['N_TOKEN_OVERFLOW'] or f['N_MODULES']<=f['N_UNITS']):
        raise ValueError('missing hash sentinel or module zero')
    if (f['N_IR_BLOCKS']<512 or f['N_IR_LOOPS']<f['N_IR_BLOCKS'] or
        f['N_IR_INSTRUCTIONS']<4096 or f['N_IR_SPANS']<f['N_IR_INSTRUCTIONS'] or
        f['N_IR_ANALYSIS']<2*f['N_IR_INSTRUCTIONS'] or
        f['N_IR_VALUES']<f['N_IR_INSTRUCTIONS'] or f['N_IR_GPR']<16 or f['N_IR_XMM']<8 or
        f['K_REGION_VALUES']<512 or 2*f['K_REGION_VALUES']>=f['N_IR_SPANS'] or f['K_LEAF_XMM']!=6 or
        f['N_IR_SPILLS']<120 or f['N_IR_SCHEDULE']<8192 or f['N_IR_ANALYSIS']&(f['N_IR_ANALYSIS']-1)):
        raise ValueError('invalid optimizer scratch dimensions')
    if (f['W_TOKENS']!=3 or f['W_TOKEN_OVERFLOW']!=3 or
        f['N_TOKENS']!=f['N_TOKEN_META'] or f['N_TOKEN_OVERFLOW']!=f['N_AUX_OVERFLOW'] or
        any(f['W_'+k]!=1 for k in ('TOKEN_META','AUX_OVERFLOW','SOURCE_LINES','LINE_OVERFLOW',
            'LOCAL_ARRAYS','ARRAY_WORDS','GLOBAL_NAMES','STABLE_IDS'))):
        raise ValueError('token, line or single-word table mismatch')
    if (f['N_FLOW_FUNCTIONS']!=f['N_IR_BLOCKS'] or f['N_H_UNWIND']<f['N_FLOW_FUNCTIONS']+3 or
        f['K_GIR_STACK_RESERVE']<=f['K_STACK_HEADROOM'] or f['K_STACK_HEADROOM']<8192):
        raise ValueError('GIR functions, unwind rows or stack reserve')
    for name,rows in dict(H_SYMBOLS=8192,H_FIXUPS=8192).items():
        if f['N_'+name]!=rows: raise ValueError('image workspace '+name)
    if f['N_SECTION']<1048576: raise ValueError('kernel image too short')
    if (f['N_POLYNOMIAL']<256 or f['N_INLINE_VALUES']<64 or f['N_SPEC_TEMP']<65 or f['N_SPEC_OUTPUTS']<40 or
        f['N_DECODED']<max(32768,3*f['N_BUFFER_OPS']+32)):
        raise ValueError('short arithmetic proof workspace')
    for group in ('NAME NAME_SIZE','MODULE MODULE_SIZE','ID ID_SIZE','INTENT INTENT_SIZE',
                  'ITEM_NAME ITEM_SIZE','CODE_SIZE OPS STACK BRANCHES HEAP CALLS SPILLS SIMD CONTRACT',
                  'IR_COUNT IR_BLOCKS IR_LOOPS IR_MISSES IR_SPILLS IR_INLINE IR_FOLDS IR_FLAGS'):
        cells=[f['C_QUERY_'+key] for key in group.split()]
        if cells!=list(range(cells[0],cells[0]+len(cells))):
            raise ValueError('invalid query tuple '+group)
    if f['K_INVALID_ROW']<LAST: raise ValueError('row rejection can alias state')
    if f['K_LAYOUT_BYTES']!=(1<<63)-1 or f['K_PE_BYTES']!=(1<<32)-1:
        raise ValueError('invalid image coordinate or PE field width')

def language_limits(state,limits):
    # These bounds are public promises shared with the checked-in spec.
    for key,actual in (
        ('computedArrayWordsPerFrame',None),
        ('structs',None),('fields',None),('recordArrayPayloadWords',None),
        ('blockDepth',state.N_LIFETIMES-1),
        ('bodyBytes',None),('codeBytes',None),
        ('linkedImageBytes',None),('linkedImageOffsetBits',state.K_LAYOUT_BYTES.bit_length()+1),
        ('peImageBytes',state.K_PE_BYTES),
        ('functions',None),('sourceFiles',None),
        ('textBytes',2**32-1),('sourceBytes',2**63-2)):
        if key not in limits or limits[key]!=actual: raise ValueError('language limit disagrees with table '+key)
    if any(limits[k] is not None for k in ('tokensIncludingEOF','stringLiteralPoolBytes','textArenaBytes',
                                           'activeSlots','arguments','constants',
                                           'constantArrayPoolBytes','collectionArenaBytes','vectorElements','mapEntries')):
        raise ValueError('counts use the input and activation budgets')

def named_access(text,path):
    # Seed source has line comments, quoted user programs are not seed input.
    without_comments=re.sub(r'//[^\n]*','',text)
    if re.search(r'\b(?:put|get)\s*\(\s*(?:\(\s*)*[-+]?\s*\d',without_comments):
        raise ValueError('unnamed state cell in '+path)
    if re.search(r'\bselector_part\s*\([^,]+,\s*[0-9]',without_comments):
        raise ValueError('unnamed selector pair in '+path)
    for key in re.findall(r'\bA_([A-Z0-9_]+)\s*\+',without_comments):
        # Scalar lookup helpers with in-place checks (including one-past-end
        # comparisons) avoid constructing a temporary record per token.
        if key not in DIRECT.get(path,()):
            raise ValueError('use a bounded region accessor for '+key+' in '+path)

DIRECT={
    'src/host_scan.gy':{'H_SYMBOLS','H_FIXUPS'},
    'src/host_image.gy':{'H_UNWIND'},
    'src/source.gy':{'TOKENS','TOKEN_OVERFLOW','TOKEN_META','AUX_OVERFLOW','SOURCE_LINES','LINE_OVERFLOW','FUNCTIONS','LOCAL_BINDINGS','GLOBAL_NAMES'},
    'src/namespaces.gy':{'STABLE_IDS'},'src/inline.gy':{'IR_INLINE'},
    'src/decimal.gy':{'DECIMAL_WORK'}
}

def layout(text):
    pairs=re.findall(r'^const ([ANCK]_[A-Z0-9_]+) = ([0-9]+);$',text,re.M)
    sizes=re.findall(r'^const (W_[A-Z0-9_]+) = ([0-9]+);$',text,re.M)
    fields={k:int(v) for k,v in pairs+sizes}
    if len(fields)!=len(pairs)+len(sizes) or len(fields)!=len(re.findall('^const ',text,re.M)):
        raise ValueError('invalid or duplicate compiler constant')
    regions={k[2:] for k in fields if k.startswith('A_')}
    if not regions or any(regions!={k[2:] for k in fields if k.startswith(prefix)} for prefix in ('N_','W_')):
        raise ValueError('incomplete region description')
    # Nominal ordinals and array tags must be disjoint at full page
    # capacity. A larger direct prefix cannot move the scalar tags.
    if min(fields['W_STRUCTS'],fields['W_ARRAY_WORDS'])<1:
        raise ValueError('invalid type stride')
    max_ordinal=fields['N_STRUCTS']+(1<<37)//fields['W_STRUCTS']-1
    array_base=fields['K_BOOL_ARRAY']
    table_end=fields['K_WORD_TABLE']+fields['N_ARRAY_WORDS']+(1<<37)//fields['W_ARRAY_WORDS']
    if (fields['K_RECORD_ARRAY_MASK']!=(1<<fields['K_RECORD_ARRAY_SHIFT'])-1 or
        fields['K_RECORD_ARRAY_MASK']<2048 or fields['K_RECORD_ARRAY_TAG']&fields['K_RECORD_ARRAY_MASK'] or
        fields['K_NOMINAL_BASE']<table_end or fields['K_NOMINAL_BASE']+max_ordinal>=fields['K_RECORD_ARRAY_TAG'] or
        fields['K_RECORD_ARRAY_TAG']+((max_ordinal+1)<<fields['K_RECORD_ARRAY_SHIFT'])>1<<63):
        raise ValueError('invalid type encoding')
    array_mask=fields['K_SCALAR_ARRAY_MASK']
    if array_base<=8192 or array_base+4*(array_mask+1)>fields['K_WORD_TABLE'] or array_mask!=4095 or any(fields['K_'+name+'_ARRAY']!=array_base+i*(array_mask+1)
                               for i,name in enumerate(('BOOL','FLOAT','STR','F32'))):
        raise ValueError('overlapping scalar or record array tags')
    if fields['K_EXTRA_WORDS']!=EXTRA_WORDS or fields['N_SUGGESTIONS']<fields['N_FUNCTIONS']+fields['N_STRUCTS']:
        raise ValueError('invalid paged storage or diagnostic capacity')
    if (fields['K_F32']!=4094 or fields['K_F64']!=4095 or fields['N_DECIMAL_WORK']!=2 or
        fields['W_DECIMAL_WORK']<125):
        raise ValueError('invalid decimal scratch')
    if (fields['K_TEXT_CURSOR_OFFSET']!=524288+144 or fields['K_OWNER_CURSOR_OFFSET']!=524288+232 or
        fields['K_BYTE_CURSOR_OFFSET']!=524288+248 or fields['K_STACK_FLOOR_OFFSET']!=524288+304):
        raise ValueError('invalid cursor ABI')
    if [fields[k] for k in ('K_VIEW_DATA','K_VIEW_MARK','K_VIEW_SIZE')]!=[8,16,24]:
        raise ValueError('invalid byte descriptor ABI')
    scratch=[fields[k] for k in ('K_SAVED_RESULT','K_CALL_TEXT_MARK','K_TEST_TEXT_MARK',
                                   'K_CALL_OWNER_MARK','K_CALL_BYTE_MARK','K_RECORD_AREA')]
    if fields['K_FRAME_TEMP_BASE']!=288 or scratch!=list(range(1008,1056,8)):
        raise ValueError('overlapping or invalid activation ABI')
    ranges=[]
    for key in regions:
        start=fields['A_'+key]
        n=fields['N_'+key]; width=fields['W_'+key]
        end=start+n*width
        if min(n,width)<1 or not (0<=start<end<=BASE_END or EXTRA_FIRST<=start<end<=LAST):
            raise ValueError('out of bounds '+key)
        ranges.append((start,end,key))
    ranges.sort()
    for (_,end,x),(start,_,y) in zip(ranges,ranges[1:]):
        if end>start: raise ValueError('overlapping tables '+x+' and '+y)
    cells={}
    for k,value in fields.items():
        if not k.startswith('C_'): continue
        length={'C_INLINE_ARGUMENTS':4,'C_SPEC_VALUES':6,'C_SELECTOR_BYTES':257,'C_GX_IAT':9}.get(k,1)
        if not any(start<=value and value+length<=end and name in ('CONTROL','QUERY_OUTPUT','SELECTOR','OPT_STATE','IMAGE_STATE')
                   for start,end,name in ranges):
            raise ValueError('invalid state cell '+k)
        for slot in range(value,value+length):
            if slot in cells: raise ValueError('overlap '+cells[slot]+' and '+k)
            cells[slot]=k
    indexes=[value for key,value in fields.items() if key.startswith('K_PAGE_')]
    if not indexes or not 0<min(indexes)<=max(indexes)<256 or len(indexes)!=len(set(indexes)):
        raise ValueError('invalid or duplicate sparse bank')
    for first,group in ((16,'ARRAY_POOL_TOP'),
                        (46,'PAGE_ROOT PAGE_LIST GIR_BOUND SOURCE_BASE SOURCE_CAPACITY TABLE_FILE_SIZE'),
                        (60,'ARTIFACT_BASE ARTIFACT_CAPACITY'),
                        (622,'ARTIFACT_ROOT SOURCE_ROOT'),
                        (531,'BX_SCAN BX_ACTIVE BX_SAVES BX_MOVED'),
                        (540,'DIAGNOSTIC_OFFSET DIAGNOSTIC_COLUMN'),
                        (550,'CODE_BASE CODE_CAPACITY CODE_LARGE DISCARD_MODE'),
                        (560,'LINK_DELTA LINK_STATUS PAR_JOBS PAR_REJECTION PAR_RANK'),
                        (565,'SPEC_VALUES'),
                        (571,'SPEC_COUNT DETAIL_CURSOR'),
                        (573,'CODE_ROOT CODE_DIRECT CODE_ZERO SEGMENT_START SEGMENT_INPUT SEGMENT_BYTES SEGMENT_END'),
                        (580,'MANIFEST_ROOT MANIFEST_BYTES H_SYMBOL_COUNT'),
                        (583,'IC_PATH IC_COMMAND IC_PHASE IC_ROLE IC_FROM IC_LENGTH IC_WORD'),
                        (590,'IC_OLD IC_OLD_BYTES IC_EXE IC_EXE_BYTES IC_ARGS IC_ARGS_BYTES '
                             'IC_MANIFEST IC_MANIFEST_BYTES IC_INPUT IC_INPUT_BYTES '
                             'IC_OUTPUT IC_OUTPUT_BYTES IC_NEW IC_NEW_BYTES'),
                        (604,'IC_SECOND IC_COMPILER IC_PREFIX IC_UNITS IC_TABLE IC_ARTIFACT '
                             'IC_REUSED IC_DIRTY IC_VALID IC_METADATA IC_REPLACE IC_TRACK IC_PROOFS QUERY_LOADS QUERY_RODATA IC_BATCH')):
        for expected,key in enumerate(group.split(),first):
            if fields['C_'+key]!=expected: raise ValueError('invalid host state cell '+key)
    consumers(fields)
    return SimpleNamespace(**fields),ranges

def host_buffers(state,text):
    # Assembly uses byte displacements. Check all shared data paths against
    # the layout, including the transition between direct and sparse words.
    def frame(key):
        start=text.index('frame '+key+' ')
        return text[start:text.index('\nend 1',start)]
    # Unit offsets and module slots must grow together. Validate the host
    # mapper against the same row geometry used by paged_row in the guest.
    if state.W_UNITS!=state.W_MODULES or state.W_UNITS!=2:
        raise ValueError('file and module continuation mismatch')
    unit=frame('source-row')
    direct,sparse=state.N_UNITS,state.K_PAGE_UNITS<<37
    shift=37-(state.W_UNITS.bit_length()-1)
    if (f'  cmpi rcx {direct}\n  jb source-direct\n  subi rcx {direct}\n' not in unit or
        f'  mov r11 rcx\n  shr r11 {shift}\n  jne source-invalid\n' not in unit or
        f'  muli rcx {state.W_UNITS}\n  imm r11 {sparse}\n  add rcx r11\n' not in unit or
        f'label source-direct\n  muli rcx {state.W_UNITS}\n  addi rcx {state.A_UNITS}\n' not in unit or
        '  subi rcx 1\n  call source-row\n  test rcx\n  jl usage\n' not in text):
        raise ValueError('host source row addressing')
    if ('  ld rax r14 '+str(8519744+8*state.C_QUERY_UNSAFE)+'\n') not in frame('write-parameters'):
        raise ValueError('invalid raw memory flag')
    def disp(cell): return str(8519744+8*cell)
    locations=text.count('  call fn:diagnostic_location\n')
    if (not locations or '  ld rax r14 '+disp(state.C_DIAGNOSTIC_OFFSET)+'\n' not in text or
        text.count('  call fn:diagnostic_location\n  ld rdx r14 '+disp(state.C_DIAGNOSTIC_COLUMN)+'\n') != locations or
        '  imm rax '+str(2**63-2)+'\n' not in frame('source-extent')):
        raise ValueError('invalid source coordinate ABI')
    sealed=frame('fn:packed_seal')
    # Shared coordinates and storage use signed i64. Only the PE branch
    # packs a directory and narrows file offsets and sizes to DWORDs.
    header,entry,ret=1024,29,18
    end=state.K_LAYOUT_BYTES
    bits=end.bit_length()
    pe=state.K_PE_BYTES
    for name,fields in (
        ('fn:packed_begin',(('imm rax',end),('subi rax',entry+ret),
                            ('addi rax',entry),('imm r8',entry))),
        ('fn:packed_end',(('cmpi rbx',header+(4<<20)-ret),('lea r11 rax',(64<<10)-entry-ret),('imm r8',ret))),
        ('fn:packed_seal',(('imm r11',pe),('ld r11 r14',disp(state.C_HOST_KIND)),
                           ('ld r11 r14',disp(state.C_ELF_MODE)))),
        ('fn:seal_arrays',(('shr r11',bits-3),('shr rdx',pe.bit_length()))),
        ('append-tables',(('imm rax',end),)),
        ('fn:move_code',(('imm rax',end),))):
        code=frame(name).splitlines()
        for instruction,bound in fields:
            if f'  {instruction} {bound}' not in code:
                raise ValueError('invalid packed code extent in '+name)
    for name,reg in [('code-space','rcx'),('job-row','rcx'),('job-advance','rbx'),
                     ('fn:fix','rdx'),('fn:emit','rdx')]:
        if f'  test {reg}\n  jl ' not in frame(name):
            raise ValueError('missing nonnegative coordinate guard in '+name)
    if ('  jne seal-extent\nlabel seal-pe' not in sealed or
        '  test rdi\n  je seal-grow' not in sealed or
        '  test rdi\n  je directory-ready' not in sealed or
        f'  imm rax {pe}\n' in frame('buffer-space')):
        raise ValueError('ELF must use the full-width text buffer')
    for reg in ('rcx','rsi'):
        if f'  mov r11 {reg}\n  shr r11 {pe.bit_length()}\n  jne ' not in sealed:
            raise ValueError('missing PE directory bound')
    fix=frame('fn:fix')
    if ('  neg rcx\n  test rcx\n  jle ' not in fix or
        '  addi rax 8\n  cmp rcx rax\n  jb ' not in fix or '  st rdx rcx -8\n' not in fix):
        raise ValueError('missing checked i64 immediate fixup')
    for name,reg in [('fn:fix','rdx'),('fn:emit','rax')]:
        code=frame(name)
        for bound,branch in [(-(1<<31),'jl'),((1<<31)-1,'jg')]:
            if f'  cmpi {reg} {bound}\n  {branch} ' not in code:
                raise ValueError('invalid signed displacement guard in '+name)
    for cell in (state.C_ABI_START,state.C_ABI_SIZE):
        if '  imm rcx '+str(cell)+'\n  call fn:get\n' not in sealed:
            raise ValueError('invalid import directory state slot')
    coff='  st rax r14 '+str(8519744+8*state.C_COFF_MODE)
    if text.count(coff+'\n')!=1 or '  imm rax 1\n'+coff+'\n' not in text:
        raise ValueError('invalid explicit COFF selector')
    selector='label store-arch\n'
    choice='  st rax r14 '+str(8519744+8*state.C_SYSTEM_TARGET)
    if text.count(selector)!=1 or text.count(choice+'\n')!=1 or choice not in text.split(selector,1)[1].split('label strip-target',1)[0]:
        raise ValueError('invalid target selector')
    if 'label have-output' in text:
        path_check=text.split('label have-output',1)[1].split('label accepted-path',1)[0]
        if ('  ld rax r14 '+str(8519744+8*state.C_SYSTEM_TARGET)+'\n  test rax\n  jne accepted-path') not in path_check:
            raise ValueError('invalid system artifact path check')
    frames=[]
    for name,keys in [('source-space','SOURCE_CAPACITY SOURCE_BASE SOURCE_CAPACITY SOURCE_BASE'),
                      ('artifact-space','GIR_BOUND SYSTEM_TARGET ARTIFACT_CAPACITY ARTIFACT_BASE ARTIFACT_CAPACITY ARTIFACT_BASE'),
                      ('append-tables','TABLE_FILE_SIZE ARRAY_POOL_TOP ARTIFACT_BASE ARTIFACT_CAPACITY SEGMENT_BYTES SEGMENT_END ARTIFACT_BASE SEGMENT_END SEGMENT_BYTES TABLE_FILE_SIZE')]:
        body=frame(name)
        expected=[8519744+8*getattr(state,'C_'+key) for key in keys.split()]
        if name=='source-space': expected.insert(1,26849088)  # initial input window
        uses=[int(x) for x in re.findall(r'^  (?:ld|st|lea) \w+ r14 (\d+)$',body,re.M) if int(x)>=8519744]
        if uses!=expected: raise ValueError('state references in '+name)
        frames.append(body)
    bias=(state.K_PAGE_TABLES<<37)-state.N_ARRAY_WORDS
    for line in ('cmpi r13 '+str(state.N_ARRAY_WORDS),'lea rcx r13 '+str(state.A_ARRAY_WORDS),
                 'imm rcx '+str(bias)):
        if '  '+line+'\n' not in frames[-1]: raise ValueError('invalid table displacement')
    frames.append(unit)
    # Source directory offsets consume three 15-bit digits and an
    # 18-bit byte index. Verify the same root and shifts on both hosts.
    source=frame('byte-slice')
    offsets=[int(v) for v in re.findall(r'^  shr rcx (\d+)$',source,re.M)]
    if (offsets != [48,33,18] or source.split('label byte-absent')[0].count('  call sparse-page')!=4 or
        '  lea r10 r14 '+str(8519744+8*state.C_MANIFEST_ROOT)+'\n' not in frame('manifest-slice') or
        '  lea r10 r14 '+str(8519744+8*state.C_SOURCE_ROOT)+'\n' not in frame('source-slice') or
        '  lea r10 r14 '+str(8519744+8*state.C_ARTIFACT_ROOT)+'\n' not in frame('artifact-slice') or
        '  lea r10 r14 '+str(8519744+8*state.C_CODE_ROOT)+'\n' not in frame('code-slice') or
        '  lea rcx r14 '+str(8519744+8*state.C_CODE_ZERO)+'\n' not in source or
        '  call image-slice' not in frame('artifact-transfer') or
        '  call artifact-transfer' not in frame('ic:writer') or
        '  call source-slice' not in frame('fn:peek') or
        '  call source-emit' not in frame('ic:writer')):
        raise ValueError('invalid paged source addressing')
    for name in ('code-grow','code-slice','code-bytes','code-store','code-fetch','code-reference','compact-unwind','table-slice','image-slice',
                 'byte-slice','artifact-slice','artifact-view','artifact-word','artifact-transfer',
                 'manifest-path','manifest-slice','input-slice','source-fill','source-slice','source-bom','source-emit','source-compare','fn:peek'):
        frames.append(frame(name).replace('win:fill','host:fill').replace('os:memset','host:fill').replace('win:copy','host:copy').replace('os:memcpy','host:copy'))
    # The bootstrap manifests contain independently assembled hosts.
    # Shared snapshot views, publication order and range checks must agree.
    for name in ('ic:io','ic:prepare','ic:publish','ic:manifest','ic:envelope','ic:writer',
                 'ic:page','ic:generated','ic:snapshot-space','ic:emit',
                 'ic:producer','ic:producer-read','ic:producer-check','ic:scan-key',
                 'ic:geometry','ic:fold','ic:fetch','ic:reader','ic:release','ic:slice','ic:seal','ic:stream'):
        body=frame(name).replace('win:copy','host:copy').replace('os:memcpy','host:copy')
        frames.append(body)
    # The outer Windows error path uses the command's stack frame.
    # Nested readers must terminate without accessing that frame.
    if 'frame win:fill ' in text:
        if ('label ic:read-failed\n  call internal-fault\n  int3\n' not in text or
                re.search(r'^  j\w+ (io|finish)$',frame('ic:io'),re.M)):
            raise ValueError('unsafe snapshot read failure path')
    for name,keys in [('ic:prepare','INPUT INPUT_BYTES PATH OLD'),
                      ('ic:publish','PHASE PHASE OUTPUT OUTPUT_BYTES PHASE PHASE PHASE PATH NEW NEW_BYTES REPLACE PHASE'),
                      ('ic:manifest','MANIFEST MANIFEST_BYTES'),
                      ('ic:writer','EXE ARGS ARGS_BYTES MANIFEST_BYTES INPUT_BYTES OUTPUT OUTPUT_BYTES'),
                      ('ic:scan-key','EXE'),('ic:load','OLD'),('ic:compiler','EXE')]:
        slots=[8519744+8*getattr(state,'C_IC_'+key) for key in keys.split()]
        if name=='ic:manifest':
            slots[:0]=[8519744+8*cell for cell in (state.C_SOURCE_ROOT,state.C_MANIFEST_ROOT,state.C_MANIFEST_BYTES)]
        found=[int(x) for x in re.findall(r'^  (?:ld|st|lea) \w+ r14 (\d+)$',frame(name),re.M)
               if int(x)>=8519744]
        if found!=slots: raise ValueError('snapshot state references in '+name)
    # The staging directory and generated pages must be independent
    # of the executable, source and artifact lengths.
    reservation=frame('ic:snapshot-space')
    if ('  call ic:alloc' not in reservation or '  call ic:snapshot-space' not in frame('ic:io')
            or '  call ic:geometry' not in reservation or ' r14 ' in reservation):
        raise ValueError('invalid generated word allocator')
    if ('  call ic:producer' not in frame('ic:load') or '  call ic:writer' not in frame('ic:commit')
            or '  call ic:rewind' not in frame('ic:writer')):
        raise ValueError('snapshot stream path')
    return frames+[frame("source-extent"),frame("buffer-target")]

def linux_workspace(text,scan):
    # The fixed image must end after the control page. The link window
    # follows the initial source window and may grow independently.
    state={k:int(v) for k,v in re.findall(r'^virtual (\S+) (\d+)$',text,re.M)}
    end=int(re.search(r'^const H_EXTRA_RVA = (\d+);$',scan,re.M)[1])
    if (end%4096 or state['ctx']!=end-4096 or state['sources']+16>end or
        any(p<end-4096 or p+8>end or p%8 for k,p in state.items() if not k.startswith('guest:')) or
        len(set(state.values()))!=len(state)):
        raise ValueError('Linux loader control page')
    start=text.split('label not-explain\n',1)[1].split('  addr rax @448\n',1)[0]
    offset=26849088+(4<<20)
    link=8454144
    if (f'  imm rsi {offset+link}\n' not in start or
        f'  lea rcx rax {offset}\n  putrip rcx payload\n' not in start or
        f'  imm rcx {link}\n  st rcx r14 8520232\n' not in text):
        raise ValueError('Linux working windows')

def validate(root=ROOT):
    state,ranges=layout((root/'src/arena.gy').read_text('ascii'))
    if (state.A_CONTROL,state.A_TOKENS,state.A_ARRAY_WORDS,
        state.A_TOKEN_OVERFLOW)!=(0,1024,88375296,EXTRA_FIRST):
        raise ValueError('host ABI displacement mismatch')
    if state.A_ARRAY_WORDS+state.N_ARRAY_WORDS!=LAST or 2*state.N_ARRAY_WORDS!=state.N_TOKENS+state.N_TOKEN_OVERFLOW:
        raise ValueError('table pages must cover the lexer budget')
    if (state.A_HOST_UNITS!=state.A_UNITS+state.N_UNITS*state.W_UNITS or
        state.N_HOST_UNITS!=5 or state.W_HOST_UNITS!=2 or
        state.A_UNITS<EXTRA_FIRST):
        raise ValueError('internal source rows must follow user units')
    # Each bootstrap host must be independently assemblable by its
    # predecessor. Everything but the OS page service must agree.
    cores=[]
    buffers=[]
    for name in ('linux','windows'):
        text=(root/'host'/(name+'.gya')).read_text('ascii')
        if name=='linux': linux_workspace(text,(root/'src/host_scan.gy').read_text('utf8'))
        fill='os:memset' if name=='linux' else 'win:fill'
        buffers.append(host_buffers(state,text.replace('  call '+fill+'\n','  call host:fill\n')))
        core=text[text.index('frame sparse-cell '):text.index('frame fn:get ')]
        if 'lea rcx r14 '+str(8519744+8*state.C_PAGE_ROOT)+'\n' not in core:
            raise ValueError('sparse directory ABI '+name)
        cores.append(core[:core.index('  mov rbx rcx\n  ld rax rbx 0')]+core[core.index('  st rax rbx 0'):])
    if buffers[0]!=buffers[1]: raise ValueError('shared host buffer code disagrees')
    if cores[0]!=cores[1]:
        raise ValueError('sparse host lookup disagrees')
    language_limits(state,json.loads((root/'docs/language.json').read_text('utf8'))['limits'])
    for path in (root/'platform/sources.txt').read_text('ascii').splitlines():
        named_access((root/path).read_text('utf8'),path)
    return state,ranges
