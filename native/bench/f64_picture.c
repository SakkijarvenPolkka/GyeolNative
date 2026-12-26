// Build with -O2 -ffp-contract=off. Keep each binary64 rounding point.
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include <float.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#include <windows.h>
static int64_t ticks(void) {
    LARGE_INTEGER n;
    if (!QueryPerformanceCounter(&n)) abort();
    return n.QuadPart;
}
static int64_t frequency(void) {
    LARGE_INTEGER n;
    if (!QueryPerformanceFrequency(&n)) abort();
    return n.QuadPart;
}
#else
#include <time.h>
static int64_t ticks(void) {
    struct timespec n;
    if (clock_gettime(CLOCK_MONOTONIC, &n)) abort();
    return (int64_t)n.tv_sec * 1000000000 + n.tv_nsec;
}
static int64_t frequency(void) { return 1000000000; }
#endif

_Static_assert(FLT_RADIX == 2 && DBL_MANT_DIG == 53 && DBL_MAX_EXP == 1024
               && FLT_EVAL_METHOD == 0, "need binary64 arithmetic");

static int64_t escape_count(double cx, double cy, int64_t limit) {
    double x = 0, y = 0, xx = 0, yy = 0;
    int64_t k = 0;
    while (k < limit && xx + yy <= 4.0) {
        y = (x + x) * y + cy;
        x = xx - yy + cx;
        xx = x * x;
        yy = y * y;
        ++k;
    }
    return k;
}

static int64_t shade(double x, double y) {
    double depth = 1.0 - x*x - y*y;
    if (depth <= 0.0) return 0;
    double light = x*0.36 - y*0.48 + sqrt(depth)*0.8;
    if (light <= 0.0) return 16;
    return 16 + (int64_t)(239.0 * light);
}

static uint8_t *paint(int64_t w, int64_t h, int64_t limit, int64_t scene) {
    uint8_t *pixels = calloc((size_t)(w*h), 1);
    if (!pixels) abort();
    double scale = 3.2 / (double)w;
    for (int64_t row = 0; row < h; ++row) {
        double dy = (double)row + 0.5 - (double)h * 0.5;
        for (int64_t col = 0; col < w; ++col) {
            double px = (double)col + 0.5;
            pixels[row*w+col] = (uint8_t)(scene == 0
                ? escape_count(px*scale-2.2, dy*scale, limit)
                : shade((2.0*px-(double)w)/(double)h, 2.0*dy/(double)h));
        }
    }
    return pixels;
}

static uint32_t fingerprint(const uint8_t *pixels, int64_t n) {
    uint32_t hash = 2166136261u;
    for (int64_t i = 0; i < n; ++i) hash = (hash ^ pixels[i]) * 16777619u;
    return hash;
}

int main(int argc, char **argv) {
    if (argc != 6) return 2;
    int64_t w = strtol(argv[1], NULL, 10), h = strtol(argv[2], NULL, 10);
    int64_t limit = strtol(argv[3], NULL, 10), scene = strtol(argv[4], NULL, 10);
    int timed = atoi(argv[5]);
    if (w < 1 || w > 4096 || h < 1 || h > 4096 || limit < 1 || limit > 255 ||
        (scene != 0 && scene != 1)) return 2;
    uint8_t *pixels = paint(w, h, limit, scene);
    if (!timed) {
#ifdef _WIN32
        if (_setmode(_fileno(stdout), _O_BINARY) == -1) return 3;
#endif
        if (fwrite(pixels, 1, (size_t)(w*h), stdout) != (size_t)(w*h)) return 4;
        free(pixels);
        return 0;
    }
    // Match --timed: one silent warmup and a second complete invocation.
    uint32_t warm = fingerprint(pixels, w*h);
    free(pixels);
    int64_t start = ticks();
    pixels = paint(w, h, limit, scene);
    uint32_t measured = fingerprint(pixels, w*h);
    int64_t end = ticks();
    free(pixels);
    if (measured != warm) return 5;
    printf("%u\n%lld %lld\n", (unsigned)measured, (long long)(end-start),
           (long long)frequency());
    return 0;
}
