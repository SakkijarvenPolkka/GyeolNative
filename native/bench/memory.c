// Match Gyeol --timed: run once to warm up the memory, once to measure.
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <windows.h>
static int64_t clock_ticks(void) {
    LARGE_INTEGER x;
    if (!QueryPerformanceCounter(&x)) abort();
    return x.QuadPart;
}
static int64_t frequency(void) {
    LARGE_INTEGER x;
    if (!QueryPerformanceFrequency(&x)) abort();
    return x.QuadPart;
}
#else
#include <time.h>
static int64_t clock_ticks(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return (int64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}
static int64_t frequency(void) { return 1000000000; }
#endif

static int64_t sum(const uint8_t *src, size_t n) {
    int64_t total = 0;
    for (size_t i = 0; i < n; ++i) total += src[i];
    return total;
}
static int64_t sum_while(const uint8_t *src, size_t n) {
    int64_t total = 0;
    size_t i = 0;
    while (i < n) {
        total += src[i];
        ++i;
    }
    return total;
}
static int64_t transform(uint8_t *dst, size_t n, const uint8_t *src, size_t len) {
    int64_t total = 0;
    for (size_t i = 0; i < n; ++i) {
        if (i >= len) abort();
        dst[i] = (uint8_t)((src[i] + (i & 31)) & 255);
        total += dst[i];
    }
    return total;
}

static int64_t checksum(const uint8_t *src, size_t n) {
    uint32_t h = 2166136261u;
    for (size_t i = 0; i < n; ++i) h = (h ^ src[i]) * 16777619u;
    return h;
}

static int64_t find(const uint8_t *src, size_t n, uint8_t value) {
    for (size_t i = 0; i < n; ++i) if (src[i] == value) return (int64_t)i;
    return -1;
}

static int64_t below(const uint8_t *src, size_t n, int64_t limit) {
    int64_t count = 0;
    for (size_t i = 0; i < n; ++i) if (src[i] < limit) ++count;
    return count;
}
static int64_t scan(const uint8_t *src, size_t n, int64_t limit) {
    size_t i = 0;
    while (i < n) {
        if (src[i] >= limit) break;
        ++i;
    }
    return (int64_t)i;
}
static int64_t prefix(const uint8_t *src, size_t n, int64_t limit) {
    int64_t z = 0;
    for (size_t i = 0; i < n; ++i) {
        int v = src[i];
        if (v > limit) return z;
        z += v;
    }
    return -1;
}
static int64_t residual(const uint8_t *src, size_t n) {
    int64_t score = 0;
    for (size_t i = 0; i < n; ++i) {
        int v = src[i];
        score += v < 128 ? v : 256-v;
    }
    return score;
}
static int64_t selected(const uint8_t *src, size_t n) {
    int64_t z = 0;
    for (size_t i = 0; i < n; ++i) {
        int v = src[i];
        if ((v & 7) == 0) continue;
        z += v;
    }
    return z;
}
static int64_t crossings(const uint8_t *src, size_t n, int64_t limit) {
    int64_t z = 0;
    for (size_t i = 0; i < n; ++i) {
        if (i+1 < n && src[i] < limit && src[i+1] >= limit) ++z;
    }
    return z;
}

static int64_t run(uint8_t *src, uint8_t *dst, size_t n, int rounds, int mode) {
    memset(src, 0, n);
    for (size_t i = 0; i < n; ++i) src[i] = (uint8_t)((37*i + (i >> 3)) & 255);
    int64_t total = 0;
    // One volatile length read per traversal prevents hoisting an entire
    // reduction out of the repeat loop. All byte accesses stay ordinary.
    volatile size_t length = n;
    if (mode == 0) {
        for (int r = 0; r < rounds; ++r) total += sum(src, length);
    } else if (mode == 1) {
        memset(dst, 0, n);
        // Keep all stores observable to the next call. Only the pointer
        // read is volatile. The compiler can vectorize the transform.
        int64_t (*volatile pass)(uint8_t *,size_t,const uint8_t *,size_t) = transform;
        for (int r = 0; r < rounds; ++r) total += pass(dst, length, src, n);
    } else if (mode == 2) {
        for (int r = 0; r < rounds; ++r) total += checksum(src, length);
    } else if (mode == 4) {
        for (int r = 0; r < rounds; ++r) total += sum_while(src, length);
    } else if (mode == 5) {
        for (int r = 0; r < rounds; ++r) total += below(src, length, 64+(n&127));
    } else if (mode == 8) {
        for (int r = 0; r < rounds; ++r) total += residual(src, length);
    } else if (mode == 9) {
        for (int r = 0; r < rounds; ++r) total += selected(src, length);
    } else if (mode == 10) {
        for (int r = 0; r < rounds; ++r) total += crossings(src, length, 64+(n&127));
    } else {
        for (size_t i = 0; i < n; ++i) src[i] &= 127;
        if (mode == 6) {
            for (int r = 0; r < rounds; ++r) total += scan(src, length, 128);
        } else if (mode == 7) {
            src[n/2] = 255;
            for (int r = 0; r < rounds; ++r) total += prefix(src, length, 127);
        } else {
            src[n-1] = 255;
            for (int r = 0; r < rounds; ++r) total += find(src, length, 255);
        }
    }
    return total;
}

int main(int argc, char **argv) {
    if (argc != 4) return 2;
    size_t n = (size_t)strtoul(argv[1], NULL, 10);
    int rounds = atoi(argv[2]), mode = atoi(argv[3]);
    if (!n || n > 16000000 || rounds < 1 || rounds > 1000 || mode < 0 || mode > 10) return 2;
    uint8_t *src = malloc(n), *dst = mode == 1 ? malloc(n) : NULL;
    if (!src || (mode == 1 && !dst)) return 3;
    volatile int64_t warm = run(src, dst, n, rounds, mode);
    int64_t start = clock_ticks();
    int64_t measured = run(src, dst, n, rounds, mode);
    int64_t end = clock_ticks();
    if (measured != warm) return 4;
    if (mode == 1) {
        for (size_t i = 0; i < n; ++i) {
            if (dst[i] != (uint8_t)(37*i + i/8 + i%32)) return 5;
        }
    }
    printf("%lld\n%lld %lld\n", (long long)measured,
           (long long)(end - start), (long long)frequency());
    free(dst);
    free(src);
    return 0;
}
