"""Run unmodified compiler routine bodies with a sparse test-only host.

Run from native/ and pass a compiler, source root and fresh output directory.
The adapter supports P37 and the reviewed separate location, argument,
jump and spill fields of the P38 work in progress. If those interfaces
change, update the adapter explicitly. The public CLI suite has no such
dependency. A mismatching result exits one, including on the baseline.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from threading import Timer

sys.path.insert(0, str(Path(__file__).resolve().parent))
from front64_oracle import HI, LO, UHI, extent, expected_spill, vicinity

MODULES = {
    'arena': ('region_row','paged_row'),
    'allocator': ('spill_cell','alloc_spill'),
    'source': ('file_cell','source_index','local_offset','locate','local_location',
               'line_cell','token_cell','auxiliary','here','signature','pos','token_end'),
    'diagnostics': ('result_error',),
    'lex': (),
    'control': ('loop_jump','patch_list'),
}

# Only the host, irrelevant effects of a branch emission, and final error
# delivery are supplied by the test. Reads and writes include their actual
# logical addresses. Never synthesize a result for a routine under test.
DRIVER = r"""
fn read_cell()->i64 {
    let line=read_line();
    var i=0; var n=0; var neg=false;
    if codepoint_at(line,0)==45 {neg=true; i=1;}
    while i<codepoint_count(line) {
        let c=codepoint_at(line,i);
        if c<48 || c>57 {break;}
        n=10*n-(c-48);
        i=i+1;
    }
    if neg {return n;} return -n;
}
fn get(idx:i64)->i64 {print(1);print(idx);return read_cell();}
fn put(idx:i64,v:i64)->i64 {print(2);print(idx);print(v);return v;}
fn fix(site:i64,dest:i64)->i64 {print(3);print(site);print(dest);return 0;}
fn x64_patch(site:i64,dest:i64)->i64 {return fix(site,dest);}
fn x64_branch(cond:i64)->i64 {print(4);return read_cell();}
fn peek(idx:i64)->i64 {print(5);print(idx);return -1;}
fn fail_at(code:i64,at:i64)->i64 {return -code;}
fn ir_emit(ins:IRInst,first:i64,site:i64)->i64 {return 0;}
fn life_leave(depth:i64)->i64 {return 0;}
fn record_error(name:i64,i:i64)->i64 {
    return result_error(305,1,2,2,1,CONTEXT_EXPRESSION);
}
fn main(op:i64,a:i64,b:i64,c:i64)->unit {
    let d=read_cell(); let e=read_cell();
    var result=0;
    if op==1 {result=alloc_spill(a,b,LiveSpan(c,d,0,0));}
    if op==2 {result=region_row(Region(a,b,c),d);}
    if op==3 {result=paged_row(Region(a,b,c),d,e);}
    if op==4 {result=local_location(a);}
    if op==5 {result=loop_jump(a);}
    if op==6 {result=patch_list(a,b);}
    if op==7 {result=record_error(a,b);}
    if op==8 {result=token_cell(a);}
    if op==9 {result=line_cell(a);}
    if op==10 {result=diagnostic_status(a,b);}
    if op==11 {result=get(a);}
    if op==12 {result=spill_cell(a);}
    print(9);print(result);
}
"""


def declaration(text, name, kind='fn'):
    start = re.search(r'^'+kind+' '+name+r'\b', text, re.M)
    if not start:
        raise RuntimeError(f'{name}: adapt the unit-test boundary to the new interface')
    first = text.index('{', start.start())
    depth = 0
    for i in range(first,len(text)):
        depth += (text[i]=='{')-(text[i]=='}')
        if not depth:
            return text[start.start():i+1]
    raise ValueError(name)


def harness(root):
    sources = {k:(root/'src'/(k+'.gy')).read_bytes().decode('utf8')
               for k in [*MODULES,'ir','expression','word_x64','loop_ir']}
    extracts = {name:declaration(sources[k],name)
                for k,names in MODULES.items() for name in names}
    for file, names in [('arena',('arena_fits','direct_region','continuation')),
                        ('control',('jump_link',)),
                        ('allocator',('spill_before','spill_store'))]:
        for symbol in names:
            if re.search(r'^fn '+symbol+r'\b',sources[file],re.M):
                extracts[symbol]=declaration(sources[file],symbol)
    for k,name in [('arena','Region'),('allocator','LiveSpan'),('ir','IRInst')]:
        extracts[name]=declaration(sources[k],name,'struct')
    call=declaration(sources['expression'],'builtin_operands')
    context=re.search(r'\bchecked_(?:argument|operand)\(ty,level\+i\+1,(.+)\);',call)
    if not context:
        raise RuntimeError('Review diagnostic-context interface before adapting the probe')
    extracts['operandExpression']=context[1]
    driver=DRIVER.replace('CONTEXT_EXPRESSION',context[1])
    if '->SourceLocation' in extracts['local_location'].replace(' ',''):
        extracts['SourceLocation']=declaration(sources['source'],'SourceLocation','struct')
        extracts['diagnostic_coordinates']=declaration(sources['source'],'diagnostic_coordinates')
        driver=driver.replace('result=local_location(a);','result=diagnostic_coordinates(a);')
    status=[text for text in sources.values() if re.search(r'^fn diagnostic_status\b',text,re.M)]
    if len(status)!=1:
        raise RuntimeError('diagnostic_status needs an explicit test adapter')
    extracts['diagnostic_status']=declaration(status[0],'diagnostic_status')
    body='\n'.join(v for k,v in extracts.items() if k!='operandExpression')+'\n'+driver
    names=set(re.findall(r'\b[A-Z][A-Z0-9_]*\b',body))
    names.update(('C_TOKEN_CURSOR','C_BREAK_HEAD','C_LOOP_DEPTH','C_END_TOKEN',
                  'C_ERROR_NAME','C_ARG_NUMBER','C_UNIT_COUNT','C_SCANNED_BYTES','C_LINE_COUNT'))
    constants={}
    for text in sources.values():
        for match in re.finditer(r'^const (\w+)\s*=\s*(-?\d+);',text,re.M):
            if match[1] in names:
                constants[match[1]]=(match[0],int(match[2]))
    return ('\n'.join(v[0] for v in constants.values())+'\n'+body,
            {k:v[1] for k,v in constants.items()},
            {k:sha256(v.encode()).hexdigest() for k,v in extracts.items()})


def run(exe, op, *args, memory=None, site=None, fixes=None):
    args=(*args,*(0 for _ in range(5-len(args))))
    if memory is None:
        memory={}
    with subprocess.Popen([exe,str(op),*map(str,args[:3])],cwd=exe.parent,stdin=subprocess.PIPE,
                          stdout=subprocess.PIPE,stderr=subprocess.PIPE) as child:
        timer=Timer(15,child.kill)
        timer.start()
        def number():
            line=child.stdout.readline()
            if not line:
                raise RuntimeError((op,args,child.stderr.read()[:200]))
            return int(line)
        try:
            child.stdin.write(f'{args[3]}\n{args[4]}\n'.encode())
            child.stdin.flush()
            while True:
                command=number()
                if command==9:
                    result=number()
                    break
                if command==1:
                    reply=memory.get(number(),0)
                elif command==2:
                    idx,value=number(),number()
                    memory[idx]=value
                    continue
                elif command==3 and fixes is not None:
                    fixes.append([number(),number()])
                    continue
                elif command==4 and site is not None:
                    reply=site
                else:
                    raise RuntimeError(('unexpected test-host operation',command))
                child.stdin.write(f'{reply}\n'.encode())
                child.stdin.flush()
            child.stdin.close()
            assert child.wait(timeout=10)==0 and not child.stderr.read() and not child.stdout.read()
        finally:
            timer.cancel()
            if child.poll() is None:
                child.kill()
    return result


def exercise(exe, c):
    rows=[]
    def record(area, inputs, expected, actual):
        rows.append(dict(area=area, inputs=inputs, expected=expected, actual=actual, ok=expected==actual))

    # Transport control: a logical address and a word must each survive independently.
    for value in (LO, -1, 0, (1<<32)+17, HI):
        assert run(exe,11,HI,memory={HI:value})==value
    for last in sorted(set(vicinity(1<<31,1<<32)+[7,HI])):
        spans=[(0,last),(1,3)]
        memory,live,expected,actual={},[],[],[]
        high=0
        for start,end in spans:
            expected.append(expected_spill(live,start,end,2))
            got=run(exe,1,2,high,start,end,memory=memory)
            actual.append(got)
            high=max(high,got+1)
        record('spill-overlap',spans,expected,actual)
    for last in sorted(set(vicinity(1<<31,1<<32)+[7,HI])):
        spans=[(0,5),(1,last),(5,8)]
        memory,live,expected,actual={},[],[],[]
        high=0
        for start,end in spans:
            expected.append(expected_spill(live,start,end,2))
            got=run(exe,1,2,high,start,end,memory=memory)
            actual.append(got)
            high=max(high,got+1)
        record('spill-reuse',spans,expected,actual)

    # Simulate a prefix already containing high live entries, (end,slot)=(5,i).
    # Materialize only ancestor and sibling cells that the actual heap touches.
    # A new shortest interval must become the root, then expire at exactly 2.
    heap_cells={}
    for high in vicinity(1<<31,1<<32):
        indices={0}
        i=high
        while i>0:
            i=(i-1)//2
            indices.update((i,2*i+1,2*i+2))
        memory={}
        for i in sorted(indices):
            if i>=high:
                continue
            if i not in heap_cells:
                heap_cells[i]=run(exe,12,i)
            cell=heap_cells[i]
            assert cell>=0
            if c['W_IR_SPILLS']==1:
                memory[cell]=(5<<32)|i
            elif c['W_IR_SPILLS']==2:
                memory[cell]=5
                memory[cell+1]=i
            else:
                raise RuntimeError('unsupported preexisting heap layout')
        first=run(exe,1,high+1,high,1,2,memory=memory)
        second=run(exe,1,high+1,high+1,2,4,memory=memory)
        record('spill-slot',[high],[high,high],[first,second])

    # Exercise the real push/pop operations, including the previous token.
    for previous,site in [(7,17), (1<<31,(1<<31)+1), ((1<<32)-1,(1<<32)-1),
                          ((1<<32)+7,17),(7,(1<<32)+17),((1<<32)+7,(1<<32)+17)]:
        head=c['C_BREAK_HEAD']
        memory={c['C_LOOP_DEPTH']:1}
        for token,pc in [(previous,17),(41,site)]:
            memory[c['C_TOKEN_CURSOR']]=token
            assert run(exe,5,head,memory=memory,site=pc)==1
        fixes=[]
        assert run(exe,6,memory[head],81,memory=memory,fixes=fixes)==0
        record('pending-jump',[previous,site],[[site,81],[17,81]],fixes)

    # The same source expression as builtin_operands supplies result_error.
    for token,arg in [(7,1),(1<<31,2),((1<<32)-1,(1<<32)-1),
                      ((1<<32)+7,1),(7,1<<32),(7,(1<<32)+1),((1<<32)+7,(1<<32)+1)]:
        memory={c['C_END_TOKEN']:max(token,10)}
        for t,start in [(1,0),(7,41),(8,45),(token,103)]:
            cell=run(exe,8,t)
            assert cell>=0
            memory[cell+1],memory[cell+2]=start,start+1
        assert run(exe,7,token,arg-1,memory=memory)==-305
        record('diagnostic-context',[token,arg],[103,arg],
               [memory[c['C_ERROR_NAME']],memory[c['C_ARG_NUMBER']]])

    # Model the pre-indexed bytes only, never allocate a gigantic file.
    # For the line case each virtual byte is LF. Only the binary-search
    # path is materialized via the actual line_cell function.
    cells={}
    for line,column in [(1,x) for x in vicinity(1<<31,1<<32)+[HI]]+[
            (x,1) for x in (2, (1<<31)-1,1<<31,(1<<32)-1,1<<32,(1<<32)+1)]:
        offset=line+column-2
        memory={c['C_SCANNED_BYTES']:offset,c['C_LINE_COUNT']:line,c['C_UNIT_COUNT']:1}
        lower=0
        while lower+1<line:
            lower=(lower+line)//2
            if lower not in cells:
                cells[lower]=run(exe,9,lower)
            assert cells[lower]>=0
            memory[cells[lower]]=lower
        raw=run(exe,4,offset,memory=memory)
        pair=([raw,memory[c['C_DIAGNOSTIC_COLUMN']]] if 'C_DIAGNOSTIC_COLUMN' in c
              else list(divmod(raw & UHI,1<<32)))
        record('line-column',[line,column],[line,column],pair)

    for offset in sorted(set(vicinity(1<<31,1<<32,(HI-305)//1000)+[HI])):
        memory={}
        raw=run(exe,10,305,offset,memory=memory)
        pair=([memory[c['C_DIAGNOSTIC_OFFSET']],-raw-c['LOCATED_ERROR']] if 'C_DIAGNOSTIC_OFFSET' in c
              else list(divmod(-raw,1000)))
        record('diagnostic-status',[offset,305],[offset,305],pair)

    # Reject invalid direct geometry before a fitting low address can hide
    # the overflow. A logical sparse bank has a separate, explicit contract.
    invalid=-c['K_INVALID_ROW']
    regions=[(0,9,8,-1),(0,9,8,8),(0,9,8,9),(0,9,0,0),(0,2,-1,1),(-1,1,8,0),
             (HI-1,2,2,1),(0,HI,8,1<<61),(0,HI,3,HI-1),
             *((3,HI,8,i) for i in vicinity(1<<31,1<<32,HI//8))]
    for base,count,width,index in regions:
        expected=invalid
        if 0<=index<count:
            try:
                extent(base,count,width,1)
                _,expected=extent(base,index,width,1)
            except (ValueError,OverflowError):
                pass
        args=[base,count,width,index]
        record('row-address',args,expected,run(exe,2,*args))
    # The two documented host layouts assign 37 (P37) or 55 (arena
    # migration) bits to a per-bank index. Require an explicit new adapter
    # for any other mapping, including an unreviewed constant change.
    shift=c.get('K_SPARSE_SHIFT',37)
    assert shift in (37,55)
    words=1<<shift
    for bank in (0,1,255,256):
        for width in (1,3,8):
            for index in sorted({-1,0,(1<<32)+3,((1<<37)//width)-1,(1<<37)//width,
                                 words//width-1,words//width,HI}):
                args=[0,0,width,index,bank]
                fits=(1<=bank<256 and index>=0 and (index+1)*width<=words)
                expected=bank*words+index*width if fits else invalid
                record('bank-bound',args,expected,run(exe,3,*args))
    return rows


def main(args):
    work=args.out.resolve()
    work.mkdir(parents=True)
    body,constants,methods=harness(args.native.resolve())
    code=work/'lane-probe.gy'
    code.write_bytes(body.encode('utf8'))
    exe=work/('lane-probe.exe' if sys.platform=='win32' else 'lane-probe')
    compiler=args.compiler.resolve()
    for cmd in (['check',code,'--json'],['build',code,'-o',exe]):
        p=subprocess.run([compiler,*cmd],cwd=work,capture_output=True,timeout=60)
        assert p.returncode==0 and not p.stderr and json.loads(p.stdout)['ok'], (cmd,p.stdout,p.stderr)
    rows=exercise(exe,constants)
    counts={area:sum(not r['ok'] for r in rows if r['area']==area)
            for area in sorted({r['area'] for r in rows})}
    report=dict(ok=not any(counts.values()),scope='isolated function bodies, synthetic state',
                probe=sha256(code.read_bytes()).hexdigest(),constantValues=constants,
                compiler=sha256(compiler.read_bytes()).hexdigest(),bodies=methods,failures=counts,rows=rows)
    (work/'report.json').write_bytes((json.dumps(report,indent=2)+'\n').encode())
    print(json.dumps(dict(ok=report['ok'],failures=counts)))
    return int(not report['ok'])


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--native',type=Path,default=Path.cwd())
    ap.add_argument('--compiler',type=Path,required=True)
    ap.add_argument('--out',type=Path,required=True)
    opts=ap.parse_args()
    if not __debug__ or opts.out.exists():
        ap.error('enable Python assertions and choose a fresh directory')
    raise SystemExit(main(opts))
