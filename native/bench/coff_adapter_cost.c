/* Optional Windows caller for the adapter cost benchmark. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <string.h>
#include "profiles.h"
#include "distances.h"

typedef uint64_t (*batch)(uint64_t, uint8_t *, uint64_t);
struct probe { batch run; const unsigned char *site; uintptr_t entry; };
#define DECLARE(k, v) extern uint64_t run_##k##_##v(uint64_t, uint8_t *, uint64_t); \
                      extern const unsigned char site_##k##_##v[];
EACH_BATCH(DECLARE)
#define ROW(k, v) {run_##k##_##v, site_##k##_##v, (uintptr_t)&k},
__declspec(dllexport) const struct probe probes[] = { EACH_BATCH(ROW) };

extern unsigned changed_registers(uint8_t *, int);

/* At the nested CALL, ask Windows to unwind the real linked entry on a
   synthetic stack. Return the frame depth excluding the outer return PC. */
__declspec(dllexport) int frame_depth(uintptr_t entry, unsigned bytes, unsigned at) {
    DWORD64 base = 0, establisher = 0;
    PVOID data = NULL;
    PRUNTIME_FUNCTION row = RtlLookupFunctionEntry(entry, &base, NULL);
    if (!row || base + row->BeginAddress != entry ||
        row->EndAddress - row->BeginAddress != bytes || at >= bytes) return -1;
    _Alignas(16) DWORD64 stack[32];
    for (unsigned i = 0; i < 32; i++) stack[i] = 0x1000 + i;
    CONTEXT c = {0};
    c.ContextFlags = CONTEXT_FULL;
    c.Rsp = (DWORD64)(uintptr_t)stack;
    c.Rip = entry + at;
    if (RtlVirtualUnwind(UNW_FLAG_NHANDLER, base, c.Rip, row, &c,
                         &data, &establisher, NULL)) return -1;
    DWORD64 used = c.Rsp - (DWORD64)(uintptr_t)stack;
    if (used < 8 || used > sizeof stack || used % 8 || c.Rip != stack[used/8 - 1]) return -1;
    return (int)used - 8;
}

/* Use the generated C header as an independent caller before timing. */
__declspec(dllexport) int check_examples(unsigned *masks, uintptr_t *rgba_entry) {
    *rgba_entry = (uintptr_t)&premultiply_rgba8;
    for (int x = 0; x < 32; x++)
        for (int y = 0; y < 32; y++)
            for (int z = 0; z < 64; z++)
                if (!gyeol_valid_affine(x,y,z) || affine(x,y,z) != x*y+z) return 1;
    for (int i = 0; i < 256; i++) {
        for (int j = 0; j < 256; j += 8) {
            uint16_t source[8], result[8];
            for (int k = 0; k < 8; k++) source[k] = (uint16_t)(j+k);
            __m128i x = _mm_loadu_si128((const __m128i *)(const void *)source);
            __m128i y = _mm_set1_epi16((short)i), bias = _mm_set1_epi16(128);
            if (!gyeol_valid_premul(x,y,bias)) return 2;
            _mm_storeu_si128((__m128i *)(void *)result, premul(x,y,bias));
            for (int k = 0; k < 8; k++)
                if (result[k] != ((j+k)*i+127)/255) return 3;
        }
    }
    uint8_t original[16], pixels[16];
    for (int k = 0; k < 16; k++) original[k] = (uint8_t)(1 + 13*k);
    if (swap_components(NULL,0) || swap_components(NULL,4) != 1 ||
        swap_components(original,3) != 1) return 4;
    for (int raw = 0; raw < 2; raw++) {
        memcpy(pixels, original, sizeof pixels);
        masks[raw] = changed_registers(pixels, raw);
        for (int k = 0; k < 16; k++) {
            unsigned expected = k%4 == 3 ? original[k] :
                (original[k] * original[k|3] + 127u)/255;
            if (pixels[k] != expected) return 5;
        }
    }
    return 0;
}
