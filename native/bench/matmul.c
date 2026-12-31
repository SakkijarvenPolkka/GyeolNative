// Optional GCC control for matmul.py. The measured region includes setup,
// output initialization and a checksum of every output in every round.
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
#error "Use GCC with strict binary64 flags"
#endif
_Static_assert(FLT_RADIX == 2 && FLT_EVAL_METHOD == 0 && DBL_MANT_DIG == 53 &&
               DBL_MAX_EXP == 1024 && sizeof(double) == 8, "need binary64");
#ifdef INTEGER
// Use unsigned arithmetic to model Gyeol's low 64 bits on overflow.
typedef uint64_t value;
static value sample(int64_t x) { return (uint64_t)x * UINT64_C(4294967297); }
#else
typedef double value;
static value sample(int64_t x) { return (double)x / 32767.0; }
#endif

// Preserve the same separately callable kernel boundary for code size.
// The two input views may alias. The Gyeol writable loan is exclusive.
__attribute__((noipa))
void product(const value *a, const value *b, value *restrict c,
             int64_t m, int64_t d, int64_t n) {
    for (int64_t i = 0; i < m; ++i) {
#ifdef IKJ
        for (int64_t k = 0; k < d; ++k) {
            value x = a[i*d+k];
            for (int64_t j = 0; j < n; ++j)
                c[i*n+j] = c[i*n+j] + x*b[k*n+j];
        }
#elif defined(ROWS)
        int64_t src = i*d;
        for (int64_t j = 0; j < n; ++j) {
            int64_t base = j*d;
            value total = 0;
            for (int64_t k = 0; k < d; ++k)
                total = total + b[base+k]*a[src+k];
            c[i*n+j] = total;
        }
#else
        for (int64_t j = 0; j < n; ++j) {
            value total = 0;
            for (int64_t k = 0; k < d; ++k)
                total = total + a[i*d+k]*b[k*n+j];
            c[i*n+j] = total;
        }
#endif
    }
}

static int64_t compute(int64_t m, int64_t d, int64_t n, int64_t rounds) {
    value *a = malloc((m*d+1)*sizeof(value));
    value *b = malloc((d*n+1)*sizeof(value));
    value *c = malloc((m*n+1)*sizeof(value));
    if (!a || !b || !c) abort();
    for (int64_t i = 0; i < m*d; ++i) a[i] = sample((i*7919+137*97)%65521-32760);
#ifdef ROWS
    for (int64_t j = 0; j < n; ++j)
        for (int64_t k = 0; k < d; ++k)
            b[j*d+k] = sample(((k*n+j)*1237+137*8191)%65519-32759);
#else
    for (int64_t i = 0; i < d*n; ++i) b[i] = sample((i*1237+137*8191)%65519-32759);
#endif
    for (int64_t i = 0; i < m*n; ++i) c[i] = 0;
    uint64_t digest = UINT64_C(1469598103934665603);
    for (int64_t r = 0; r < rounds; ++r) {
        if (m*d > 0) a[r%(m*d)] = sample((r*4051+137*257)%65521-32760);
        if (r > 0) for (int64_t i = 0; i < m*n; ++i) c[i] = 0;
        product(a, b, c, m, d, n);
        for (int64_t i = 0; i < m*n; ++i) {
            uint64_t bits;
            memcpy(&bits, &c[i], sizeof(bits));
            digest = (digest ^ bits)*UINT64_C(1099511628211);
        }
    }
    free(a);
    free(b);
    free(c);
    int64_t result;
    memcpy(&result, &digest, sizeof(result));
    return result;
}
static int64_t (*volatile entry)(int64_t,int64_t,int64_t,int64_t) = compute;
int main(int argc, char **argv) {
    if (argc != 6) return 2;
    int64_t m = strtoll(argv[1], NULL, 10), d = strtoll(argv[2], NULL, 10);
    int64_t n = strtoll(argv[3], NULL, 10), rounds = strtoll(argv[4], NULL, 10);
    if (m < 0 || d < 0 || n < 0 || m > 32768 || d > 32768 || n > 32768 ||
        m*d > (1 << 24) || d*n > (1 << 24) || m*n > (1 << 24) ||
        rounds < 1 || rounds > INT32_MAX) return 2;
    int64_t warm = entry(m,d,n,rounds);
    if (!strcmp(argv[5], "check")) {
        printf("%" PRId64 "\n", warm);
        return 0;
    }
    if (strcmp(argv[5], "time")) return 2;
    int64_t start = ticks();
    int64_t result = entry(m,d,n,rounds);
    int64_t elapsed = ticks()-start;
    if (warm != result || elapsed <= 0) return 3;
    printf("%" PRId64 "\n%" PRId64 " %" PRId64 "\n", result, elapsed, frequency());
    return 0;
}
