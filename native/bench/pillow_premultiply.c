/* Compare Pillow's rgbA2rgba with the Gyeol kernel generated from
   pillow_premultiply.gy, then time both on whole rows.

   pillow_row and its two macros are copied from Pillow 13.0.0,
   src/libImaging/Convert.c and ImagingUtils.h:
     Copyright (c) 1997-2011 by Secret Labs AB
     Copyright (c) 1995-2011 by Fredrik Lundh and contributors
     Copyright (c) 2010 by Jeffrey 'Alex' Clark and contributors
   Used under the MIT-CMU license. Permission to use, copy, modify and
   distribute this software and its documentation for any purpose and
   without fee is hereby granted, provided that the above copyright notice
   appears in all copies, and that both that copyright notice and this
   permission notice appear in supporting documentation, and that the name
   of Secret Labs AB or the author not be used in advertising or publicity
   pertaining to distribution of the software without specific, written
   prior permission. SECRET LABS AB AND THE AUTHOR DISCLAIM ALL WARRANTIES
   WITH REGARD TO THIS SOFTWARE, INCLUDING ALL IMPLIED WARRANTIES OF
   MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL SECRET LABS AB OR THE
   AUTHOR BE LIABLE FOR ANY SPECIAL, INDIRECT OR CONSEQUENTIAL DAMAGES OR
   ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS,
   WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION,
   ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS
   SOFTWARE. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "pillow_premultiply.h"

typedef unsigned char UINT8;
#define SHIFTFORDIV255(a) ((((a) >> 8) + a) >> 8)
#define MULDIV255(a, b, tmp) (tmp = (a) * (b) + 128, SHIFTFORDIV255(tmp))

static void pillow_row(UINT8 *out, const UINT8 *in, int xsize) {
    int x;
    unsigned int alpha, tmp;
    for (x = 0; x < xsize; x++) {
        alpha = in[3];
        *out++ = MULDIV255(*in++, alpha, tmp);
        *out++ = MULDIV255(*in++, alpha, tmp);
        *out++ = MULDIV255(*in++, alpha, tmp);
        *out++ = *in++;
    }
}

/* What the patched Pillow runs: the kernel works in place, so copy first. */
static void gyeol_row(UINT8 *out, const UINT8 *in, int xsize) {
    memcpy(out, in, (size_t)xsize * 4);
    if (gy_premultiply(out, (size_t)xsize * 4)) abort();
}

/* The same arithmetic with SSE2 intrinsics, the usual way to speed this up
   in C. It separates the effect of SIMD from the effect of Gyeol. */
static __m128i sse2_half(__m128i p) {
    const __m128i keep = _mm_set1_epi64x(0x00ff000000000000);
    __m128i a = _mm_shufflehi_epi16(_mm_shufflelo_epi16(p, 0xff), 0xff);
    __m128i t = _mm_add_epi16(_mm_mullo_epi16(p, _mm_or_si128(a, keep)), _mm_set1_epi16(128));
    return _mm_srli_epi16(_mm_add_epi16(_mm_srli_epi16(t, 8), t), 8);
}
static void sse2_row(UINT8 *out, const UINT8 *in, int xsize) {
    const __m128i zero = _mm_setzero_si128();
    int x = 0;
    for (; x + 4 <= xsize; x += 4, in += 16, out += 16) {
        __m128i p = _mm_loadu_si128((const __m128i *)in);
        _mm_storeu_si128((__m128i *)out,
                         _mm_packus_epi16(sse2_half(_mm_unpacklo_epi8(p, zero)),
                                          sse2_half(_mm_unpackhi_epi8(p, zero))));
    }
    pillow_row(out, in, xsize - x);
}

typedef void (*row_fn)(UINT8 *, const UINT8 *, int);
static const struct { const char *name; row_fn fn; } ROWS[] = {
    {"pillow", pillow_row}, {"gyeol", gyeol_row}, {"sse2_c", sse2_row}};
enum { KINDS = 3, GUARD = 32 };

static unsigned long long checked;
static void compare(const UINT8 *in, int n) {
    static UINT8 want[8192], got[8192 + GUARD];
    pillow_row(want, in, n);
    for (int i = 0; i < n * 4; i++) {
        /* Integer definition of round(c*a/255); 255 is odd, so no ties. */
        int a = in[i | 3], exact = (i & 3) == 3 ? a : (2 * in[i] * a + 255) / 510;
        if (want[i] != exact) { printf("pillow differs from definition\n"); exit(1); }
    }
    for (int k = 1; k < KINDS; k++) {
        memset(got, 0xA5, sizeof got);
        ROWS[k].fn(got, in, n);
        for (int i = 0; i < n * 4 + GUARD; i++) {
            if (got[i] != (i < n * 4 ? want[i] : 0xA5)) {
                printf("%s: pixels=%d byte=%d got=%d want=%d\n", ROWS[k].name, n, i, got[i],
                       i < n * 4 ? want[i] : 0xA5);
                exit(1);
            }
        }
    }
    checked++;
}

static double now(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1e9 + t.tv_nsec;
}
static int ascending(const void *a, const void *b) {
    double x = *(const double *)a, y = *(const double *)b;
    return (x > y) - (x < y);
}

int main(int argc, char **argv) {
    int samples = argc > 1 ? atoi(argv[1]) : 0;
    UINT8 in[2048 * 4];
    /* Every (c, a) pair in every byte position of the 16-byte loop (4..7
       pixels adds each tail). The other colors differ so lanes cannot mix. */
    for (int n = 4; n < 8; n++)
        for (int c = 0; c < 256; c++)
            for (int a = 0; a < 256; a++) {
                for (int i = 0; i < n * 4; i++)
                    in[i] = (UINT8)((i & 3) == 3 ? a + (i >> 2) * 37 : c + (i & 3) * 85 + (i >> 2) * 59);
                compare(in, n);
            }
    srand(1);
    for (int n = 0; n <= 2048; n++) {
        for (int i = 0; i < n * 4; i++) in[i] = (UINT8)(rand() >> 7);
        compare(in, n);
    }
    printf("{\"rowsCompared\":%llu", checked);
    if (samples > 0) {
        static const int widths[] = {16, 256, 1920, 3840};
        static UINT8 src[3840 * 4], dst[3840 * 4];
        double *t = malloc((size_t)samples * KINDS * sizeof *t);
        volatile row_fn call;
        for (int i = 0; i < (int)sizeof src; i++) src[i] = (UINT8)(rand() >> 7);
        printf(",\"nsPerPixel\":{");
        for (int w = 0; w < 4; w++) {
            int n = widths[w], loops = 4000000 / n;
            for (int s = -1; s < samples; s++)
                for (int j = 0; j < KINDS; j++) {
                    int k = (j + s + 1) % KINDS;
                    call = ROWS[k].fn;
                    double start = now();
                    for (int r = 0; r < loops; r++) call(dst, src, n);
                    double ns = (now() - start) / loops / n;
                    if (s >= 0) t[k * samples + s] = ns;
                }
            printf("%s\"%d\":{", w ? "," : "", n);
            for (int k = 0; k < KINDS; k++) {
                qsort(t + k * samples, samples, sizeof *t, ascending);
                printf("%s\"%s\":%.4f", k ? "," : "", ROWS[k].name, t[k * samples + samples / 2]);
            }
            printf("}");
        }
        printf("}");
    }
    printf("}\n");
    return 0;
}
