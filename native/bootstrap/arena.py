"""Static checks for the native compiler memory map. Units are 64-bit cells."""
from pathlib import Path
from types import SimpleNamespace
import re
ROOT=Path(__file__).resolve().parents[1]
BASE_END=2169217
EXTRA_FIRST=2173440
EXTRA_WORDS=6291456+16*32768
LAST=EXTRA_FIRST+EXTRA_WORDS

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
    if (fields['W_IR_EXPANDED']!=fields['W_IR_SCHEDULE'] or fields['N_IR_RENAME']<513 or
        fields['N_IR_FORMALS']<8 or fields['N_IR_SUBSTITUTE']<26 or
        any(fields['W_'+k]!=1 for k in ('IR_RENAME','IR_FORMALS','IR_SUBSTITUTE'))):
        raise ValueError('incompatible inline schedule tables')
    if (fields['K_F64']!=4095 or fields['W_CONSTANTS']!=3 or fields['N_DECIMAL_WORK']!=2 or
        fields['W_DECIMAL_WORK']<125):
        raise ValueError('invalid decimal scratch or constant row')
    if fields['K_TEXT_CURSOR_OFFSET']!=524288+152 or fields['K_OWNER_CURSOR_OFFSET']!=524288+232:
        raise ValueError('invalid cursor ABI')
    scratch=[fields[k] for k in ('K_SAVED_RESULT','K_CALL_TEXT_MARK','K_TEST_TEXT_MARK',
                                   'K_CALL_OWNER_MARK','K_RECORD_AREA')]
    if fields['K_FRAME_TEMP_BASE']!=288 or scratch!=list(range(1016,1056,8)):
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
        length={'C_XMM_STATE':6,'C_CONTRACT_SEEN':8,'C_INLINE_ARGUMENTS':4,'C_SELECTOR_BYTES':257}.get(k,1)
        if not any(start<=value and value+length<=end and name in ('CONTROL','QUERY_OUTPUT','SELECTOR','OPT_STATE')
                   for start,end,name in ranges):
            raise ValueError('invalid state cell '+k)
        for slot in range(value,value+length):
            if slot in cells: raise ValueError('overlap '+cells[slot]+' and '+k)
            cells[slot]=k
    return SimpleNamespace(**fields),ranges

def validate(root=ROOT):
    state,ranges=layout((root/'src/arena.gy').read_text('ascii'))
    if (state.A_CONTROL,state.A_TOKENS,state.A_ARRAY_WORDS,state.A_UNITS,
        state.A_TOKEN_OVERFLOW,state.A_CONSTANTS)!=(0,1024,1119488,2169089,EXTRA_FIRST,8464896):
        raise ValueError('host ABI displacement mismatch')
    for path in (root/'platform/sources.txt').read_text('ascii').splitlines():
        text=(root/path).read_text('utf8')
        for line in text.splitlines():
            if re.search(r'\b(?:put|get)\(\s*[0-9]',line.split('//')[0]):
                raise ValueError('unnamed state cell in '+path+': '+line)
    return state,ranges
