"""Public front end and GIR1/GIB1 boundary fixtures. Run from native/.

Use --compiler PATH --out NEW. The host compiler and its generated apps run
serially. No huge allocation is attempted. --pages adds one physical line
table transition and a token-bank transition in ordinary source input.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from front64_oracle import LO, HI, UHI, word, vicinity, access, self_check

WIN = sys.platform=='win32'
SUFFIX = '.exe' if WIN else '.elf'
NATIVE = 'windows-x64' if WIN else 'linux-x64'
OTHER = 'linux-x64' if WIN else 'windows-x64'
POINTS = [LO,LO+1,*vicinity(-(1<<32),-(1<<31),0,1<<31,1<<32),HI-1,HI]
# Public GIR1 format, docs/target-v1.md. An independent binary producer
# keeps both pack and dump from passing by sharing the same truncation.
TAG = dict(i64=1, ptr=4, imm=1, add=4, xor=11, alloc=27, ld=28, st=29,
           call=30, ret=33, fn=36, bb=37, end=38, at=39, free=41)
ALLOC = (2**31+1,2**32,HI)
STORE = (2**32+1,2**32+3,HI)
LOAD = (HI-1000,HI-7,HI)


def encode(records, *, linked=False):
    text=''.join(' '.join(v.decode('ascii') if isinstance(v,bytes) else str(v) for v in row)+'\n' for row in records).encode()
    payload=bytearray()
    for row in records:
        for value in row:
            if isinstance(value,bytes):
                payload.extend(struct.pack('<q',-len(value))+value)
            else:
                payload.extend(struct.pack('<q',TAG[value] if isinstance(value,str) else value))
    return (text if linked else b'gir1\n'+text), bytes(payload)


def interval(data, token):
    start=data.index(token)
    return dict(start=start,end=start+len(token))


def check_span(diagnostic, source, token):
    span=interval(source,token)
    start=span['start']
    raw=source[:start].removeprefix(b'\xef\xbb\xbf')
    lines=re.split(rb'\r\n|\n|\r',raw)
    assert diagnostic['span']==span and diagnostic['offset']==start, (diagnostic,span)
    assert (diagnostic['line'],diagnostic['column'])==(len(lines),len(lines[-1])+1), diagnostic


def write(path,data):
    with path.open('xb') as out:
        out.write(data if isinstance(data,bytes) else data.encode())
    return path


class Suite:
    def __init__(self,args):
        self.cc=args.compiler.resolve()
        self.native=args.native.resolve()
        self.out=args.out.resolve()
        self.out.mkdir(parents=True)
        self.log=dict(host=NATIVE,compiler=sha256(self.cc.read_bytes()).hexdigest(),
                      pages=args.pages,groups={},complete=False,ok=False)

    def group(self,name,f,*args):
        self.path=self.out/name
        self.path.mkdir()
        self.rows=[]
        entry={'commands':self.rows,'ok':False}
        self.log['groups'][name]=entry
        try:
            f(*args)
            entry['ok']=True
        except (AssertionError,ValueError,KeyError,IndexError,OSError,subprocess.TimeoutExpired) as exc:
            entry['error']=str(exc)[:1100] or repr(exc)
        print(name,'ok' if entry['ok'] else entry['error'],flush=True)
        self.save()

    def save(self):
        (self.out/'report.json').write_bytes((json.dumps(self.log,indent=2)+'\n').encode())

    def run(self,program,*arguments):
        command=[str(program),*map(str,arguments)]
        p=subprocess.run(command,cwd=self.path,input=b'',capture_output=True,timeout=90)
        row=dict(command=[Path(program).name,*command[1:]],exit=p.returncode)
        self.rows.append(row)
        if p.stderr:
            row['stderr']=p.stderr.decode('utf8','replace')[:700]
        return p,row

    def cli(self,*args,errors=()):
        p,row=self.run(self.cc,*args)
        if '-o' in args:
            dest=self.path/args[args.index('-o')+1]
            row['written']=dest.exists()
            if dest.is_file():
                row['sha256']=sha256(dest.read_bytes()).hexdigest()
        result=json.loads(p.stdout)
        row['status']=result
        if '-o' in args:
            assert row['written']==(not errors),row
        assert not p.stderr and p.returncode==int(bool(errors)),row
        assert result['ok'] is (not errors), row
        if errors:
            assert result['code'] in errors,row
        return result

    def program(self,exe,args,values=None,trap=None):
        p,row=self.run(self.path/exe,*args)
        if trap is not None:
            row['expectedTrap']=trap
            assert p.returncode==2 and not p.stdout and p.stderr.startswith((trap+' ').encode()),row
        else:
            row['expected']=values
            row['actual']=list(map(int,p.stdout.splitlines()))
            assert p.returncode==0 and not p.stderr and row['actual']==values,row

    def reject(self,name,data,codes,actions):
        write(self.path/name,data)
        for verb in actions:
            if verb=='check':
                args=[name,'--json']
            elif verb=='inspect':
                args=[name,'--symbols']
            else:
                suffix=SUFFIX if verb=='build' else '.out'
                args=[name,'-o',name+'-'+verb+suffix]
            yield self.cli(verb,*args,errors=codes)

    def arithmetic(self):
        # A second route to the boundary words through constants and folds.
        literals=[str(x) for x in POINTS]+[hex(x) for x in POINTS]
        source='fn main(a:i64,b:i64)->unit{\n'
        source+=''.join(f'print({v});\n' for v in literals)
        source+='print(a+b); print(a-b); print(a*b); print(a^b); print(a<<b); print(a>>b); print(a>>>b); }\n'
        write(self.path/'arith.gy',source)
        self.cli('check','arith.gy','--json')
        exe='arith'+SUFFIX
        self.cli('build','arith.gy','-o',exe)
        for a,b in [(x,POINTS[(5*i+1)%len(POINTS)]) for i,x in enumerate(POINTS)]+[
                (HI,1),(LO,-1),(LO,1),(1<<32,1<<32),(HI,HI),(LO,LO)]:
            shift=b & 63
            values=[word(a+b),word(a-b),word(a*b),word(a^b),
                    word(a<<shift),a>>shift,word((a & UHI)>>shift)]
            self.program(exe,[a,b],POINTS*2+values)

    def literals(self):
        for i,x in enumerate((HI+1,LO-1,UHI,UHI+1,-(UHI+1),10**48)):
            for fmt in (str,hex):
                value=fmt(x)
                src=('\ufeff// 결 🌱\r\nfn main()->i64{return '+value+';}').encode()
                name=f'{fmt.__name__}{i}.gy'
                for status in self.reject(name,src,('S104',),('check','inspect','build')):
                    check_span(status,src,value.lstrip('-').encode())

    def utf8(self):
        # Put a four-byte scalar, an invalid byte or a bad escape at a
        # precise physical offset. Compare normal and recovery diagnostics.
        prefix='\ufeff// 한글 🧭\r\nfn main()->i64{'.encode()
        cases=[(b'return ','🌱'.encode(),b';}',b'9','S101'),
               (b'return ',b'\xff',b';}',b'9','S105'),
               (b'let msg="','\\결'.encode(),b'";return 9;}','결'.encode(),'S107')]
        for left,token,right,replacement,code in cases:
            for start in (*vicinity(1<<16),(1<<20)-1):
                before=prefix+b' '*(start-len(prefix)-len(left))+left
                assert len(before)==start
                src=before+token+right
                stem=code+'-'+str(start)
                name=stem+'.gy'
                diagnostics=list(self.reject(name,src,(code,),('check','inspect','build')))
                for info in diagnostics:
                    check_span(info,src,token)
                p,row=self.run(self.cc,'check',name,'--json','--fix-suggestions')
                recovered=json.loads(p.stdout)
                row['status']=recovered
                assert p.returncode==1 and not p.stderr and not recovered['ok'],row
                info=recovered['diagnostics'][0]
                assert info['code']==code,info
                check_span(info,src,token)
                fixed=stem+'-fixed.gy'
                write(self.path/fixed,before+replacement+right)
                self.cli('check',fixed,'--json')
                self.cli('build',fixed,'-o',stem+SUFFIX)
                self.program(stem+SUFFIX,[],[9])

    def contexts(self,pages):
        first=b'fn pair(a:i64,b:bool)->i64{if b{return a;}return 0;}\r\n'
        if pages:
            # Cross the token bank independently of the P37 function cap.
            for block in range(16):
                first+=f'fn pad{block}()->unit{{\n'.encode()+b'_=0;\n'*4097+b'}\n'
        write(self.path/'pair.gy',first)
        prefix='\ufeff// 결 🌱\r\n'.encode()
        line='fn main()->i64{let s="가🌱";return pair(9,'.encode()
        specs=[(2,49),*( (3,x) for x in vicinity(65536,100000) )] if not pages else [(1048579,71)]
        for index,(no,col) in enumerate(specs):
            src=prefix+b'\n'*(no-2)+line+b' '*(col-1-len(line))+b'222);}\r\n'
            name=f'bad-{index}.gy'
            write(self.path/name,src)
            a=self.cli('check-many','pair.gy',name,'--json',errors=('S305',))
            b=self.cli('build-many','-o',name+SUFFIX,'pair.gy',name,errors=('S305',))
            assert a==b and a['fileIndex']==2 and a['argIndex']==2 and a['symbol']=='pair',a
            check_span(a,src,b'222')
            assert (a['line'],a['column'])==(no,col)
        write(self.path/'fixed.gy',src.replace(b'222',b'true'))
        self.cli('check-many','pair.gy','fixed.gy','--json')
        self.cli('build-many','-o','normal'+SUFFIX,'pair.gy','fixed.gy')
        self.program('normal'+SUFFIX,[],[9])

    def roundtrip(self,stem,source,binary=None,canonical=None):
        # Use both the user's text path and a separately encoded binary file.
        text=stem+'.gir'
        write(self.path/text,source)
        packed=stem+'.gib'
        self.cli('ir-pack',text,'-o',packed)
        if binary is not None:
            produced=(self.path/packed).read_bytes()
            assert produced==binary,(stem,sha256(produced).hexdigest(),sha256(binary).hexdigest())
            packed=stem+'-ref.gib'
            write(self.path/packed,binary)
        self.cli('ir-dump',packed,'-o',stem+'.dump')
        assert (self.path/(stem+'.dump')).read_bytes()==(canonical if canonical is not None else source),stem
        reports=[]
        for file in (text,packed):
            self.cli('check',file,'--json')
            reports.append(self.cli('inspect',file,'--symbols'))
        assert reports[0]==reports[1],reports
        for target in (NATIVE,OTHER):
            paths=[]
            for filename in (text,packed):
                name=filename+('.exe' if target=='windows-x64' else '.elf')
                self.cli('build',filename,'-o',name,'--target',target)
                paths.append(self.path/name)
            image=paths[0].read_bytes()
            assert image.startswith(b'MZ' if target=='windows-x64' else b'\x7fELF')
            assert image==paths[1].read_bytes(),paths
        return [text+SUFFIX,packed+SUFFIX]

    def regions(self,load):
        records=[('fn',0,'i64'),('bb',0,2,1,'i64',2,'i64'),('at',*ALLOC),('alloc','ptr',3,1)]
        if not load:
            records.extend([('at',*STORE),('st','i64',3,2,1)])
        records.extend([('at',*LOAD),('ld','i64',4,3,2),('free','ptr',3),('ret','i64',4),('end',)])
        text,payload=encode(records)
        programs=self.roundtrip('access',text,b'GIB1'+payload)
        # Large offsets into small live allocations, never a huge physical reserve.
        pairs=[(16,x) for x in [*POINTS,7,8,9,16,2**32+5]]
        pairs+=[(n,0) for n in (LO,-2**32,-1,0,7,8)]+[(9,1),(9,2)]
        for size,offset in pairs:
            valid=access(size,offset,8)
            file,start,end=ALLOC if size<0 else (LOAD if load else STORE)
            trap=None if valid else f'R007 {file+1000}:{start}:{end}'
            for exe in programs:
                self.program(exe,[size,offset],[0 if load else size],trap)

    def immediate(self):
        # Keep the low 32 bits constant while changing only the high word.
        for i,x in enumerate([LO,LO+1,-(1<<32)+1,1,2**31,2**32+1,HI]):
            records=[('fn',0,'i64'),('bb',0,0),('imm','i64',1,x),('ret','i64',1),('end',)]
            text,payload=encode(records)
            for exe in self.roundtrip('exact'+str(i),text,b'GIB1'+payload):
                self.program(exe,[],[x])

    def live(self):
        # Keep a set of nonconstant values live before reducing them in order.
        # Constants cover both high words. Inputs vary independently.
        count=149
        records=[('fn',0,'i64'),('bb',0,1,1,'i64')]
        values=[]
        for i in range(count):
            value=word((i+1)*(2**32+1) ^ (1<<63 if i%3 else 0))
            values.append(value)
            records.extend([('imm','i64',2*i+2,value),('xor','i64',2*i+3,1,2*i+2)])
        last=3
        for i in range(1,count):
            dest=2*count+1+i
            records.append(('add','i64',dest,last,2*i+3))
            last=dest
        text,raw=encode(records+[('ret','i64',last),('end',)])
        for exe in self.roundtrip('live',text,b'GIB1'+raw):
            for value in (LO,-(1<<32),-1,0,1,1<<32,HI):
                self.program(exe,[value],[word(sum(x^value for x in values))])

    def corrupt(self):
        records=[('fn',0,'i64'),('bb',0,2,1,'i64',2,'i64'),('at',*ALLOC),
                 ('alloc','ptr',3,1),('at',*STORE),('st','i64',3,2,1),
                 ('ld','i64',4,3,2),('free','ptr',3),('ret','i64',4),('end',)]
        _,payload=encode(records)
        wordlist=list(struct.unpack('<'+'q'*(len(payload)//8),payload))
        # Independent selectors use (record index, field) in the table above.
        corruptions=[
            ('op',0,0,36+(1<<32),'S343'),('function',0,1,1<<32,'S343'),
            ('type',0,2,1+(1<<32),'S343'),('block',1,1,1<<31,'S343'),
            ('value',1,3,(1<<32)+1,'S343'),('negative-id',1,3,LO,'S343'),
            ('zero-file',2,1,0,'S342'),('tag-overflow',2,1,HI-999,'S342'),
            ('negative-start',2,2,-1,'S343'),('empty',2,3,ALLOC[1],'S342'),
            ('reversed',2,3,ALLOC[1]-1,'S342'),('negative-end',2,3,LO,'S343'),
            ('store-off',5,3,(1<<32)+2,'S343'),('stale-operand',6,4,HI,'S343')]
        for i,count in enumerate([LO,-1,*vicinity(1<<31,1<<32),HI]):
            corruptions.append(('count'+str(i),1,2,count,'S343'))
        for name,row,field,value,code in corruptions:
            pos=sum(len(r) for r in records[:row])+field
            words=wordlist.copy()
            assert words[pos]!=value
            words[pos]=value
            bad=b'GIB1'+struct.pack('<'+'q'*len(words),*words)
            mutated=list(records)
            changed=list(records[row])
            changed[field]=value
            mutated[row]=tuple(changed)
            # A decimal number in a symbolic token position would be a
            # different grammar error, so mutate only binary tags there.
            cases=[('.gib',bad,'ir-dump')]
            if isinstance(records[row][field],int):
                cases.append(('.gir',encode(mutated)[0],'ir-pack'))
            for suffix,data,convert in cases:
                diagnostics=list(self.reject(name+suffix,data,(code,),('check',convert,'build')))
                assert diagnostics[0]==diagnostics[1]==diagnostics[2],diagnostics
                if name=='store-off':
                    assert diagnostics[0]['origin']==dict(zip(('file','start','end'),STORE))
        for i,raw in enumerate((payload[:-1],payload+b'\0',payload[:-8])):
            list(self.reject(f'length{i}.gib',b'GIB1'+raw,('S343',),('check','ir-dump','build')))
        for i,number in enumerate((HI+1,LO-1,UHI,UHI+1)):
            bad=f'gir1\nfn 0 i64\nbb 0 0\nimm i64 1 {number}\nret i64 1\nend\n'
            list(self.reject(f'range{i}.gir',bad,('S343',),('check','ir-pack','build')))

    def linked(self):
        # The LINK lengths are two independent u32 fields in the published
        # file format. A negative i64 length introduces the unpadded name.
        records=[('fn',0,'i64'),('bb',0,1,1,'i64'),('call','i64',2,b'step',1,1),
                 ('ret','i64',2),('end',)]
        text,body=encode(records,linked=True)
        decl=('// 결 🌱\n@machine_contract {target:x86_64 max_bytes:32}\n'
              'fn step(v:i64)->i64{return v+1;}\n').encode()
        canonical=f'gir1\nlink {len(text)}\n'.encode()+text+decl
        binary=b'GIB1LINK'+struct.pack('<II',len(body),len(decl))+body+decl
        for exe in self.roundtrip('link',canonical.replace(b'\n',b'\r\n'),binary,canonical):
            for value in (LO,-1,1<<31,1<<32,HI):
                self.program(exe,[value],[word(value+1)])
        for verb in ('object','header','proof'):
            for file in ('link.gir','link-ref.gib'):
                self.cli(verb,file,'-o',file+'.'+verb)
            assert (self.path/('link.gir.'+verb)).read_bytes()==(self.path/('link-ref.gib.'+verb)).read_bytes()
        n,k=len(body),len(decl)
        for i,(left,right) in enumerate([(0,k),(n,0),(1<<31,k),(n,1<<31),
                                          (2**32-1,k),(n,2**32-1),(n+1,k-1),(n-1,k+1)]):
            bad=b'GIB1LINK'+struct.pack('<II',left,right)+body+decl
            # Moving a boundary into a lexical token may invalidate that
            # token first. A shape error must fail at the length header.
            codes=('S101','S343') if left+right==n+k else ('S343',)
            info=list(self.reject(f'length{i}.gib',bad,codes,('check','ir-dump','build')))
            assert info[0]==info[1]==info[2]
            if left+right!=n+k:
                assert info[0]['offset']==8
        pos=binary.index(b'step')-8
        assert struct.unpack_from('<q',binary,pos)==(-4,)
        for i,value in enumerate((LO,-(1<<32)-4,HI)):
            bad=binary[:pos]+struct.pack('<q',value)+binary[pos+8:]
            list(self.reject(f'name{i}.gib',bad,('S343',),('check','ir-dump','build')))

    def frontend(self):
        (self.path/'src').mkdir()
        (self.path/'build').mkdir()
        translator=self.path/('frontend'+SUFFIX)
        self.cli('build',str(self.native/'examples/frontend.gy'),'-o',translator.name)
        prefix='// 첫 줄 🧭\r\n// 한글 🌱\r\nfn main(x){return '
        def translate(key,expr,ok=True):
            source=write(self.path/'src'/(key+'.lang'),prefix+expr+';}')
            dest=self.path/'build'/(key+'.gir')
            p,row=self.run(translator,'src/'+source.name,'build/'+dest.name)
            row['written']=dest.exists()
            assert row['written']==ok and p.returncode==(0 if ok else 2) and not p.stdout,row
            if not ok:
                span=interval(source.read_bytes(),expr.lstrip('-').encode())
                assert p.stderr.strip()==f"[{span['start']},{span['end']}) integer overflow".encode(),row
                return
            assert not p.stderr
            raw=dest.read_bytes()
            spans=[(int(a),int(b)) for a,b in re.findall(rb'^at 1 (\d+) (\d+)$',raw,re.M)]
            data=source.read_bytes()
            assert spans and all(0<=a<b<=len(data) for a,b in spans)
            return data,spans,self.roundtrip(key,raw)
        for i,x in enumerate((HI+1,LO-1,UHI)):
            translate(f'overflow{i}',str(x),False)
        data,spans,programs=translate('divide','4294967297 / x')
        start=data.rindex(b'/')
        assert (start,start+1) in spans
        for app in programs:
            self.program(app,[0],trap=f'R001 1001:{start}:{start+1}')
            self.program(app,[1],[4294967297])
        _,_,programs=translate('range','-9223372036854775808 - x')
        for app in programs:
            for x in (LO,1<<31,1<<32,HI):
                self.program(app,[x],[word(LO-x)])

    def origins(self):
        # Generated-unit original coordinates are independent of the small
        # physical byte interval in the translated body, including BOM/CRLF.
        body='// 설명 🧭\r\nfn main()->i64 { return false; }\r\n'.encode()
        start=body.index(b'false')
        for i,(file,left,right) in enumerate(((1<<31,(1<<31)-1,1<<31),
                                            ((1<<32)+1,1<<32,(1<<32)+1),
                                            (HI-1000,HI-1,HI))):
            header=f'\ufeff//%gy1 1\r\n//% {start} {start+5} {file} {left} {right}\r\n'.encode()
            raw=header+body
            for diag in self.reject(f'origin{i}.gy',raw,('S305',),('check','inspect','build')):
                check_span(diag,raw,b'false')
                assert diag['origin']==dict(file=file,start=left,end=right),diag
        for i,(file,left,right) in enumerate(((HI-999,1,2),(1,HI,HI),(1,0,HI+1),
                                              (1,1<<32,0),(0,0,1))):
            raw=f'//%gy1 1\n//% {start} {start+5} {file} {left} {right}\n'.encode()+body
            list(self.reject(f'badmap{i}.gy',raw,('S342',),('check','build')))

    def test(self):
        self_check()
        for method in (self.utf8,self.arithmetic,self.literals,self.origins,self.frontend,
                       self.immediate,self.live,self.corrupt,self.linked):
            self.group(method.__name__,method)
        self.group('contexts',self.contexts,False)
        self.group('load',self.regions,True)
        self.group('store',self.regions,False)
        if self.log['pages']:
            self.group('pages',self.contexts,True)
        errors=[k for k,v in self.log['groups'].items() if not v['ok']]
        assert sha256(self.cc.read_bytes()).hexdigest()==self.log['compiler']
        self.log.update(ok=not errors,complete=True,failures=errors)
        self.save()
        print(json.dumps(dict(ok=not errors,failures=errors)))
        return int(bool(errors))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native',type=Path,default=Path.cwd())
    parser.add_argument('--compiler',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--pages',action='store_true')
    opts=parser.parse_args()
    if not __debug__ or opts.out.exists():
        parser.error('enable Python assertions and choose a fresh output directory')
    raise SystemExit(Suite(opts).test())
