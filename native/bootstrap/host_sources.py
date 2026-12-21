"""Compare the historical Python cold-start model with the native host inputs.

Only --write exports a new host description. Native rebuilds consume the
checked-in text directly. Run this optional maintenance check after changing
the cold-start assembler, command-line diagnostics or embedded metadata.
"""
from pathlib import Path
from struct import unpack_from
import sys,re
import argparse, json
root=Path(__file__).resolve().parents[1]
artifacts={}
sys.path[:0]=[str(root/f) for f in ('bootstrap','win64','linux64')]
from x64 import *
from target import *
from platform13 import platform,core_work
from cli import cli
from self_link import bridges,link_services,GLOBALS
from runtime import runtime
import compiler as elfcc,pe,extended,program
from elf import Linux,memory,output
REG=['rax','rcx','rdx','rbx','rsp','rbp','rsi','rdi',*('r%d'%i for i in range(8,16))]
CC=['o','_','b','ae','e','ne','be','a','_','_','_','_','l','ge','le','g']
def escape(s):
    return ''.join(chr(c) if 33<=c<=126 and c not in (92,) else '\\%02x'%c for c in s) or '\\00'
def source(host):
    a=Assembler() if host==1 else Linux()
    embed(a)
    lines=['# Gyeol native x86-64 machine source v1. See docs/selfhost.md.',
           '# Inputs are labels and operands. The Gyeol compiler encodes instructions and resolves references.',
           'host '+str(host)]
    remap={}
    def sym(name):
        if name.startswith('wide:'): return remap.setdefault(name,'W'+str(len(remap)))
        return name
    def instr(op,*args):
        args=list(map(str,args))
        assert all(not re.search(r'\s',s) for s in args),args
        lines.append(('' if op in ('label','frame','end') else '  ')+' '.join((op,*args)))
    def capture(name,p):
        if name=='begin':
            tag,saved,slots=(list(p)+[(),0][len(p)-1:])[:3]
            lines.append('')
            instr('frame',sym(tag),slots,len(saved),*(REG[i] for i in saved));return
        if name=='end':instr('end',int(p[1]) if len(p)>1 else 1);return
        if name=='mark':instr('label',sym(p[0]));return
        if name in ('jump','call'):instr('jmp' if name=='jump' else name,sym(p[0]));return
        if name=='jumpIf':instr('j'+CC[p[0]],sym(p[1]));return
        if name=='imported':instr('invoke','iat:'+sym(p[0]));return
        if name=='ripStore':instr('putrip',REG[p[1]],sym(p[0]));return
        if name in ('ripAddress','ripLoad'):instr('addr' if name=='ripAddress' else 'getrip',REG[p[0]],sym(p[1]));return
        if name in ('mov','xor','add','sub','cmp','mul'):
            if name!='mov' or p[0]!=p[1]:instr(name,REG[p[0]],REG[p[1]])
            return
        if name in ('test','neg','divide'):instr(name,REG[p[0]]);return
        if name=='boolean':instr('set',p[0]);return
        if name in ('imm','addI','subI','cmpI','andI','mulI','shiftRight'):
            instr('shr' if name=='shiftRight' else name.lower(),REG[p[0]],p[1]);return
        if name=='mem':
            op,r,b,d,wide=p
            assert not wide and op in ([15,183],[15,182],[136],[137]),p
            k={(15,183):'ld16',(15,182):'ld8',(136,):'st8',(137,):'st32'}[tuple(op)]
            instr(k,REG[r],REG[b],d); return
        if name.startswith('load') or name=='lea':
            k=dict(load='ld',load32='ld32',load16='ld16',loadByte='ld8',lea='lea')[name]
            instr(k,REG[p[0]],REG[p[1]],p[2] if len(p)>2 else 0);return
        if name.startswith('store'):
            k=dict(store='st',store32='st32',store16='st16',storeByte='st8')[name]
            instr(k,REG[p[2]],REG[p[0]],p[1]);return
        if name=='emit':
            instr({(243,166):'cmpsb',(243,164):'movsb',(243,170):'stosb',(204,):'int3',(102,):'word',(15,5):'syscall'}[p]);return
        raise ValueError((name,p))
    nested=False
    def wrap(name):
        orig=getattr(a,name)
        def traced(*args,**kwargs):
            nonlocal nested
            if nested:return orig(*args,**kwargs)
            assert not kwargs,kwargs
            capture(name,args)
            nested=True
            try: return orig(*args)
            finally:nested=False
        setattr(a,name,traced)
    for name in ('emit','mark','jump','jumpIf','call','ripAddress','ripLoad','ripStore',
                 'mov','xor','add','sub','cmp','test','mul','neg','shiftRight','divide','boolean',
                 'imm','addI','subI','cmpI','andI','mulI','mem','load','load32','load16','loadByte',
                 'store','store32','store16','storeByte','lea','begin','end'):
        wrap(name)
    if host==1:
        wrap('imported')
        cli(a);runtime(a);bridges(a);link_services(a)
    else:
        elfcc.parse_args(a);elfcc.read_units(a);elfcc.reports(a);elfcc.abi(a);runtime(a,True);link_services(a)
        memory(a);output(a)
    lines+=['','data']
    libs={}
    for name in sorted(a.system):libs.setdefault(pe.library(name),[]).append(name)
    lines.append('imports %d %d'%(len(libs),len(a.system)))
    for dll,items in libs.items():
        lines.append('dll %s %d'%(dll,len(items)))
        for item in items:lines.append('api '+item+' iat:'+item)
    for text,name in a.data.items():lines.append('text %s %s'%(sym(name),escape(text.encode()+b'\0')))
    embedded=('layout','grammar','opcodes','abi-source','collection-elf-runtime','extended-elf-runtime','elf-runtime')
    for key,b in a.blobs.items():
        if key in embedded:continue
        kind='bytes'
        if key.startswith('wide:'):
            kind='wide';b=b.decode('utf-16le').encode('ascii')
        if key in ('packed-prologue','packed-epilogue'):kind='hex'
        lines.append('%s %s %s'%(kind,sym(key),b.hex() if kind=='hex' else escape(b)))
    for i,name in enumerate(EXPORTS.values()):lines.append('virtual guest:'+name+' '+str(CORE_RVA+i*8))
    if host==1:
        for n,o in GLOBALS.items():lines.append('bss '+n+' '+str(o))
    else:
        bss=32*1024*1024
        for n,o in dict(ctx=bss,input=bss+8,size=bss+16,workspace=bss+24,**{'library-size':bss+32,'sources':bss+128,
            'arena-start':bss+4096,'payload':bss+4096+26*1024*1024,'extra-rows':bss+32*1024*1024}).items():
            lines.append('virtual '+n+' '+str(o))
    lines.append('entry entry internal-fault')
    for i,n in HOST.items():lines.append('gate '+str(i)+' gate:'+n)
    lines.append('tables grammar opcodes layout abi-source elf-runtime extended-elf-runtime collection-elf-runtime')
    lines.append('endhost')
    name='host/windows.gya' if host==1 else 'host/linux.gya'
    data=('\n'.join(lines)+'\n').encode()
    artifacts[name]=data
for i in (1,2):source(i)

# Legacy application records and additional extended PE/ELF layouts. They
# describe output programs, never either compiler or any compiler function.
shapes=[]
def patches(raw):
    lines=[]
    for k in range(0,len(raw),48):
        b=raw[k:k+48]
        if not any(b):continue
        if len(set(b))==1:lines.append('fill %d %d %02x'%(k,len(b),b[0]))
        else:lines.append('at %d %s'%(k,b.hex()))
    return lines
lines=['# Extended application target data with two rows per Windows template.']
layout,ops=read_tables();kernel_ops(ops)
for n in range(1122,len(ops)//32):
    b=ops[n*32:n*32+32]
    lines.append('op %d %s'%(n,b[1:1+b[0]].hex()))
for owner in (False,True):
    shape,raw=extended.windows_template(owner)
    lines.append('extend %d %d %s'%(298+int(owner)*2,len(raw),' '.join(map(str,shape[1:]))))
    lines.extend(patches(raw))
for i,raw in enumerate([program.template(),extended.linux_template(False),extended.linux_template(True)]):
    lines.append('elf %d %d'%(i,len(raw)))
    lines.extend(patches(raw))
lines.append('done')
artifacts['host/programs.gyt']=('\n'.join(lines)+'\n').encode()


if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    mode=cli.add_mutually_exclusive_group()
    mode.add_argument('--check',action='store_true')
    mode.add_argument('--write',action='store_true')
    args=cli.parse_args()
    changed=[]
    for name,data in artifacts.items():
        file=root/name
        if file.is_symlink() or file.resolve()!=file:
            raise ValueError('unexpected host path '+name)
        if file.is_file() and file.read_bytes()==data: continue
        changed.append(name)
        if args.write: file.write_bytes(data)
    ok=not changed or args.write
    print(json.dumps(dict(ok=ok,write=args.write,changed=changed)))
    raise SystemExit(0 if ok else 1)
