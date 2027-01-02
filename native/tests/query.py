"""Checked native symbols, caller edges and physical source/machine intervals."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,host,suffix,invoke,epilogue,prologue
n=0
def run(*cmd,code=0):
    global n
    p=invoke(cmd,work,code)
    n+=1
    return json.loads(p.stdout)

def part(raw,span):
    start,end=span['start'],span['end']
    assert 0<=start<=end<=len(raw),(start,end,len(raw))
    return raw[start:end]

def prepare(units):
    files=[]
    for i,u in enumerate(units):
        f=work/('u%d.gy'%i)
        f.write_bytes(u.encode())
        files.append(f)
    return files

def index(*units,execute=True):
    files=prepare(units)
    result=run(cc,'inspect',*files,'--symbols','--json')
    assert result==run(cc,'inspect',*files)
    assert result['ok'] and result['schema']==1 and result['target']==host
    assert all(p.read_bytes()==u.encode() for p,u in zip(files,units))
    output=work/(str(n)+suffix)
    if len(files)>1: run(cc,'dev','build-many','-o',output,*files)
    else: run(cc,'dev','build',files[0],'-o',output)
    image=output.read_bytes()
    fs=result['functions']
    for i,fn in enumerate(fs):
        src=units[fn['fileIndex']-1].encode()
        assert fn['index']==i
        decl=part(src,fn['span']).decode()
        body=part(src,fn['body']).decode()
        assert decl.endswith(body) and ('fn '+fn['name']+'(') in decl,decl
        assert fn['form']=='block' and body.startswith('{')
        for edge in fn['calls']:
            dest=fs[edge['target']]
            assert part(src,edge['span']).decode()==dest['name']
        machine=fn['machine']
        assert len(part(image,machine['body']))>0
        if execute:
            begin,end=machine['body']['start'],machine['body']['end']
            assert image[begin-len(prologue):begin]==prologue,(fn,image[begin-len(prologue):begin].hex())
            assert image[end:end+len(epilogue)]==epilogue,(fn,image[end:end+len(epilogue)].hex())
    return result,image

with TemporaryDirectory(prefix='query-',dir=root/'build') as folder:
    work=Path(folder)
    def example(name): return (root/'examples'/(name+'.gy')).read_text('utf8')
    app=example('order'); helper=example('prices')
    for units in [(app,helper),(helper,app)]:
        data,img=index(*units)
        entry,net=data['functions']
        assert net['name']=='net' and net['module']=='prices'
        assert net['id']=='prices.net' and net['intent']=='Preserve signed i64 arithmetic'
        assert entry['id']=='order.main' and entry['module'] is None
        assert net['parameters']==[{'name':'amount','type':'i64'},{'name':'discount','type':'i64'}]
        assert entry['calls'][0]['target']==net['index'] and not net['calls']
    changed,_=index(app.replace('.net(','.discounted('),helper.replace('fn net(','fn discounted('))
    assert changed['functions'][1]['id']=='prices.net'
    meta='\ufeff// 한글\r\n@id("stable.key") @intent("계산 유지 🌱") fn answer(x:i64,y:i64)->i64 { return x+y; }'
    base='fn main()->i64 { return answer(1,answer(40,1)); }'
    data,img=index(base,meta)
    entry,answer=data['functions']
    assert entry['result']=='i64' and len(entry['calls'])==2
    assert answer['intent']=='계산 유지 🌱' and answer['id']=='stable.key'
    assert part(meta.encode(),answer['body'])==b'{ return x+y; }'
    assert part(meta.encode(),answer['span']).startswith(b'@id(')
    assert b'stable.key' not in img and '계산 유지'.encode() not in img
    one,_=index(meta+'\r\n'+base,execute=host=='linux-x64')
    assert one['functions'][0]['result']=='i64'
    data,img=index(example('records'))
    entry,total=data['functions']
    rec=data['structs'][0]
    assert rec['payloadBytes']==24 and [m['offsetBytes'] for m in rec['fields']]==[16,0,8]
    assert part(example('records').encode(),rec['span']).startswith(b'struct Entry')
    assert total['parameters'][0]['type']=='Entry' and total['result']=='Result'
    assert entry['result']=='unit' and entry['machine']['reservedWords']>0
    for name in ['damage','damage_asm','damage_bytes']:
        data,img=index(example(name))
        leaf=data['functions'][1]['machine']['leaf']
        assert part(img,leaf)==bytes.fromhex('660fd9c1660fd9c2c3')
    data,_=index('fn main()->i64 { return f(3); }\nfn f(x:i64)->i64{if x==0{return 0;}return f(x-1);}',execute=host=='linux-x64')
    assert data['functions'][1]['calls'][0]['target']==1
    data,_=index('fn assert(x:bool)->unit{}fn main()->unit{assert(false);}')
    assert data['functions'][0]['calls']==[]
    lines=''.join('fn f%d()->i64{return %d;}\n'%(i,i) for i in range(300))+'fn main()->i64 { return f299(); }'
    data,_=index(lines)
    assert len(data['functions'])==301 and data['functions'][0]['calls'][0]['target']==300
    for decl,code in [('fn main()->i64{return true;}','S305'),('fn main()->i64{return miss;}','S303')]:
        info=run(cc,'inspect',*prepare([decl]),'--symbols',code=1)
        assert info['code']==code and 'functions' not in info
    sources=['\ufefffn bad()->i64{return true;}','fn main()->i64{return 1;}','// 결\nfn err()->i64{return other;}']
    info=run(cc,'dev','check-many',*prepare(sources),'--json','--fix-suggestions',code=1)
    errors=info['diagnostics']
    assert [d['fileIndex'] for d in errors]==[1,3],errors
    assert [part(sources[d['fileIndex']-1].encode(),d['span']) for d in errors]==[b'true',b'other']
    def extract(units,selector,expected):
        global n
        files=prepare(units)
        got=invoke([cc,'extract',*files,'--function',selector],work).stdout
        assert got==expected.encode(),(selector,len(got),got[:150],len(expected.encode()))
        n+=1
    def query(units,selector,dependencies,callers,impact):
        result=run(cc,'query',*prepare(units),'--function',selector)
        assert result['ok'] and result['target']==host
        for key,names in [('dependencies',dependencies),('callers',callers),('impact',impact)]:
            got=[e['name'] for e in result[key]]
            assert sorted(names)==sorted(got),(selector,key,names,got)
        return result['symbol']
    for units in [(helper,app),(app,helper)]:
        for selector in ['@prices.net','prices.net']:
            extract(units,selector,helper[helper.index('@id('):].strip())
            assert query(units,selector,[],['main'],['net','main'])['module']=='prices'
        extract(units,'main',app[app.index('@id('):].strip())
        query(units,'@order.main',['net'],[],['main'])
        assert run(cc,'query',*prepare(units),'--function','net',code=1)['code']=='S509'
    extract([base,meta],'@stable.key',meta[meta.index('@id('):])
    extract([meta,base],'answer',meta[meta.index('@id('):])
    body='@id("a") @intent("원본 코드") fn save()->i64 {\r\n// '+('가나'*4000)+'\r\nreturn 1;\r\n}'
    extract(['\ufeff// first\n'+body+'\nfn main()->i64 { return save(); }'],'@a',body)
    recursive='''fn main()->i64 { return a(9)+a(1); }
        fn a(x:i64)->i64{if x==0{return b(0);}return a(x-1);}
        fn b(x:i64)->i64{if x>0{return a(x);}return c();}
        fn c()->i64 { return 1; }
        fn unused()->i64 { return c(); }'''
    query([recursive],'a',['a','b'],['a','b','main'],['a','b','main'])
    query([recursive],'b',['a','c'],['a'],['a','b','main'])
    query([recursive],'c',[],['b','unused'],['a','b','main','unused','c'])
    query([recursive],'unused',['c'],[],['unused'])
    query([recursive],'main',['a'],[],['main'])
    long='q'*128
    src='@id("'+long+'") fn '+long+'()->i64{return 42;}'
    extract(['fn main()->i64{return '+long+'();}\n'+src],'@'+long,src)
    cycle='fn main()->i64 { return f0(); }\n'+''.join('fn f%d()->i64{return f%d();}\n'%(i,i+1) for i in range(1022))+'fn f1022()->i64 { return 42; }'
    query([cycle],'f1022',[],['f1021'],['main']+['f%d'%i for i in range(1023)])
    for verb in ['query','extract']:
        file=prepare([base,meta])
        for key,code in [('absent','S509'),('@missing','S509'),('','S500'),('q'*258,'S500')]:
            assert run(cc,verb,*file,'--function',key,code=1)['code']==code
        assert run(cc,verb,*file,'--bad','main',code=1)['code']=='S500'
    # No synthetic main for a standalone object. The reported ranges
    # address its actual ELF text, even on the Linux host.
    pcm=example('pcm_double')
    block=pcm[pcm.index('@spec'):].strip()
    rows=run(cc,'inspect',*prepare([pcm]),'--symbols','--json')['functions']
    assert [row['name'] for row in rows]==['pcm_double']
    info=query([pcm],'pcm_double',[],[],['pcm_double'])
    assert info==rows[0] and info['index']==0
    assert info['parameters'][0]['type']=='*mut u8',info
    extract([pcm],'pcm_double',block)
    view=info['machine']
    assert view['offsetBasis']=='object' and view['body']==view['leaf'],view
    assert view['proof']['scope']=='function' and view['proof']['arithmetic']=='exhaustive',view
    obj=work/'audio.o'
    run(cc,'dev','object',*prepare([pcm]),'-o',obj)
    p=work/'audio.json'
    run(cc,'dev','proof',*prepare([pcm]),'-o',p)
    entry=json.loads(p.read_bytes())['exports'][0]
    assert part(obj.read_bytes(),view['body']).hex()==entry['hex']
    assert view['proof']['casesPerPath']==entry['spec']['casesPerPath']
    both=pcm+'\n'+example('affine').split('fn main')[0]+'fn helper(x:i64)->i64 {return affine(x,2,1);}\n'
    rows=run(cc,'inspect',*prepare([both]))['functions']
    assert [r['name'] for r in rows]==['pcm_double','affine','helper'],rows
    assert rows[2]['machine']['body'] is None,rows[2]
    assert [r['index'] for r in rows]==[0,1,2],rows
    assert rows[2]['calls'][0]['target']==1,rows[2]
    query([both],'affine',[],['helper'],['affine','helper'])
    for name in ('affine','helper'):
        graph=run(cc,'query',*prepare([both]),'--function',name)
        for part_name in ('dependencies','callers','impact'):
            for edge in graph[part_name]:
                assert rows[edge['index']]['name']==edge['name'],edge
    # Executables hold an ABI adapter and a separate checked range.
    for name,sym in [('byte_pipeline','swap_components'),('affine','affine')]:
        f=prepare([example(name)])[0]
        path=work/(name+suffix)
        run(cc,'dev','build',f,'-o',path)
        desc=run(cc,'inspect',f)
        meta=next(row['machine'] for row in desc['functions'] if row['name']==sym)
        assert meta['body']['start']>0 and 'offsetBasis' not in meta,meta
        assert meta['body']['end']<meta['leaf']['start']
        proof=work/(name+'.json')
        run(cc,'dev','proof',f,'-o',proof)
        data=json.loads(proof.read_bytes())['exports'][0]
        assert part(path.read_bytes(),meta['leaf']).hex()==data['hex'],meta
    print(json.dumps(dict(host=host,passed=n,maxSymbols=1024,kernelBytes=9)))
