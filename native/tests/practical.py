"""Standalone applications, geometry without packed fields, and modern Hangul."""
from pathlib import Path
from tempfile import TemporaryDirectory
from random import Random
from subprocess import run
from xml.etree import ElementTree as ET
import json,math,os,sys,unicodedata
sys.path.insert(0,str(Path(__file__).resolve().parent))
from variants import root,cc,suffix,invoke,host,win
seed=195041
rng=Random(seed)
env=dict(PATH='')
if win: env.update({k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ})
count=0
def check(ok,detail=''):
    global count
    assert ok,detail
    count+=1
def normalize(s):
    # Only normalize contiguous modern Hangul syllable and jamo runs.
    result=[]; part=[]
    for c in s:
        u=ord(c)
        if (0xac00<=u<=0xd7a3 or 0x1100<=u<=0x1112 or
            0x1161<=u<=0x1175 or 0x11a8<=u<=0x11c2):
            part.append(c)
        else:
            result.extend([unicodedata.normalize('NFC',''.join(part)),c])
            part=[]
    return ''.join(result)+unicodedata.normalize('NFC',''.join(part))
with TemporaryDirectory(dir=root/'build',prefix='cli-') as tmp:
    work=Path(tmp)
    def build(name,src,*units):
        files=[src,*[root/'stdlib'/(m+'.gy') for m in units]]
        out=work/(name+suffix)
        invoke([cc,'dev','build-many','-o',out,*files],work)
        return out
    def output(exe,raw,*args,folder=work):
        p=run([exe,*map(str,args)],cwd=folder,env=env,capture_output=True,input=raw,timeout=40)
        check(not p.stderr and not p.returncode,(p.returncode,p.stderr[:100]))
        return p.stdout.replace(b'\r\n',b'\n')
    near=build('near',root/'examples/nearest.gy','real','decimal','text')
    def verify(points,q,crlf=False):
        dx,dy=q
        distances=[(x-dx)**2+(y-dy)**2 for x,y in points]
        i=min(range(len(points)),key=distances.__getitem__)
        raw=('\r\n' if crlf else '\n').join(str(x)+','+str(y) for x,y in points).encode()
        folder=work/('geo'+str(count));folder.mkdir()
        result=json.loads(output(near,raw,dx,dy,folder=folder))
        check(result==dict(index=i,x=points[i][0],y=points[i][1],squared=distances[i],
                           distance=math.sqrt(distances[i]),created=True),result)
        data=(folder/'nearest.svg').read_bytes()
        chart=ET.fromstring(data)
        circles=list(chart.iter('{http://www.w3.org/2000/svg}circle'))
        check(len(circles)==len(points)+2)
        check(all(20<=int(c.attrib[a])<=620 for c in circles for a in ('cx','cy')))
        check(all(circles[-2].attrib[a]==circles[i].attrib[a] for a in ('cx','cy')))
        check(not list(chart.iter('{http://www.w3.org/2000/svg}script')))
        again=json.loads(output(near,raw,dx,dy,folder=folder))
        check(again==dict(result,created=False) and (folder/'nearest.svg').read_bytes()==data)
    verify([(3,4),(-3,-4),(40,35)],(0,0),True)
    verify([(-10**9,-10**9)],(10**9,10**9))
    verify([(4,4)]*5,(4,4))
    for n in (2,17,73,511,10000):
        pick=lambda: rng.randint(-10**9,10**9)
        verify([(pick(),pick()) for _ in range(n)],(pick(),pick()),n%2==0)
    for raw in [b'',b'1,2\n\n',b'1,2,3\n',b'x,3',b'0,1000000001\n',b'0,2x\n',
                b'1,9223372036854775808',b'3,2\n'*10001]:
        check(output(near,raw,0,0).startswith(b'error: '))
        check(not (work/'nearest.svg').exists())
    check(output(near,b'1,2\n',-1000000001,1).startswith(b'error: '))
    check(not (work/'nearest.svg').exists())

    demo=build('counts',root/'examples/hangul_counts.gy','hangul')
    check(output(demo,'결\r\n결\nㄱㅕㄹ\n결'.encode(),'결')==b'3\n')
    check(output(demo,'e\u0301\né\n'.encode(),'é')==b'1\n')
    check(output(demo,'\r\n\nx\n'.encode(),'')==b'2\n')
    check(output(demo,('결\n결\n'.encode())*100000,'결')==b'200000\n')
    src=work/'composition.gy'
    src.write_text('''import hangul;
    fn main()->unit{
        let s=stdin_text();
        print(hangul.compose(s));
        print(hangul.decompose(s));
        print(hangul.equivalent(s,hangul.compose(s)));
        print(s==hangul.compose(s));
    }''',encoding='utf8')
    exe=build('composition',src,'hangul')
    syllables=''.join(chr(c) for c in range(0xac00,0xd7a4))
    jamo=unicodedata.normalize('NFD',syllables)
    def test(src,expected,decomp):
        got=output(exe,src.encode()).decode()
        check(got==expected+'\n'+decomp+'\ntrue\n'+str(src==expected).lower()+'\n',got[:200])
    test(syllables,syllables,jamo)
    test(jamo,syllables,jamo)
    test('','','')
    test('E\u0301éㄱㅕㄹ\x00결🧡결','E\u0301éㄱㅕㄹ\x00결🧡결','E\u0301éㄱㅕㄹ\x00결🧡결')
    mixed=''.join(rng.choices(['ᄀ','ᄒ','ᅧ','ᅡ','ᆯ','ᇂ','결','가','겨','한','힣','힐',
                               'A','ㄱ','🌱','\x00','\u0301',' '],k=40000))
    test(mixed,normalize(mixed),unicodedata.normalize('NFD',mixed))
print(json.dumps(dict(passed=count,host=host,seed=seed,allModernSyllables=len(syllables))))
