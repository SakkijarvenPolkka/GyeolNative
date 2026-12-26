"""Audit a generated header as an ordinary C/C++ consumer.

Run from native/ with --compiler PATH --out NEW_DIR [--zig PATH].
Each call uses only the object generated with its own header. No stale
pairing cases. Cross-target checks stop at compilation. Optional --cl-ep
runs Release preprocessing only, with INCLUDE set by the caller.
"""
from hashlib import sha256
from pathlib import Path
import argparse, json, os, re, subprocess, sys

ROOT = Path(__file__).resolve().parents[1]
HOST = 'windows-x64' if sys.platform == 'win32' else 'linux-x64'
CLIENT = (ROOT / 'tests/header_hygiene.c').read_text('ascii')
FIELDS = 'affine min max image_min image_max v j data byte_len premul premultiply_rgba8'
VALUES = (17, -3, 71, 6, 14, 4, 11, 23, 8, 5, 42)
WATCH = FIELDS + ' typeof typeof_unqual gyeol_link gyeol_trap GYEOL_SYSV'
GUARDS = ''.join('#ifdef '+n+'\nint g13_leak_'+n+';\n#endif\n' for n in WATCH.split())
STANDARDS = ('c11', 'c++17')
RISK = ('defined', 'typeof', 'typeof_unqual')
VARS = ('v', 'j', 'data', 'byte_len')


def run(cmd, folder):
    options = {'creationflags': subprocess.IDLE_PRIORITY_CLASS} if os.name == 'nt' else {}
    return subprocess.run(cmd, cwd=folder, input=b'', capture_output=True, timeout=300, **options)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def unary(name):
    return '@spec {range0:0 7 result:x0}\nfn '+name+'(x:i64)->i64 {return x;}\n'


def pair(prefix):
    return (f'@spec {{range0:0 3 range1:0 3 result:add(x0,x1)}}\n'
            f'fn {prefix}min(a:i64,b:i64)->i64 {{return a+b;}}\n'
            f'@spec {{range0:0 3 range1:0 3 result:mul(x0,x1)}}\n'
            f'fn {prefix}max(a:i64,b:i64)->i64 {{return a*b;}}\n')


def generate(opts, key, text, policy='required'):
    """A refusal must identify the export name and produce no partial files."""
    src = opts.out / (key+'.gy')
    src.write_bytes(text.encode('ascii'))
    responses = {}
    for verb, ext in [('check',None),('header','.h'),('object','.obj'),('proof','.json')]:
        path = src.with_suffix(ext) if ext else None
        args = ['check','--export',src,'--json'] if not ext else [verb,src,'-o',path]
        p = run([opts.compiler,*args,'--target',opts.target], opts.out)
        info = json.loads(p.stdout)
        if p.stderr or p.returncode not in (0,1) or info.get('ok') != (p.returncode == 0):
            raise RuntimeError((key,verb,p.returncode,info,p.stderr[:300]))
        if path and path.exists() != (p.returncode == 0):
            raise RuntimeError((key,verb,'missing output or partial file'))
        responses[verb] = info
    rejected = [v for v in responses.values() if not v['ok']]
    if rejected:
        if len(rejected) != len(responses) or policy == 'required':
            raise RuntimeError((key,responses))
        denied = []
        for info in rejected:
            span = info.get('span',{})
            name = text[span.get('start',0):span.get('end',0)]
            allowed = VARS if key == 'combined' else (key,)
            if info.get('code') != 'S351' or not info.get('message') or name not in allowed:
                raise RuntimeError((key,'unexpected refusal',info))
            denied.append(name)
        if len(set(denied)) != 1:
            raise RuntimeError((key,'different name rejected by each verb',denied))
        return dict(accepted=False,name=denied[0],diagnostics=responses)
    if policy == 'forbidden':
        raise RuntimeError((key,'Windows SDK export restriction lost'))
    raw = src.with_suffix('.obj').read_bytes()
    proof = json.loads(src.with_suffix('.json').read_bytes())
    fmt = 'COFF' if opts.target == 'windows-x64' else 'ELF64'
    if proof['format'] != fmt or proof['objectBytes'] != len(raw):
        raise RuntimeError((key,'wrong object format or size'))
    symbols = [f['symbol'] for f in proof['exports']]
    if symbols != re.findall(r'\bfn (\w+)\(',text.split('fn main(')[0]):
        raise RuntimeError((key,'missing or extra exports',symbols))
    for entry in proof['exports']:
        body, at = bytes.fromhex(entry['hex']), entry['offset']
        if not body or raw[at:at+len(body)] != body:
            raise RuntimeError((key,'proof mismatch'))
    record = dict(accepted=True,symbols=symbols,headerSHA256=digest(src.with_suffix('.h')))
    if key == 'affine':
        app = opts.out/('standalone.exe' if opts.target == 'windows-x64' else 'standalone')
        p = run([opts.compiler,'build',src,'-o',app,'--target',opts.target],opts.out)
        if p.returncode or p.stderr or not json.loads(p.stdout)['ok'] or body not in app.read_bytes():
            raise RuntimeError(('standalone affine build',p.stdout,p.stderr))
        if opts.target == HOST:
            p = run([app],opts.out)
            if p.returncode or p.stderr or p.stdout.strip() != b'41':
                raise RuntimeError(('standalone affine result',p.stdout,p.stderr))
            record['standalone'] = int(p.stdout)
    return record


def examples(opts):
    def example(name):
        return (ROOT / 'examples' / (name+'.gy')).read_text('ascii')

    items = {}
    items['affine'] = generate(opts,'affine',example('affine'))
    prefix = 'image_' if opts.target == 'windows-x64' else ''
    items['neighbors'] = generate(opts,'neighbors',pair(prefix))
    if prefix:
        for name in ('min','max'):
            items[name] = generate(opts,name,unary(name),'forbidden')
    for name in RISK:
        items[name] = generate(opts,name,unary(name),'optional')
    kernels = example('premul')+'\n'+example('premultiply_rgba8')
    group = ''.join(map(unary,VARS))+kernels
    items['combined'] = generate(opts,'combined',group,'optional')
    if not items['combined']['accepted']:
        # Exclude a blanket rejection of valid SIMD/buffer declarations.
        items['kernels'] = generate(opts,'kernels',kernels)
        for name in VARS:
            items[name] = generate(opts,name,unary(name),'optional')
        if items[items['combined']['name']]['accepted']:
            raise RuntimeError('the rejected name worked on its own')
    return items


def expected_client(cxx):
    fields = ''.join(f'{n}={v}\n' for n,v in zip(FIELDS.split(),VALUES))
    return fields+'callback=34\n'+('cpp=37,11,23,17\n' if cxx else 'tag=9\n')


def kernel_call(include_scalars):
    samples = [0,1,2,3,127,128,254,255]
    rgba = [32,80,128,127,19,205,253,129]
    expected = [(v*173+127)//255 for v in samples]
    expected += [v if i%4 == 3 else (v*rgba[i//4*4+3]+127)//255 for i,v in enumerate(rgba)]
    start = ''
    if include_scalars:
        start = 'printf("%d %d %d %d ",(int)v(2),(int)j(5),(int)data(1),(int)byte_len(7));\n'
        expected = [2,5,1,7]+expected
    code = start + r'''
    __m128i samples = _mm_setr_epi16(0,1,2,3,127,128,254,255);
    __m128i result = premul(samples,_mm_set1_epi16(173),_mm_set1_epi16(128));
    uint16_t lanes[8];
    _mm_storeu_si128((__m128i *)(void *)lanes,result);
    uint8_t pixel[8] = {32,80,128,127,19,205,253,129};
    if (premultiply_rgba8(pixel,sizeof pixel)) return 2;
    for (int k=0;k<8;++k) printf("%d ",(int)lanes[k]);
    for (int k=0;k<8;++k) printf("%d%c",(int)pixel[k], k==7 ? '\n' : ' ');
    '''
    return code,' '.join(map(str,expected))+'\n'


def call(key, windows):
    if key in ('combined','kernels'):
        return kernel_call(key == 'combined')
    if key == 'neighbors':
        p = 'image_' if windows else ''
        expr, value = p+'min(2,3)+'+p+'max(2,3)', 11
    elif key == 'affine':
        expr, value = 'affine(12,3,5)', 41
    else:
        expr, value = key+'(7)', 7
    return 'printf("%d\\n",(int)('+expr+'));', str(value)+'\n'


def prepare(work, early, late, call_key, standard, windows):
    def headers(names):
        return ''.join('#include "../'+n+'.h"\n' for n in names)
    (work/'g13_before.h').write_bytes(headers(early).encode())
    (work/'g13_after.h').write_bytes(headers(late).encode())
    cxx = standard == 'c++17'
    path = work/('app.cpp' if cxx else 'app.c')
    if call_key:
        body, expected = call(call_key,windows)
        code = headers([call_key])+'#include <stdio.h>\nint main(void) {\n'+body+'\nreturn 0;\n}\n'
    elif standard == 'c23':
        code = ('#include <stdio.h>\nint main(void) { const int x=7; typeof(x) y=x;\n'
                'typeof_unqual(x) z=y; z+=2; printf("%d\\n",z); return 0; }\n')
        expected = '9\n'
    else:
        code, expected = CLIENT, expected_client(cxx)
    path.write_bytes((code+'\n'+GUARDS).encode('ascii'))
    return path,expected


def preprocessing(row, result, folder, tag, inputs):
    text = result.stdout.decode('utf8','replace')
    macros = re.findall(r'\bg13_leak_(\w+)\s*;',text)
    aliases = dict()
    for key in inputs:
        raw = (folder.parent/(key+'.h')).read_text('ascii')
        for local, replacement in re.findall(r'(?m)^#define (v|j|data|byte_len) (\w+)$',raw):
            aliases[replacement] = local
    slots = re.findall(r'(?:uint16_t\s+|unsigned\s+|uint8_t\s*\*\s*|size_t\s+)(\w+)\s*(?=\[8\]|=|,|\))',text)
    changed = {aliases[n]:n for n in slots if n in aliases}
    diagnostic = result.stderr.decode('utf8','replace')
    # Retain the application and relevant generated declarations, not system headers.
    lines = [line for line in text.splitlines() if any(word in line for word in (
        'g13_leak_', 'struct Fields', 'gyeol_a0', 'record->', 'callbacks.', 'byte_len',
        'uint16_t v[', 'unsigned j=', 'gyeol_checked_v[','gyeol_checked_j=', 'client::'))]
    (folder/(tag+'.txt')).write_bytes(('\n'.join(lines)+'\n'+diagnostic).encode('utf8'))
    row[tag] = dict(exit=result.returncode,macros=macros,renamedLocals=changed)
    if result.returncode or not text.strip():
        row['issues'].append(tag+' failed')
    if macros:
        row['issues'].append(tag+' leaked macros')
    if changed:
        row['issues'].append(tag+' changed header internals')
    if 'C4117' in diagnostic:
        row['issues'].append(tag+' ignored a reserved macro')


def consumer(opts, name, early, late, key, standard, debug):
    path = opts.out/(name+'-'+standard+('-debug' if debug else '-release'))
    path.mkdir()
    windows = opts.target == 'windows-x64'
    src, expected = prepare(path,early,late,key,standard,windows)
    row = dict(case=name,standard=standard,debug=debug,expected=expected,issues=[])
    if opts.zig:
        triple = 'x86_64-windows-gnu' if windows else 'x86_64-linux-musl'
        driver = [opts.zig,'cc','-target',triple,'-g0']
    else:
        driver = ['c++' if standard == 'c++17' else 'cc']
    flags = [*driver,'-std='+standard,'-O1']
    if debug:
        flags.append('-DGYEOL_DEBUG')
    inputs = [key] if key else early+late
    preprocessing(row,run([*flags,'-E','-P',src.name],path),path,'pp',inputs)
    if opts.cl_ep and not debug and standard in STANDARDS:
        args = ['/TP','/std:c++17'] if standard == 'c++17' else ['/TC','/std:c11']
        for extra, tag in [([],'ms-release'),(['/WX'],'ms-release-strict')]:
            cmd = [opts.cl_ep,'/nologo','/EP',*args,*extra,src.name]
            preprocessing(row,run(cmd,path),path,tag,inputs)
    unit = path/'app.o'
    built = run([*flags,'-c',src.name,'-o',unit],path)
    row['compile'] = built.returncode
    (path/'compile.log').write_bytes(built.stdout+built.stderr)
    if built.returncode or not unit.is_file():
        row['issues'].append('compile failed')
        return row
    if opts.target != HOST:
        row['execution'] = 'cross-compile only'
        return row
    # There is no Gyeol dependency in the unrelated application. For an
    # exported call, use only the object generated from this exact source.
    obj = [opts.out/(key+'.obj')] if key else []
    exe = path/('app.exe' if windows else 'app')
    linked = run([*driver,unit,*obj,'-o',exe],path)
    (path/'link.log').write_bytes(linked.stdout+linked.stderr)
    if linked.returncode or not exe.is_file():
        row['issues'].append('link failed')
        return row
    result = run([exe],path)
    row['actual'] = result.stdout.decode('ascii','replace').replace('\r\n','\n')
    row['exit'] = result.returncode
    if result.stderr:
        (path/'runtime.log').write_bytes(result.stderr)
    if result.returncode or result.stderr or row['actual'] != expected:
        row['issues'].append('unexpected execution result')
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--target',choices=['linux-x64','windows-x64'],default=HOST)
    parser.add_argument('--zig',type=Path)
    parser.add_argument('--cl-ep',type=Path,help='MSVC Release preprocessor only, Windows target')
    opts = parser.parse_args()
    if opts.target != HOST and not opts.zig:
        parser.error('cross compilation requires --zig')
    if opts.cl_ep and opts.target != 'windows-x64':
        parser.error('--cl-ep requires Windows headers')
    for name in ('compiler','out','zig','cl_ep'):
        if getattr(opts,name):
            setattr(opts,name,getattr(opts,name).resolve())
    opts.out.mkdir(parents=True)
    report = dict(host=HOST,target=opts.target,compiler=str(opts.compiler),
                  sha256=digest(opts.compiler),cases=[],ok=False,
                  driver=str(opts.zig or 'cc/c++'),msvcPreprocessor=str(opts.cl_ep or 'not requested'))
    try:
        items = report['exports'] = examples(opts)
        ab = ['affine','neighbors']
        layouts = [('control',[],[]),('first',ab,[]),('last',[],ab),
                   ('reverse',ab[::-1],[]),('between',ab[1:],ab[:1])]
        if items['combined']['accepted']:
            layouts.extend([('locals-first',['combined'],[]),('locals-last',[],['combined'])])
        for standard in (*STANDARDS,'c23'):
            for debug in (False,True):
                for name,early,late in (layouts[:1] if standard=='c23' else layouts):
                    row = consumer(opts,name,early,late,None,standard,debug)
                    report['cases'].append(row)
                    if name == 'control' and row['issues']:
                        raise RuntimeError(('header-free toolchain control failed', row))
                for key, info in items.items():
                    if not info['accepted'] or (standard=='c23' and not key.startswith('typeof')):
                        continue
                    row = consumer(opts,'call-'+key,[],[],key,standard,debug)
                    report['cases'].append(row)
        if report['sha256'] != digest(opts.compiler):
            raise RuntimeError('compiler changed during validation')
        report['ok'] = not any(r['issues'] for r in report['cases'])
    finally:
        (opts.out/'report.json').write_bytes((json.dumps(report,indent=2)+'\n').encode('ascii'))
    print(json.dumps(dict(ok=report['ok'],target=opts.target,report=str(opts.out/'report.json'),
                          failures=[(r['case'],r['standard'],r['debug']) for r in report['cases']
                                    if r['issues']])))
    return int(not report['ok'])


if __name__ == '__main__':
    raise SystemExit(main())
