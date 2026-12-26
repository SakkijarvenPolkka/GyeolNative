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

/* Test the public source addresses independently of the unwind table.
   Volatile pointers keep indirect calls live under optimization. */
static int check_public_pointers(void) {
    int64_t (*volatile scalar)(int64_t, int64_t, int64_t) = &affine;
    uint32_t (*volatile diff)(uint32_t, uint32_t) = &diff32;
    int (*volatile bytes)(uint8_t *, size_t) = &pcm_double;
    __m128i (*volatile one)(__m128i) = &twice16;
    __m128i (*volatile two)(__m128i, __m128i) = &delta16;
    __m128i (*volatile three)(__m128i, __m128i, __m128i) = &premul;
    __m128i (*volatile four)(__m128i, __m128i, __m128i, __m128i) = &group16;
    uint8_t sample[] = {3, 0};
    const __m128i x = _mm_set1_epi16(10), y = _mm_set1_epi16(3);
    const __m128i bias = _mm_set1_epi16(128);
    return scalar(12, 3, 5) == 41 && diff(9, 2) == 7 &&
        !bytes(sample, sizeof sample) && sample[0] == 6 && !sample[1] &&
        _mm_extract_epi16(one(x), 0) == 20 && _mm_extract_epi16(two(x, y), 0) == 7 &&
        _mm_extract_epi16(three(x, _mm_set1_epi16(255), bias), 0) == 10 &&
        _mm_extract_epi16(four(x, y, bias, _mm_set1_epi16(64)), 0) == 71;
}

int main(void) {
    uint8_t pcm[] = {1, 0, 0xff, 0x7f, 0x01, 0x80};
    const uint8_t expected[] = {2, 0, 0xff, 0x7f, 0, 0x80};
    /* RtlVirtualUnwind needs the actual adapter PC. Native MSVC takes
       the address of a local public wrapper, so name the checked adapter
       from the independently parsed proof in that branch. */
    const DWORD64 adapters[] = {
#if defined(_MSC_VER) && !defined(__clang__)
#include "probe_entries.inc"
#else
        (DWORD64)(uintptr_t)&affine, (DWORD64)(uintptr_t)&premul,
        (DWORD64)(uintptr_t)&pcm_double, (DWORD64)(uintptr_t)&diff32,
        (DWORD64)(uintptr_t)&twice16, (DWORD64)(uintptr_t)&delta16,
        (DWORD64)(uintptr_t)&group16
#endif
    };
    if (sizeof adapters / sizeof adapters[0] != 7) return 1;
    for (unsigned i = 0; i < sizeof adapters / sizeof adapters[0]; ++i)
        if (!unwind_entry(adapters[i])) return 1;
    if (!check_public_pointers()) return 7;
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
    puts("{\"unwound\":7,\"positions\":6,\"functionPointers\":7,\"vectorComparisons\":8192,\"scalar\":41,\"u32\":true,\"pcm\":true}");
    return 0;
}
