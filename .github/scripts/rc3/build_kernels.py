"""Build the reviewed ELF and COFF artifacts and verify the exact symbol bytes."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json,sys,os,subprocess
root=Path.cwd()
sys.path[:0]=[str(root/'bootstrap'),str(root/'tests')]
from package import encode_zip,manifest,canonical,sha
from exports import validate_elf
from coff import validate_coff
win=os.name=='nt'
cc=root/'build'/('gyeol.exe' if win else 'gyeol-linux-x64')
env={'PATH':'',**{k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ}}
stage=root/'build'/'kernels'
stage.mkdir(exist_ok=False)
base='Gyeol-'+canonical()['version']+'-kernels'
requests={
    'affine':dict(results={'affine':65536}),
    'bmp':dict(lanes={'bgrx_gray':('u8x4',24)}),
    'brightness':dict(results={'adjust':65536}),
    'byte_pipeline':dict(lanes={'swap_components':('u8x4',8)}),
    'clamp_offset':dict(results={'clamp_offset':96}),
    'contrast':dict(results={'distance':65536}),
    'luma':dict(lanes={'gray':('u8x4',24)}),
    'pcm_double':dict(pcm={'pcm_double'}),
    'premultiply_rgba8':dict(verified={'premultiply_rgba8'}),
    'signed_offset':dict(results={'signed_offset':65536}),
    'stb_score':dict(lanes={'residual_magnitudes':('u8',8)})
}
def run(*args):
    p=subprocess.run(args,cwd=w,env=env,timeout=180,capture_output=True,input=b'')
    assert p.returncode==0 and not p.stderr,(p.returncode,p.stdout[:256],p.stderr[:256])
    return p.stdout.strip()
files={'LICENSE':(root/'LICENSE').read_bytes()}
objects={}
with TemporaryDirectory(dir=root/'build',prefix='exports-') as tmp:
    w=Path(tmp)
    for name,opts in requests.items():
        if name=='contrast':
            translator=w/('translate.exe' if win else 'translate')
            run(cc,'dev','build',root/'examples/frontend.gy','-o',translator)
            for part in ('frontend.gy','contrast.txt'):
                files[part]=(root/'examples'/part).read_bytes()
            (w/'contrast.txt').write_bytes(files['contrast.txt'])
            run(translator,'contrast.txt','contrast.gir')
            src=w/'contrast.gir'
        else:
            src=root/('tests' if name=='stb_score' else 'examples')/(name+'.gy')
        files[src.name]=src.read_bytes()
        for verb,ext in [('object','o'),('header','h'),('proof','json')]:
            f=w/(name+'.'+ext)
            assert json.loads(run(cc,'dev',verb,src,'-o',f,'--target','linux-x64'))=={'ok':True,'certified':False,'mode':'development'}
            files[f.name]=f.read_bytes()
        proof=json.loads(files[name+'.json'])
        validate_elf(files[name+'.o'],proof,**opts)
        symbol,=proof['exports']
        assert symbol['arithmetic']=='exhaustive'
        objects[name]=sha(files[name+'.o'])
        other=w/'win64'
        other.mkdir(exist_ok=True)
        obj=other/(name+'.obj')
        for verb,ext in [('object','.obj'),('header','.h'),('proof','.json')]:
            data=run(cc,'dev',verb,src,'-o',obj.with_suffix(ext),'--target','windows-x64')
            assert json.loads(data)==dict(ok=True,certified=False,mode='development')
        entries=validate_coff(obj.read_bytes(),json.loads(obj.with_suffix('.json').read_bytes()),
                              obj.with_suffix('.h').read_text('ascii'),proof)
        assert len(entries)==1
        ms,=json.loads(obj.with_suffix('.json').read_bytes())['exports']
        assert ms['symbol']==symbol['symbol'] and ms['hex']==symbol['hex']
        assert ms['linkSymbol'].startswith('gyeol_v1_w')
        assert symbol['linkSymbol'].startswith('gyeol_v1_s')
        assert ms['linkSymbol'][10:]==symbol['linkSymbol'][10:]
        assert ms['linkSymbol'].encode() in obj.read_bytes()
        assert symbol['linkSymbol'].encode() in files[name+'.o']
        for path in (obj,obj.with_suffix('.h'),obj.with_suffix('.json')):
            files['win64/'+path.name]=path.read_bytes()
        objects['win64/'+name]=sha(obj.read_bytes())
        if name=='contrast':
            for target in ['windows-x64','linux-x64']:
                out=w/(target+('.exe' if target=='windows-x64' else ''))
                run(cc,'dev','build',src,'-o',out,'--target',target)
                assert out.read_bytes().count(bytes.fromhex(symbol['hex']))==1
                if (target=='windows-x64')==win:
                    assert run(out,'10752')==b'42'
files['README.md']=("""# Gyeol """+canonical()['version']+""" checked functions

These standalone leaf checks do not certify an application.
The root contains System V AMD64 ELF64 objects and their C/C++ headers.
The win64/ directory contains Microsoft x64 COFF objects and matching
headers. Each header gives the signature and preconditions. The two
JSON reports describe the same verified leaf and arithmetic domain.
The Windows entry is checked separately, including its unwind records.
The leaf proof excludes callers, adapters, file parsing and external linkers.

Regenerate the object, header and proof together. Recompile all C and
C++ callers. The caller uses symbol while the linker uses linkSymbol.
The linker rejects a referenced entry if its linkSymbol is missing.
Previews from 36 share the binding when that symbol matches. Preview 35
lacks it. Recompile callers with the new headers to remove old aliases.
Use C11 or C++17. Save the original callback pointer for deregistration.
An inline wrapper can have a different address in another translation
unit. The names catch stale pairs and cannot authenticate
an artifact. Verify the published SHA-256 digests separately.

The BMP program specifies its grayscale formula and fourth-channel
preservation independently of the SIMD implementation. The contrast
program checks an absolute difference against the interval width
for every pair of bytes. Use the corresponding compiler and fresh names
from this directory. On Windows substitute the path to gyeol.exe and
add .exe to the names of the programs you build.

~~~sh
gyeol-linux-x64 dev build frontend.gy -o translate
./translate contrast.txt demo.gir
gyeol-linux-x64 dev proof demo.gir -o demo.json
gyeol-linux-x64 dev object demo.gir -o demo.o
gyeol-linux-x64 dev header demo.gir -o demo.h
gyeol-linux-x64 dev build demo.gir -o demo
./demo 10752
~~~

The result is 42. Compare demo.gir with contrast.gir and the three
export artifacts with contrast.json, contrast.o and contrast.h.
For Windows objects add --target windows-x64 to each of the proof,
object and header commands. Choose new output names and compare those
outputs with win64/contrast.json, win64/contrast.obj and win64/contrast.h.
The other examples accept the same export commands on their .gy sources.
See native/docs/kernel-abi.md in the source archive for the supported
profiles and caller obligations.
""").encode()
files['SHA256SUMS']=manifest(files)
payload=encode_zip(base,files)
with (stage/(base+'.zip')).open('xb') as f:f.write(payload)
print(json.dumps(dict(archive=sha(payload),objects=objects,files={k:sha(v) for k,v in files.items()}),sort_keys=True))
