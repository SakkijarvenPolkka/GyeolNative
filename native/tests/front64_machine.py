"""Compare actual x86-64 file-backed code on PE and ELF with a pinned P37.

Run from native/. The host's binaries are also executed. GIRs have no
inspect --symbols body span, so compare the file-backed executable payload
outside the image's headers and zero padding preceding the GIR entry.
For .gy, additionally locate main from inspect and verify its instructions.
This deliberately small decoder is limited to these sample programs.
Unknown shapes fail closed. It is independent of the Gyeol encoder.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from front64_cli import Suite,NATIVE,OTHER,write
from front64_oracle import HI,LO,relative32,self_check

FLOW = """fn main(n:i64)->i64{
    var total:i64=0;
    var i:i64=0;
    while i<n{
        i=i+1;
        if i==2{continue;}
        else if i==7{break;}
        else if i==3{total=total+9;}
        else{total=total+i;}
    }
    return total;
}
"""
DATA = """fn main(n:i64)->unit{
    if n==0{print("결 🌱");}
    else{print("ASCII message");}
}
"""


def digest(data):
    return sha256(data).hexdigest()


def mappings(image,target):
    views=[]
    if target=='windows-x64':
        pe=struct.unpack_from('<I',image,60)[0]
        assert image[:2]==b'MZ' and image[pe:pe+6]==b'PE\0\0d\x86'
        count=struct.unpack_from('<H',image,pe+6)[0]
        opt=struct.unpack_from('<H',image,pe+20)[0]
        assert struct.unpack_from('<H',image,pe+24)[0]==0x20b
        for k in range(count):
            name,virtual,va,size,off,_,_,_,_,flags=struct.unpack_from('<8sIIIIIIHHI',image,pe+24+opt+40*k)
            size=min(virtual or size,size)
            if size:
                views.append((name.rstrip(b'\0').decode(),off,va,size,bool(flags & 0x20000000)))
    else:
        h=struct.unpack_from('<16sHHIQQQIHHHHHH',image)
        assert image[:7]==b'\x7fELF\x02\x01\x01' and h[2]==62 and h[9]>=56
        for k in range(h[10]):
            tag,flags,off,va,_,size,mem,_=struct.unpack_from('<IIQQQQQQ',image,h[5]+h[9]*k)
            if tag==1 and size:
                assert size<=mem
                if off==0 and flags & 1:
                    # The compact GIR image maps its ELF/PHDR table RX.
                    # Never classify those bytes as emitted instructions.
                    # Do not hide nonzero bytes before the entry point.
                    header=max(h[8],h[5]+h[9]*h[10])
                    entry=h[4]-va
                    assert h[8]>=64 and h[5]>=h[8] and header<=entry<size and h[6]==0
                    skip=entry if not any(image[header:entry]) else header
                    off,va,size=off+skip,va+skip,size-skip
                views.append((f'PT_LOAD[{k}]',off,va,size,bool(flags & 1)))
    assert any(v[-1] for v in views)
    for i,(_,off,va,size,_) in enumerate(views):
        assert off+size<=len(image)
        for _,other,address,n,_ in views[:i]:
            assert off+size<=other or other+n<=off
            assert va+size<=address or address+n<=va
    return views


def resolve(views,address,size,executable):
    return next((off+address-va for _,off,va,n,rx in views
                 if rx==executable and va<=address and address+size<=va+n),None)


def decode(body):
    """Walk instruction boundaries. Never grep raw opcodes inside immediates."""
    p=0
    while p<len(body):
        start=p
        rex=0
        if 0x40<=body[p]<=0x4f:
            rex=body[p]
            p+=1
        op=body[p]
        p+=1
        kind=None
        if op in (0xe8,0xe9):
            kind='call' if op==0xe8 else 'jmp'
        elif op==0x0f and 0x80<=body[p]<=0x8f:
            kind='jcc'
            p+=1
        elif 0xb8<=op<=0xbf:
            p+=8 if rex & 8 else 4
        elif op==0x8d and (body[p] & 0xc7)==5 and rex & 8:
            p+=1
            kind='rip-lea'
        elif op in (0x01,0x31,0x39,0x83,0x85,0x89,0x0f):
            if op==0x0f:
                assert body[p]==0xb6 or 0x90<=body[p]<=0x9f,(p,body.hex())
                p+=1
            assert body[p]>>6==3,(p,body.hex())
            p+=1+int(op==0x83)
        else:
            raise AssertionError(('unrecognized instruction',start,body[start:start+10].hex()))
        if kind:
            p+=4
        assert p<=len(body)
        yield start,p,kind


def verify(image,views,bounds,stem):
    left,right=bounds['start'],bounds['end']
    view=[(off,va) for _,off,va,size,rx in views if rx and off<=left<right<=off+size]
    assert len(view)==1,(bounds,views)
    (off,va),=view
    base=left-off+va
    body=image[left:right]
    decoded=list(decode(body))
    sites={base+p for p,_,_ in decoded}|{base+len(body)}
    refs=[]
    strings=[]
    for p,end,kind in decoded:
        if not kind:
            continue
        field=body[end-4:end]
        delta=int.from_bytes(field,'little',signed=True)
        target=base+end+delta
        assert relative32(base+p,end-p,target)['littleEndian']==field.hex()
        loc=resolve(views,target,1,kind!='rip-lea')
        assert loc is not None,(p,kind,target)
        if kind in ('jmp','jcc'):
            assert target in sites,(p,target,sites)
        elif kind=='rip-lea':
            n,c=struct.unpack_from('<II',image,loc)
            assert resolve(views,target,8+n+4*c,False)==loc,(p,n,c)
            text=image[loc+8:loc+8+n].decode('utf8')
            assert len(text)==c
            scalars=struct.unpack_from('<'+'I'*c,image,loc+8+n)
            assert scalars==tuple(map(ord,text))
            strings.append(text)
        refs.append(dict(at=p,kind=kind,field=field.hex(),delta=delta,
                         fileTarget=loc,address=target))
    kinds={x['kind'] for x in refs}
    if stem=='data':
        assert set(strings)=={'결 🌱','ASCII message'} and {'jcc','call','rip-lea'}<=kinds
    elif stem=='flow':
        assert {'jcc','jmp'}<=kinds and any(r['delta']<0 for r in refs)
    return dict(**bounds,sha256=digest(body),hex=body.hex(),references=refs,strings=strings)


def mutation_controls(image,views,bounds,stem):
    # Deliberately retarget the first Jcc into the middle of itself, or
    # shift a string pointer by one byte. Never run a corrupted executable.
    left=bounds['start']
    body=image[left:bounds['end']]
    wanted='jcc' if stem=='flow' else 'rip-lea'
    p,end,kind=next(row for row in decode(body) if row[2]==wanted)
    wrong=p+1-end if kind=='jcc' else 1+int.from_bytes(body[end-4:end],'little',signed=True)
    corrupted=image[:left+end-4]+struct.pack('<i',wrong)+image[left+end:]
    assert corrupted!=image
    try:
        verify(corrupted,views,bounds,stem)
    except (AssertionError,ValueError,struct.error):
        return dict(at=p,kind=kind,detected=True)
    raise AssertionError('decoder accepted a corrupted target')


def first_diff(a,b):
    if a==b:
        return None
    i=next((i for i,(x,y) in enumerate(zip(a,b)) if x!=y),min(len(a),len(b)))
    return dict(at=i,before=a[i:i+16].hex(),after=b[i:i+16].hex(),sizes=[len(a),len(b)])


def compare(before,after):
    def code(group):
        return tuple(group['bytes'][off:off+n] for _,off,_,n,rx in group['views'] if rx)
    a,b=code(before),code(after)
    changes=[]
    for i in range(max(len(a),len(b))):
        diff=first_diff(a[i] if i<len(a) else b'',b[i] if i<len(b) else b'')
        if diff:
            changes.append(dict(mapping=i,**diff))
    return dict(fullImage=first_diff(before['bytes'],after['bytes']),
                executable=changes,body=first_diff(before.get('main',b''),after.get('main',b'')))


def comparison_controls(image,views,target):
    """In-memory mutations distinguish header-only from executable changes."""
    field=int.from_bytes(image[60:64],'little')+8 if target=='windows-x64' else 48
    rx=next(v[1] for v in views if v[-1])
    def flip(i):
        raw=image[:i]+bytes([image[i]^1])+image[i+1:]
        return compare(dict(bytes=image,views=views),dict(bytes=raw,views=mappings(raw,target)))
    metadata=flip(field)
    code=flip(rx)
    assert metadata['fullImage'] and not metadata['executable']
    assert code['fullImage'] and code['executable']
    return dict(metadataOnlyDetected=True,codeChangeDetected=True,headerOffset=field,codeOffset=rx)


def flow_value(n):
    return sum(9 if i==3 else i for i in range(1,min(n,6)+1) if i!=2)


class Machine(Suite):
    def prepare(self,stem):
        if stem in ('flow','data'):
            name=stem+'.gy'
            write(self.path/name,FLOW if stem=='flow' else DATA)
            return name
        name='sum.gir'
        write(self.path/name,(self.native/'examples/ir-sum.gir').read_bytes())
        if stem=='packed':
            self.cli('ir-pack',name,'-o','sum.gib')
            name='sum.gib'
        return name

    def evaluate(self,name,stem):
        if stem=='data':
            for n in (LO,0,1,HI):
                p,row=self.run(self.path/name,n)
                row['expected']='결 🌱' if n==0 else 'ASCII message'
                row['actual']=p.stdout.decode().splitlines()
                assert p.returncode==0 and not p.stderr and row['actual']==[row['expected']],row
        elif stem=='flow':
            for n in (LO,-1,0,1,2,3,5,6,7,8,HI):
                self.program(name,[n],[flow_value(n)])
        else:
            for n in (0,1,2,91,257,1000):
                self.program(name,[n],[n*(n-1)//2])

    def capture(self,stem,target):
        source=self.prepare(stem)
        self.cli('check',source,'--json','--target',target)
        inspected=self.cli('inspect',source,'--symbols','--target',target)
        name=stem+('.exe' if target=='windows-x64' else '.elf')
        self.cli('build',source,'-o',name,'--target',target)
        image=(self.path/name).read_bytes()
        assert len(image)>0
        views=mappings(image,target)
        key=stem+'-'+target
        entry=self.log['groups'][key]
        entry.update(sourceSha256=digest((self.path/source).read_bytes()),
                     imageSha256=digest(image),ran=(target==NATIVE),rx=[])
        for label,off,va,n,rx in views:
            if rx:
                entry['rx'].append(dict(name=label,fileOffset=off,va=va,size=n,sha256=digest(image[off:off+n])))
        obj={'views':views,'bytes':image}
        self.artifacts[key]=obj
        entry['comparisonControls']=comparison_controls(image,views,target)
        if target==NATIVE:
            self.evaluate(name,stem)
        if source.endswith('.gy'):
            main,=[fn for fn in inspected['functions'] if fn['name']=='main']
            bounds=main['machine']['body']
            obj['main']=image[bounds['start']:bounds['end']]
            entry['main']=verify(image,views,bounds,stem)
            entry['negativeControl']=mutation_controls(image,views,bounds,stem)
        if stem=='packed':
            delta=compare(self.artifacts['sum-'+target],obj)
            entry['textVsBinary']=delta
            assert not delta['executable'],delta

    def test(self):
        self_check()
        self.artifacts={}
        for target in (NATIVE,OTHER):
            for stem in ('flow','data','sum','packed'):
                self.group(stem+'-'+target,self.capture,stem,target)
        self.log.update(ok=all(v['ok'] for v in self.log['groups'].values()),complete=True)
        assert digest(self.cc.read_bytes())==self.log['compiler']
        self.save()
        return self.log['ok']


def main(opts):
    assert digest(opts.p37.read_bytes())==opts.p37_sha256.lower(),'wrong P37 compiler'
    if opts.candidate:
        assert digest(opts.candidate.read_bytes())!=opts.p37_sha256.lower(),'candidate equals baseline'
    result=dict(complete=False,ok=False,baselineOnly=opts.baseline_only,comparisons={})
    runs=[]
    for name,cc in (('p37',opts.p37),('candidate',opts.candidate)):
        if not cc:
            continue
        run=Machine(argparse.Namespace(compiler=cc,native=opts.native,out=opts.out/name,pages=False))
        run.test()
        runs.append(run)
        result[name]=dict(compiler=run.log['compiler'],ok=run.log['ok'])
    same=True
    if opts.candidate:
        old,new=runs
        for key in old.log['groups']:
            if not all(key in x.artifacts for x in runs):
                result['comparisons'][key]={'unavailable':True}
                same=False
                continue
            delta=compare(old.artifacts[key],new.artifacts[key])
            delta['sourceEqual']=old.log['groups'][key]['sourceSha256']==new.log['groups'][key]['sourceSha256']
            result['comparisons'][key]=delta
            if delta['executable'] or delta['body'] is not None or not delta['sourceEqual']:
                same=False
        result['sameMachineBytes']=same
    result.update(complete=True,ok=all(x.log['ok'] for x in runs) and same)
    write(opts.out/'comparison.json',json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k!='comparisons'}))
    return int(not result['ok'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native',type=Path,default=Path.cwd())
    parser.add_argument('--p37',type=Path,required=True)
    parser.add_argument('--p37-sha256',required=True)
    parser.add_argument('--out',type=Path,required=True)
    selection=parser.add_mutually_exclusive_group(required=True)
    selection.add_argument('--candidate',type=Path)
    selection.add_argument('--baseline-only',action='store_true')
    opts=parser.parse_args()
    if not __debug__ or opts.out.exists():
        parser.error('enable Python assertions and choose a fresh output directory')
    raise SystemExit(main(opts))
