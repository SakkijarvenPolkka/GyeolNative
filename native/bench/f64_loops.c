// Ordered binary64 control. Compile one loop and one fixed extent per image.
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include <float.h>
#include <inttypes.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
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
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return (int64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}
static int64_t frequency(void) { return 1000000000; }
#endif

#if !defined(__GNUC__) || defined(__clang__) || defined(__FAST_MATH__) || defined(__FMA__)
#error "Use the strict x86-64 control flags in f64_loops.py"
#endif
_Static_assert(FLT_RADIX == 2 && FLT_EVAL_METHOD == 0 && DBL_MANT_DIG == 53
               && DBL_MAX_EXP == 1024 && sizeof(double) == 8, "need binary64");
_Static_assert(ELEMENTS > 0 && ELEMENTS <= 2048, "invalid fixed extent");
#if (defined(SUM_LOOP) + defined(DOT_LOOP) + defined(POLYNOMIAL_LOOP) + \
     defined(RECURRENCE_LOOP) + defined(OSCILLATOR_LOOP)) != 1
#error "Select exactly one loop"
#endif

static int64_t compute(int64_t rounds, int64_t seed) {
#if defined(SUM_LOOP) || defined(DOT_LOOP) || defined(POLYNOMIAL_LOOP)
    double values[ELEMENTS];
    for (int64_t i = 0; i < ELEMENTS; ++i)
        values[i] = (double)((i*7919 + seed*97)%65521 - 32760)/32767.0;
#endif
#ifdef DOT_LOOP
    double weights[ELEMENTS];
    for (int64_t i = 0; i < ELEMENTS; ++i)
        weights[i] = (double)((i*1237 + seed*8191)%65519 - 32759)/32767.0;
#endif
    uint64_t digest = UINT64_C(1469598103934665603);
    for (int64_t r = 0; r < rounds; ++r) {
        double input = (double)((r*4051 + seed*257)%65521 - 32760)/32767.0;
        double total = 0.0;
#if defined(SUM_LOOP) || defined(DOT_LOOP) || defined(POLYNOMIAL_LOOP)
        values[r%ELEMENTS] = input;
#endif
#ifdef SUM_LOOP
        // Ordinary and intrinsic Gyeol sums share this exact same C executable.
        for (int64_t i = 0; i < ELEMENTS; ++i) total += values[i];
#elif defined(DOT_LOOP)
        for (int64_t i = 0; i < ELEMENTS; ++i) total += values[i]*weights[i];
#elif defined(POLYNOMIAL_LOOP)
        for (int64_t i = 0; i < ELEMENTS; ++i) {
            double x = values[i];
            total += ((x*0.31 - 0.17)*x + 0.5)*x - 0.01;
        }
#elif defined(RECURRENCE_LOOP)
        double bias = input*0.003;
        total = input;
        for (int64_t i = 0; i < ELEMENTS; ++i) total = total*0.998271 + bias;
#elif defined(OSCILLATOR_LOOP)
        double x = input, v = 0.25;
        for (int64_t i = 0; i < ELEMENTS; ++i) {
            v = (v - x*0.015625)*0.9993;
            x = x + v*0.015625;
        }
        total = x + v;
#endif
        uint64_t bits;
        memcpy(&bits, &total, sizeof(bits));
        digest = (digest ^ bits)*UINT64_C(1099511628211);
    }
    int64_t result;
    memcpy(&result, &digest, sizeof(result));
    return result;
}

// A volatile *entry* forces both invocations, with no volatile data in the loop.
static int64_t (*volatile entry)(int64_t, int64_t) = compute;
int main(int argc, char **argv) {
    if (argc != 4) return 2;
    int64_t rounds = strtoll(argv[1], NULL, 10), seed = strtoll(argv[2], NULL, 10);
    if (rounds < 1 || rounds > INT32_MAX || seed < 0 || seed > INT32_MAX) return 2;
    int64_t warm = entry(rounds, seed);
    if (!strcmp(argv[3], "check")) {
        printf("%" PRId64 "\n", warm);
        return 0;
    }
    if (strcmp(argv[3], "time")) return 2;
    int64_t start = ticks();
    int64_t result = entry(rounds, seed);
    int64_t elapsed = ticks() - start;
    if (warm != result || elapsed <= 0) return 3;
    printf("%" PRId64 "\n%" PRId64 " %" PRId64 "\n", result, elapsed, frequency());
    return 0;
}
