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
    'ORIGINS':5,'IMAGE_STATE':51,'FLOW_FUNCTIONS':9,
    'H_SYMBOLS':3,'H_FIXUPS':2,'H_UNWIND':16,
    'IMAGE_TEXT':1,'LOCAL_BINDINGS':5,'LOCAL_NAMES':4,'LIFETIMES':6,'FUNCTIONS':24,'FORMALS':2,'STRUCTS':56,'MODULES':2,
    'METADATA':4,'SUGGESTIONS':4,'REVERSE_EDGES':4,'MACHINE_RANGES':5,'UNITS':2,
    'LOCAL_CONSTANTS':2,'KERNEL_METRICS':12,'IR_SCHEDULE':8,'IR_SPILLS':1,
    'IR_INSTRUCTIONS':12,'IR_BLOCKS':16,'IR_LOOPS':6,'IR_VALUES':8,'IR_INLINE':128,
    'IR_ANALYSIS':8,'IR_SPANS':4,'IR_DEBUG':16,'OWNER_TYPES':4,'INFERENCE':3,
    'LIFETIME_FNS':4,'TAIL_FUNCTIONS':2,'IR_BINDINGS':8,'IR_GPR':4,'IR_XMM':4,
    'KERNEL_NAMES':2,'KERNEL_STATE':10,'KERNEL_DECLS':128,'EXPORTS':1,'SECTION':1,
    'SPEC_TEMP':8,'SPEC_NODES':8,'SPEC_OUTPUTS':10,'BUFFER_OPS':7,'DECODED':7
}
PER_FUNCTION=('METADATA','REVERSE_EDGES','MACHINE_RANGES','INFERENCE','IR_INLINE',
              'IR_DEBUG','LIFETIME_FNS','KERNEL_METRICS','TAIL_FUNCTIONS','KERNEL_DECLS','EXPORTS')
def consumers(f):
    for k,n in MIN_ROW.items():
        if f['W_'+k]<n: raise ValueError('short row '+k)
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
    if (f['N_SPEC_TEMP']<65 or f['N_SPEC_NODES']<4096 or f['N_SPEC_OUTPUTS']<40 or
        f['N_DECODED']<max(32768,3*f['N_BUFFER_OPS']+32)):
        raise ValueError('short arithmetic proof workspace')
    for group in ('NAME NAME_SIZE','MODULE MODULE_SIZE','ID ID_SIZE','INTENT INTENT_SIZE',
                  'ITEM_NAME ITEM_SIZE','CODE_SIZE OPS STACK BRANCHES HEAP CALLS SPILLS SIMD CONTRACT',
                  'IR_COUNT IR_BLOCKS IR_LOOPS IR_MISSES IR_SPILLS IR_INLINE IR_FOLDS IR_FLAGS'):
        cells=[f['C_QUERY_'+key] for key in group.split()]
        if cells!=list(range(cells[0],cells[0]+len(cells))):
            raise ValueError('invalid query tuple '+group)
    if f['K_INVALID_ROW']<LAST: raise ValueError('row rejection can alias state')

def language_limits(state,limits):
    # These bounds are public promises shared with the checked-in spec.
    for key,actual in (
        ('computedArrayWordsPerFrame',state.K_FRAME_WORDS),
        ('structs',state.N_STRUCTS),
        ('blockDepth',state.N_LIFETIMES-1),
        ('tokensIncludingEOF',state.N_TOKENS+state.N_TOKEN_OVERFLOW),
        ('sourceBytes',state.N_SOURCE_LINES+state.N_LINE_OVERFLOW-1)):
        if limits[key]!=actual: raise ValueError('language limit disagrees with table '+key)
    if any(limits[k] is not None for k in ('functions','sourceFiles','activeSlots','arguments','constants',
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
    if (fields['K_RECORD_ARRAY_MASK']!=(1<<fields['K_RECORD_ARRAY_SHIFT'])-1 or
        fields['K_RECORD_ARRAY_TAG']<=8192 or fields['K_RECORD_ARRAY_TAG']&fields['K_RECORD_ARRAY_MASK'] or
        fields['K_NOMINAL_BASE']+fields['N_STRUCTS']>=8192):
        raise ValueError('invalid type encoding')
    array_base=fields['K_RECORD_ARRAY_TAG']+(fields['N_STRUCTS']<<fields['K_RECORD_ARRAY_SHIFT'])
    array_mask=fields['K_SCALAR_ARRAY_MASK']
    if array_mask!=4095 or any(fields['K_'+name+'_ARRAY']!=array_base+i*(array_mask+1)
                               for i,name in enumerate(('BOOL','FLOAT','STR'))):
        raise ValueError('overlapping scalar or record array tags')
    if fields['K_EXTRA_WORDS']!=EXTRA_WORDS or fields['N_SUGGESTIONS']<fields['N_FUNCTIONS']+fields['N_STRUCTS']:
        raise ValueError('invalid paged storage or diagnostic capacity')
    if (fields['K_F64']!=4095 or fields['N_DECIMAL_WORK']!=2 or
        fields['W_DECIMAL_WORK']<125):
        raise ValueError('invalid decimal scratch')
    if (fields['K_TEXT_CURSOR_OFFSET']!=524288+152 or fields['K_OWNER_CURSOR_OFFSET']!=524288+232 or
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
        length={'C_CONTRACT_SEEN':8,'C_INLINE_ARGUMENTS':4,'C_SELECTOR_BYTES':257,'C_GX_IAT':9}.get(k,1)
        if not any(start<=value and value+length<=end and name in ('CONTROL','QUERY_OUTPUT','SELECTOR','OPT_STATE','IMAGE_STATE')
                   for start,end,name in ranges):
            raise ValueError('invalid state cell '+k)
        for slot in range(value,value+length):
            if slot in cells: raise ValueError('overlap '+cells[slot]+' and '+k)
            cells[slot]=k
    consumers(fields)
    return SimpleNamespace(**fields),ranges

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
    language_limits(state,json.loads((root/'docs/language.json').read_text('utf8'))['limits'])
    for path in (root/'platform/sources.txt').read_text('ascii').splitlines():
        named_access((root/path).read_text('utf8'),path)
    return state,ranges
