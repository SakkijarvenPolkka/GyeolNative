/* Independent Windows caller for contracted integer, SIMD and byte functions.
   Ask Windows to unwind a synthetic frame using the linked image's own table. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#ifndef __cplusplus
#include <stdalign.h>
#endif
#include <string.h>
#include <stdio.h>
#include "probe.h"

static int unwind_entry(DWORD64 entry) {
    DWORD64 base = 0, establisher = 0;
    PVOID data = NULL;
    PRUNTIME_FUNCTION row = RtlLookupFunctionEntry(entry, &base, NULL);
    if (!row || base + row->BeginAddress != entry || row->EndAddress <= row->BeginAddress + 18) return 0;
    /* At each instruction boundary, only completed saves are on the stack.
       For registers not yet saved, the live value must survive unchanged. */
    const unsigned offsets[] = {0, 1, 2, 6, 12, 18};
    alignas(16) DWORD64 stack[12];
    for (unsigned i = 0; i < 12; i++) stack[i] = 0x76543210A0B0C000ULL + i;
    stack[11] = (DWORD64)(uintptr_t)&unwind_entry;
    for (unsigned i = 0; i < sizeof offsets / sizeof offsets[0]; i++) {
        unsigned at = offsets[i];
        CONTEXT frame;
        memset(&frame, 0, sizeof frame);
        frame.ContextFlags = CONTEXT_FULL;
        frame.Rsp = (DWORD64)(uintptr_t)(stack + (at < 6 ? 11 - at : 0));
        frame.Rip = entry + at;
        if (at < 1) frame.Rdi = stack[10];
        if (at < 2) frame.Rsi = stack[9];
        if (at < 12) memcpy(&frame.Xmm6, stack + 4, 16);
        if (at < 18) memcpy(&frame.Xmm7, stack + 6, 16);
        if (RtlVirtualUnwind(UNW_FLAG_NHANDLER, base, frame.Rip, row, &frame,
                             &data, &establisher, NULL)) return 0;
        if (frame.Rsp != (DWORD64)(uintptr_t)(stack + 12) || frame.Rip != stack[11] ||
            frame.Rsi != stack[9] || frame.Rdi != stack[10] ||
            memcmp(&frame.Xmm6, stack + 4, 16) || memcmp(&frame.Xmm7, stack + 6, 16)) return 0;
    }
    return 1;
}

int main(void) {
    uint8_t pcm[] = {1, 0, 0xff, 0x7f, 0x01, 0x80};
    const uint8_t expected[] = {2, 0, 0xff, 0x7f, 0, 0x80};
    if (!unwind_entry((DWORD64)(uintptr_t)&affine) ||
        !unwind_entry((DWORD64)(uintptr_t)&premul) ||
        !unwind_entry((DWORD64)(uintptr_t)&pcm_double) ||
        !unwind_entry((DWORD64)(uintptr_t)&diff32) ||
        !unwind_entry((DWORD64)(uintptr_t)&twice16) ||
        !unwind_entry((DWORD64)(uintptr_t)&delta16) ||
        !unwind_entry((DWORD64)(uintptr_t)&group16)) return 1;
    if (diff32(UINT32_MAX, 1) != UINT32_MAX - 1 || diff32(0, UINT32_MAX)) return 6;
    if (affine(12, 3, 5) != 41 || gyeol_valid_affine(INT64_MAX, 0, 0)) return 2;
    if (pcm_double(pcm, sizeof pcm) || memcmp(pcm, expected, sizeof pcm) ||
        pcm_double(NULL, 0) || pcm_double(NULL, 2) != 1) return 3;
    __m128i v = _mm_setr_epi16(0, 1, 2, 127, 128, 149, 254, 255);
    __m128i bias = _mm_set1_epi16(128);
    if (!gyeol_valid_premul(v, v, bias) || gyeol_valid_premul(v, v, v)) return 4;
    for (unsigned i = 0; i < 256; i++) {
        uint16_t result[4][8], source[8];
        __m128i scale = _mm_set1_epi16((short)i);
        __m128i deduction = _mm_set1_epi16(173);
        __m128i y[] = {premul(v, scale, bias), twice16(v), delta16(v, scale),
                       group16(v, scale, bias, deduction)};
        for (unsigned k = 0; k < 4; k++) _mm_storeu_si128((__m128i *)(void *)result[k], y[k]);
        _mm_storeu_si128((__m128i *)(void *)source, v);
        for (unsigned j = 0; j < 8; j++) {
            unsigned delta = source[j] > i ? source[j] - i : 0;
            unsigned combined = delta + 128 > 173 ? delta + 128 - 173 : 0;
            if (result[0][j] != (source[j] * i + 127) / 255 || result[1][j] != source[j] * 2 ||
                result[2][j] != delta || result[3][j] != combined) return 5;
        }
    }
    puts("{\"unwound\":7,\"positions\":6,\"vectorComparisons\":8192,\"scalar\":41,\"u32\":true,\"pcm\":true}");
    return 0;
}
