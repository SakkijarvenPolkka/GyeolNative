"""Local native-target dogfood only. Small stream reads, independent parcel sorting totals, aliases, maintained business rule."""
import argparse,json,random,sys,subprocess as sp
from pathlib import Path
from hashlib import sha256
def digest(p):return sha256(p.read_bytes()).hexdigest()
def app(form,bins,cutoff,rate):
    pick=['let key=record & MASK;', 'let low=MASK & record; let key=low;', 'let key=lane(record);'][form]
    func='fn lane(v:i64)->i64 {return v & MASK;}\n' if form==2 else ''
    return f'''const MASK={bins}-1;
{func}fn main(offset:i64,count:i64,zone:i64)->unit {{
    let part=read_bytes_at("parcels.dat",offset,count);
    var totals=[0;{bins}];
    for j in 0..count {{
        let record=part[j];
        {pick}
        var fee=zone+(record>>>3);
        if record>={cutoff} {{fee=fee+{rate};}}
        totals[key]=totals[key]+fee;
    }}
    for k in 0..{bins} {{ print(totals[k]); }}
}}
'''
alias='''fn copy(out:[]mut u8,src:i64,dst:i64,n:i64)->unit {
    for j in 0..n {out[dst+j]=out[src+j];}
}
fn main(src:i64,dst:i64,n:i64)->unit {
    let view=read_bytes("parcels.dat");
    copy(view,src,dst,n);
    write_bytes(view);
}
'''
def expected(data,first,count,zone,bins,cutoff,rate):
    result=[0]*bins
    for x in data[first:first+count]:result[x%bins]+=zone+x//8+(rate if x>=cutoff else 0)
    return result
def vectors(seed):
    rng=random.Random(seed)
    raw=rng.randbytes(rng.randint(417,768))
    bins=rng.choice([4,8,16,32])
    cases=[(0,len(raw),1),(len(raw),0,0),(1,126,-7),(len(raw)-1,1,6)]
    for i in range(7):
        start=rng.randrange(len(raw));cases.append((start,rng.randint(1,len(raw)-start),rng.randint(-8,12)))
    original=(rng.randint(70,128),rng.randint(1,12))
    revised=(rng.randint(164,203),rng.randint(15,25))
    return raw,bins,cases,original,revised
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',required=True,type=Path)
    parser.add_argument('--out',required=True,type=Path)
    parser.add_argument('--seed',required=True,type=int)
    a=parser.parse_args()
    c=a.compiler.resolve();d=a.out.resolve();d.mkdir()
    target='windows-x64' if sys.platform=='win32' else 'linux-x64'
    suffix='.exe'if sys.platform=='win32'else ''
    data,bins,cases,old,new=vectors(a.seed)
    (d/'parcels.dat').write_bytes(data)
    result=dict(ok=False,seed=a.seed,compiler=digest(c),target=target,inputSha256=digest(d/'parcels.dat'),bins=bins,old=old,new=new,executions=[],builds=[])
    def command(argv,status=0):
        p=sp.run(list(map(str,argv)),capture_output=True,cwd=d,timeout=15)
        if p.returncode!=status or (status==0 and p.stderr):raise AssertionError((argv,p.returncode,p.stdout[:600],p.stderr[:600]))
        return p
    def build(label,code,cache=True):
        path=d/'manifest.gy';path.write_bytes(code.encode())
        (d/(label+'.gy')).write_bytes(path.read_bytes())
        doc=json.loads(command([c,'check',path.name,'--target',target,'--json']).stdout)
        assert doc['ok'],doc
        hashes=[]
        for mode in (['fresh','written','hit'] if cache else ['fresh']):
            name=label+'-'+mode+suffix
            extra=['--incremental','ledger.gic'] if mode!='fresh' else []
            note=json.loads(command([c,'build',path.name,'-o',name,'--target',target,*extra]).stdout)
            assert note['ok'] and (not extra or note['incremental']['cache']==mode), note
            hashes.append(digest(d/name))
            result['builds'].append(dict(label=label,mode=mode,source=digest(path),sha256=hashes[-1],metadata=note.get('incremental')))
        assert len(set(hashes))==1,hashes
        return d/name
    try:
        observed={}
        for label,form,policy in [('initial',0,old),('commuted',1,old),('extracted',2,old),('newfee',2,new),('restored',0,old)]:
            binary=build(label,app(form,bins,*policy))
            rows=[]
            for args in cases:
                p=command([binary,*args])
                got=list(map(int,p.stdout.splitlines()))
                want=expected(data,*args,bins,*policy)
                assert got==want,(args,got,want)
                rows.append(got)
                result['executions'].append(dict(label=label,args=args,actual=got,expected=want))
            observed[label]=rows
            for args in [(-1,1,0),(len(data),1,0),(len(data)+1,0,0)]:
                denied=command([binary,*args],2)
                assert denied.stderr.startswith(b'R019 ') and not denied.stdout
                result['executions'].append(dict(label=label,args=args,error='R019'))
        assert observed['initial']==observed['commuted']==observed['extracted']==observed['restored']
        assert observed['newfee']!=observed['initial']
        binary=build('overlap',alias,False)
        for src,dst,n in [(0,0,0),(7,7,19),(0,1,33),(1,0,33),(5,14,77),(39,3,13),(0,70,41),(len(data)-5,0,5)]:
            want=bytearray(data)
            for j in range(n):want[j+dst]=want[j+src]
            p=command([binary,src,dst,n])
            assert p.stdout==bytes(want),(src,dst,n)
            result['executions'].append(dict(label='overlap',args=[src,dst,n],sha256=sha256(p.stdout).hexdigest()))
        result['ok']=True
    finally:
        (d/'parcel.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf8')
    print(json.dumps(dict(ok=True,builds=len(result['builds']),executions=len(result['executions']))))
if __name__=='__main__':main()
