"""Check a trusted Gyeol kernel ZIP against its own proofs and C headers.

Compare with a trusted SHA256SUMS before running this test. It checks the
ELF and COFF profiles emitted by Gyeol. It cannot establish authenticity.
The checks do not execute any code in the archive or extract any files.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile

import struct
def inspect_obj(raw,win):
 # Return the file offset and available size for each global function.
 def word(fmt,begin):return struct.unpack_from('<'+fmt,raw,begin)
 def cstr(data,i):
  assert i>=0 and i<len(data)
  return data[i:data.index(b'\0',i)].decode('ascii')
 external={}
 if win:
  # Microsoft COFF has 18-byte symbol records including auxiliary entries.
  machine,nsec,_,syms,nsym,opsize,flags=word('HHIIIHH',0)
  assert machine==0x8664 and not opsize
  sect=[word('8sIIIIIIHHI',20+40*i)for i in range(nsec)]
  strings=raw[syms+nsym*18:]
  assert struct.unpack_from('<I',strings)[0]==len(strings)
  idx=0
  while idx<nsym:
   nm,offset,seg,kind,scope,extra=word('8sIhHBB',syms+18*idx)
   if scope==2:
    assert kind==32 and 0<seg<=nsec
    row=sect[seg-1]
    assert row[0].rstrip(b'\x00')==b'.text' and row[-1]&0x20000000 and offset<row[3]
    sym=cstr(strings,struct.unpack_from('<I',nm,4)[0]) if nm[:4]==bytes(4) else nm.rstrip(b'\0').decode('ascii')
    assert sym not in external
    external[sym]=(row[4]+offset,row[3]-offset)
   idx+=1+extra
  assert idx==nsym
 else:
  assert raw[:6]==b'\x7fELF\x02\x01' and word('HH',16)==(1,62)
  # Each ELF symbol table points to its own string table via sh_link.
  table,=word('Q',40)
  width,size=word('HH',58)
  assert width==64
  sections=[word('IIQQQQIIQQ',table+width*i)for i in range(size)]
  for row in sections:
   if row[1]!=2:continue
   assert row[-1]==24 and row[5]%24==0
   chars=sections[row[6]]
   assert chars[1]==3
   strings=raw[chars[4]:chars[4]+chars[5]]
   for at in range(row[4],row[4]+row[5],24):
    name,flags,other,index,offset,size=word('IBBHQQ',at)
    if flags>>4==0:continue
    assert flags==18 and 0<index<len(sections)
    code=sections[index]
    assert code[2]&4 and offset+size<=code[5]
    sym=cstr(strings,name)
    assert sym not in external
    external[sym]=(code[4]+offset,size)
 return external
def match_object(raw,header,proof,win):
 assert proof['objectBytes']==len(raw)
 assert proof['abi']==('ms-x64'if win else 'sysv-amd64')
 exports=inspect_obj(raw,win)
 assert len(exports)==len(proof['exports'])
 normalized=[]
 for item in proof['exports']:
  s=item['linkSymbol']
  name=item['symbol']
  assert re.fullmatch(r'gyeol_v1_'+('w' if win else 's')+r'[iuvdpnb]+_[0-9a-f]{16}_[0-9a-f]{16}_'+re.escape(name),s)
  assert s in exports and name not in exports
  # Check the exported declaration, label, preprocessor boundary and
  # fallible call path in each header separately. Which inputs require
  # a scalar range check follows from the independent proof record.
  assert not re.search(r'(?m)^\s*#\s*(?:define|undef)\b',header)
  pattern=r'(?m)^(\w+ )'+('' if win else r'__attribute__\(\(sysv_abi\)\) ')+re.escape(name)+r'\(([^)]*)\) __asm__\("(\w+)"\);$'
  bindings=re.findall(pattern,header)
  assert len(bindings)==1 and bindings[0][2]==s,(name,bindings)
  result,params,_=bindings[0]
  prefix=result+('' if win else '__attribute__((sysv_abi)) ')
  direct=prefix+name+'('+params+') __asm__("'+s+'");'
  assert header.splitlines().count(direct)==1
  uses_checked=bool(item['inputRanges'])
  assert all(r['check']=='GYEOL_DEBUG header' for r in item['inputRanges'])
  assert uses_checked==('gyeol_valid_'+name+'(' in header)
  if win or uses_checked:
   if win:
    compiler='defined(_MSC_VER) && !defined(__clang__)'
    cond='#if '+('defined(GYEOL_DEBUG) || ('+compiler+')' if uses_checked else compiler)
   else:cond='#ifdef GYEOL_DEBUG'
   decl=prefix+s+'('+params+');'
   wrapper='static inline '+prefix+name+'('+params+') {'
   assert header.splitlines().count(decl)==header.splitlines().count(wrapper)==1
   assert cond+'\n'+decl+'\n'+wrapper+'\n' in header
   assert '\n#else\n'+direct+'\n#endif\n' in header
   body=header.split(wrapper+'\n')[1].split('\n}')[0]
   arglist=','.join(re.findall(r'\bgyeol_a\d+\b',params))
   call='  return '+s+'('+arglist+');'
   if uses_checked:
    invalid='  if (!gyeol_valid_'+name+'('+arglist+'))'
    if win:
     guard=['#ifdef GYEOL_DEBUG',invalid+' {','#if defined(_MSC_VER)',
            '    __fastfail(5);','#else','    __builtin_trap();','#endif','  }','#endif']
    else:
     guard=[invalid+' __builtin_trap();']
    assert body.splitlines()==guard+[call],(name,body)
    assert 'static inline '+prefix+'gyeol_checked_'+name+'('+params+') {\n  return '+name+'('+arglist+');\n}' in header
   else:assert body==call
  begin,size=exports.pop(s)
  body=bytes.fromhex(item['hex'])
  assert item['proof']['bytes']==len(body) and body and raw[item['offset']:item['offset']+len(body)]==body
  # Recompute the emitted body's FNV-1a field from the checked byte range.
  # The contract field is compared as a name. This does not rerun a proof.
  h=14695981039346656037
  for octet in body:h=((h^octet)*1099511628211)&((1<<64)-1)
  assert s.split('_')[4]==format(h,'016x')
  if win:
   assert begin==item['entryOffset'] and len(body)+item['offset']<=begin and 0<item['adapterBytes']<=size
  else:
   assert begin==item['offset'] and len(body)==size
  # Remove just the ABI letter before comparing the two targets.
  normalized.append((s[:9]+s[10:],body))
 assert not exports
 return normalized
def inspect_archive(p):
 pairs={};mutants=guards=0
 with zipfile.ZipFile(p) as archive:
  assert archive.testzip()is None
  assert len(archive.namelist())==len(set(archive.namelist()))
  for k in archive.namelist():
   if not k.endswith(('.o','.obj')):continue
   win=k.endswith('.obj')
   stem=k.rsplit('.',1)[0]
   raw=archive.read(k)
   hdr=archive.read(stem+'.h').decode()
   proof=json.loads(archive.read(stem+'.json'))
   key=stem.rsplit('/',1)[-1]
   rows=match_object(raw,hdr,proof,win)
   assert win not in pairs.setdefault(key,{})
   pairs[key][win]=rows
   first=proof['exports'][0]
   link=first['linkSymbol']
   mutated=link[:9]+('s'if win else'w')+link[10:]
   if first['inputRanges']:
    assert '#ifdef GYEOL_DEBUG' in hdr
    try:match_object(raw,hdr.replace('#ifdef GYEOL_DEBUG','#if 0',1),proof,win)
    except AssertionError:guards+=1
    else:raise AssertionError(('undetected disabled validation',k))
   wrong=bytearray(raw)
   wrong[first['offset']]^=1
   # Damage only in-memory copies. No test invokes a mismatched target.
   for damaged,other in [(raw,hdr.replace(link,mutated)),(bytes(wrong),hdr),(raw.replace(link.encode(),mutated.encode()),hdr),
      (raw,hdr+'\n#define '+first['symbol']+' '+link+'\n')]:
    try:match_object(damaged,other,proof,win)
    except AssertionError:mutants+=1
    else:raise AssertionError(('undetected damage',k))
 assert pairs and all(set(p)=={False,True} and p[False]==p[True] for p in pairs.values())
 assert mutants==8*len(pairs) and guards>0
 return dict(archive=hashlib.sha256(p.read_bytes()).hexdigest(),objectCount=2*len(pairs),sameLeafPairs=len(pairs),negativeControls=mutants+guards,disabledValidation=guards)


if __name__=='__main__':
 parser=argparse.ArgumentParser(description=__doc__)
 parser.add_argument('archive',type=Path)
 if not __debug__:parser.error('enable Python assertions')
 print(json.dumps(inspect_archive(parser.parse_args().archive)))
