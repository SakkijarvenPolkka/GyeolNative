"""Check public header names on both ABIs, with optional native C11/C++17 callers."""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse, json, re, sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from variants import cc, host, invoke, root, win
from link_header_pairs import compile_unit, link

# Exercise ordinary identifiers that are sensitive to preprocessor context
# or to the C language mode. Keep the fixture under the documented standards.
names = ('defined', 'typeof', 'typeof_unqual')
caller = r'''#include <stddef.h>
#include <stdint.h>
#include <emmintrin.h>
struct Prior { int affine; };
#ifdef __cplusplus
struct Other { int affine(int n) const { return n+7; } };
#endif
#define v 4
#define j 5
#define data 6
#define byte_len 7
#include "names.h"
#if defined(affine) || defined(premul) || defined(pcm_double)
#error exported name became a macro
#endif
#if v != 4 || j != 5 || data != 6 || byte_len != 7
#error caller macro changed
#endif
static int local(void) {
    int affine = 8;
    return affine;
}
int main(void) {
    const struct Prior item = {9};
    if (item.affine != 9 || local() != 8) return 1;
#ifdef __cplusplus
    const Other other{};
    if (other.affine(6) != 13) return 2;
#endif
    int64_t (*volatile identity)(int64_t) = &defined;
    int64_t (*volatile f)(int64_t,int64_t,int64_t) = &affine;
    if (identity(11) != 11 || defined(12) != 12) return 3;
    if (typeof(13) != 13 || typeof_unqual(14) != 14) return 4;
    if (affine(12,3,5) != 41 || f(12,3,5) != 41) return 5;
    if (!gyeol_valid_affine(31,31,63) || gyeol_valid_affine(32,31,63)) return 6;
    uint8_t sample[2] = {3,0};
    if (pcm_double(sample,sizeof sample) || sample[0] != 6 || sample[1]) return 7;
    const __m128i x = _mm_set1_epi16(10), k = _mm_set1_epi16(255), b = _mm_set1_epi16(128);
    if (_mm_extract_epi16(premul(x,k,b),0) != 10) return 8;
#ifdef GYEOL_DEBUG
    if (gyeol_checked_affine(12,3,5) != 41) return 9;
#endif
    return 0;
}
'''


def generate(work, target):
    work.mkdir()
    src = work/'names.gy'
    cases = [(root/'examples'/(n+'.gy')).read_text('ascii').split('fn main(')[0]
             for n in ('affine', 'premul', 'pcm_double')]
    cases.extend('@spec {range0:0 31 result:x0}\nfn '+name+'(a:i64)->i64 {return a;}\n'
                 for name in names)
    src.write_bytes('\n'.join(cases).encode('ascii'))
    invoke([cc, 'dev', 'check', '--export', src, '--json', '--target', target], work)
    ext = '.obj' if target == 'windows-x64' else '.o'
    for op, suffix in [('object', ext), ('header', '.h'), ('proof', '.json')]:
        invoke([cc, 'dev', op, src, '-o', src.with_suffix(suffix), '--target', target], work)
    header = src.with_suffix('.h').read_text('ascii')
    obj = src.with_suffix(ext)
    data = obj.read_bytes()
    rows = json.loads(src.with_suffix('.json').read_bytes())['exports']
    assert [r['symbol'] for r in rows] == ['affine', 'premul', 'pcm_double', *names]
    assert not re.search(r'(?m)^\s*#\s*(define|undef)\b', header)
    assert not re.search(r'\b(v|j|data|byte_len)\b', header)
    if target == 'windows-x64':
        assert '#if defined(_MSC_VER) && defined(GYEOL_DEBUG)\n#include <intrin.h>\n#endif' in header
    else:
        assert '#include <intrin.h>' not in header
    for row in rows:
        name, symbol = row['symbol'], row['linkSymbol']
        assert (symbol+'\0').encode('ascii') in data and f' __asm__("{symbol}");' in header
        if target == 'windows-x64' or row['inputRanges']:
            assert f'  return {symbol}(' in header and f' {name}(' in header
    return obj, len(rows)


def run(opts):
    with TemporaryDirectory(prefix='export-names-', dir=root/'build') as tmp:
        builds = {t: generate(Path(tmp)/t, t) for t in ('linux-x64','windows-x64')}
        tested = []
        if opts.msvc or opts.cc or opts.zig:
            obj, _ = builds[host]
            opts.target, opts.out = host, obj.parent
            for cpp in (False,True):
                for debug in (False,True):
                    label = ('cpp17' if cpp else 'c11')+('-debug' if debug else '-release')
                    src = opts.out/(label+('.cpp' if cpp else '.c'))
                    src.write_bytes(caller.encode('ascii'))
                    unit = src.with_suffix(obj.suffix)
                    exe = opts.out/(label+('.exe' if win else ''))
                    assert compile_unit(opts, src, unit, debug)
                    assert link(opts, cpp, unit, obj, exe, 'affine')
                    invoke([exe], opts.out)
                    tested.append(label)
        return dict(passed=sum(n for _, n in builds.values()), host=host, nativeCallers=tested)


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    mode = cli.add_mutually_exclusive_group()
    mode.add_argument('--msvc', action='store_true')
    mode.add_argument('--cc', action='store_true')
    mode.add_argument('--zig', type=Path)
    args = cli.parse_args()
    if not __debug__ or (args.msvc and not win):
        cli.error('enable assertions and use --msvc only on Windows')
    print(json.dumps(run(args)))
