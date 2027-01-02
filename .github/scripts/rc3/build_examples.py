import sys,os,subprocess,json,hashlib
from pathlib import Path
root=Path.cwd()
sys.path.insert(0,str(root/'bootstrap'))
from package import encode_zip,manifest,canonical,sha
cc=root/'build'/('gyeol.exe' if os.name=='nt' else 'gyeol-linux-x64')
staging=root/'build'/('examples-'+canonical()['version'])
staging.mkdir(exist_ok=False)
base='Gyeol-'+canonical()['version']+'-bmp'
items={'LICENSE':(root/'LICENSE').read_bytes(),'bmp.gy':(root/'examples/bmp.gy').read_bytes()}
env={'PATH':'',**{k:os.environ[k] for k in ('SystemRoot','windir') if k in os.environ}}
for name in ['bmp','frontend']:
 for target,ext in [('windows-x64','.exe'),('linux-x64','-linux-x64')]:
  out=staging/(name+ext)
  p=subprocess.run([cc,'dev','build','examples/'+name+'.gy','-o',out,'--target',target],env=env,capture_output=True,timeout=45)
  assert p.returncode==0 and not p.stderr and json.loads(p.stdout)==dict(ok=True,certified=False,mode='development'),(p.returncode,p.stdout,p.stderr)
  if name=='bmp':items[out.name]=out.read_bytes()
items['README.md']=b"""# Gyeol BMP filter

This archive contains explicit development builds. The project certification
profile excludes general loops, file operations and external calls.

Run from a folder with an uncompressed 24-bit BGR or 32-bit BGRX Windows
BMP. The two-file form preserves the input. It only creates a fresh file.
Directories must already exist. The no-argument form reads a binary stream
and writes the exact image to stdout. Shell redirection can overwrite files.

~~~sh
./bmp-linux-x64 input.bmp gray.bmp
./bmp-linux-x64 < input.bmp > piped.bmp
~~~

~~~powershell
.\\bmp.exe input.bmp gray.bmp
~~~

Set the executable bit on Linux if necessary. The filter preserves the
fourth byte, row padding, metadata and trailing bytes. It validates the
layout before writing. Invalid images or existing output names produce
a diagnostic on standard error and status 2. The 32-bit pixel kernel
is checked against a 24-bit color formula. The 24-bit path excludes
row padding before each conversion. See bmp.gy for the format checks.
"""
items['SHA256SUMS']=manifest(items)
with (staging/(base+'.zip')).open('xb') as f:f.write(encode_zip(base,items))
result={p.name:sha(p.read_bytes()) for p in staging.iterdir()}
print(json.dumps(result,sort_keys=True))
