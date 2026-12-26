/* MSVC only. The host owns these declarations before seeing the generated header. */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <emmintrin.h>
#ifndef __cplusplus
#include <stdalign.h>
#endif

typedef int64_t (*Scalar)(int64_t, int64_t, int64_t);
Scalar peer_scalar(void);
struct Callbacks {
    Scalar affine, defined;
    uint32_t (*v)(uint32_t, uint32_t);
    __m128i (*j)(__m128i, __m128i);
    int64_t (*data)(int64_t);
    int64_t (*byte_len)(int64_t);
    __m128i (*multiply)(__m128i, __m128i, __m128i);
    int (*pcm)(uint8_t *, size_t);
};

#ifdef __cplusplus
struct Host {
    int affine(int x) const { return x - 13; }
    int defined(int x) const { return x + 17; }
};
#endif

#include "msvc_fastfail.h"
#if !defined(_MSC_VER) || defined(__clang__) || !defined(_M_X64)
#error Requires Microsoft cl.exe targeting x64
#endif

#define SPELL_TOKENS_RAW(x) #x
#define SPELL_TOKENS(x) SPELL_TOKENS_RAW(x)
static int locals(void) {
    int affine = 1, defined = 2, v = 3, j = 4, data = 5, byte_len = 6;
    if (strcmp(SPELL_TOKENS(affine defined v j data byte_len), "affine defined v j data byte_len")) return 0;
    return affine + defined + v + j + data + byte_len;
}

/* Windows must unwind the real linked adapter at the return from its leaf.
   The address of a header forwarding function need not be that adapter. */
static int unwind(const char *pair, DWORD64 image) {
    char *end;
    DWORD64 start = strtoul(pair, &end, 16);
    if (*end != '/') return 0;
    DWORD64 pc = image + strtoul(end + 1, &end, 16);
    DWORD64 base = 0, establisher = 0;
    PVOID handler = NULL;
    PRUNTIME_FUNCTION row = RtlLookupFunctionEntry(pc, &base, NULL);
    if (*end || !row || base != image || row->BeginAddress != start ||
        pc <= image + start || pc >= image + row->EndAddress) return 0;

    /* P36 x64 frame: home, two XMM saves, padding, RSI, RDI, return PC. */
    alignas(16) DWORD64 stack[12];
    for (unsigned i = 0; i < 12; ++i) stack[i] = (pc << 8) ^ (0x12340000u + i);
    stack[11] = (DWORD64)(uintptr_t)&unwind;
    CONTEXT frame;
    memset(&frame, 0, sizeof frame);
    frame.ContextFlags = CONTEXT_FULL;
    frame.Rsp = (DWORD64)(uintptr_t)stack;
    frame.Rip = pc;
    if (RtlVirtualUnwind(UNW_FLAG_NHANDLER, base, pc, row, &frame,
                         &handler, &establisher, NULL)) return 0;
    return frame.Rip == stack[11] && frame.Rsp == (DWORD64)(uintptr_t)(stack + 12) &&
           frame.Rdi == stack[10] && frame.Rsi == stack[9] &&
           !memcmp(&frame.Xmm6, stack + 4, 16) && !memcmp(&frame.Xmm7, stack + 6, 16);
}

int main(int argc, char **argv) {
    volatile struct Callbacks cb = {&affine, &defined, &v, &j, &data, &byte_len, &premul, &pcm_double};
    if (argc == 3) {
        int64_t x = strtoll(argv[2], NULL, 10);
        if (!strcmp(argv[1], "affine")) return cb.affine(x, 2, 3) == 65 ? 0 : 2;
        if (!strcmp(argv[1], "defined")) return cb.defined(x, 2, 5) == 44 ? 0 : 2;
        return 1;
    }
    if (argc < 2 || locals() != 21) return 3;
#ifdef __cplusplus
    Host host;
    if (host.affine(30) != 17 || host.defined(10) != 27) return 4;
#endif
    Scalar volatile peer = peer_scalar();
    if (peer(9, 5, 3) != 48) return 10;
    DWORD64 image = (DWORD64)(uintptr_t)GetModuleHandleW(NULL);
    for (int i = 1; i < argc; ++i)
        if (!unwind(argv[i], image)) return 10 + i;

    if (cb.affine(12, 3, 5) != 41 || cb.defined(11, 2, 5) != 40) return 5;
    if (cb.data(INT64_C(4294967297)) != INT64_C(4294967298) ||
        cb.byte_len(-INT64_C(2147483649)) != -INT64_C(2147483650)) return 6;
    if (cb.v(UINT32_MAX, 9) != UINT32_MAX - 9 || cb.v(1, 2) != 0) return 7;
    uint8_t pcm[] = {1, 0, 255, 127, 1, 128};
    const uint8_t expected[] = {2, 0, 255, 127, 0, 128};
    if (cb.pcm(pcm, sizeof pcm) || memcmp(pcm, expected, sizeof pcm)) return 8;
    __m128i input = _mm_setr_epi16(0, 1, 2, 17, 127, 149, 254, 255);
    __m128i scale = _mm_set1_epi16(6);
    uint16_t original[8], difference[8], product[8];
    _mm_storeu_si128((__m128i *)(void *)original, input);
    _mm_storeu_si128((__m128i *)(void *)difference, cb.j(input, scale));
    _mm_storeu_si128((__m128i *)(void *)product, cb.multiply(input, scale, _mm_set1_epi16(128)));
    for (int k = 0; k < 8; ++k) {
        int x = original[k];
        if (difference[k] != (x > 6 ? x - 6 : 0) || product[k] != (x * 6 + 127) / 255) return 9;
    }
    printf("{\"unwound\":%d,\"affinePointerRVA\":%llu,\"peerPointerRVA\":%llu}\n",
           argc - 1, (unsigned long long)((uintptr_t)cb.affine - image),
           (unsigned long long)((uintptr_t)peer - image));
    return 0;
}
