/* Independent x64 C11 / C++17 layout and scalar-call oracle. */
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#ifndef __cplusplus
#include <stdalign.h>
#endif
#include "wire.h"

typedef struct WirePair {
    uint8_t tag;
    uint64_t first;
    int64_t second;
    uint32_t flags;
    uint16_t index;
    uint8_t end;
} WirePair;

static void dump(const unsigned char *p, size_t n) {
    for (size_t i = 0; i < n; ++i) printf("%02x", (unsigned)p[i]);
}

int main(void) {
    const uint64_t values[] = {
        0, 1, INT32_MAX, UINT64_C(1) << 31, (UINT64_C(1) << 31) + 1,
        UINT32_MAX, UINT64_C(1) << 32, (UINT64_C(1) << 32) + 1,
        INT64_MAX, UINT64_C(1) << 63, (UINT64_C(1) << 63) + 1, UINT64_MAX,
        UINT64_C(0x0123456789abcdef), UINT64_C(0xfedcba9876543210)
    };
    const size_t count = sizeof values / sizeof values[0];
    int64_t (*volatile mix)(int64_t, int64_t, int64_t) = &abi_mix;
    int64_t (*volatile sparse)(int64_t, int64_t, int64_t) = &abi_sparse;
    int64_t (*volatile increment)(int64_t) = &app_labs;
    if (sizeof(void *) != 8 || sizeof(size_t) != 8) return 1;
    printf("%zu %zu %zu %zu %zu %zu %zu %zu\n",
           sizeof(WirePair), alignof(WirePair), offsetof(WirePair, tag),
           offsetof(WirePair, first), offsetof(WirePair, second),
           offsetof(WirePair, flags), offsetof(WirePair, index), offsetof(WirePair, end));
    for (size_t i = 0; i < count; ++i) {
        /* Rotate the second column so each full-width value visits both fields. */
        uint64_t a = values[i], b = values[(i + 5) % count];
        uint64_t bias = (a & (UINT64_C(1) << 31)) ^ (b & (UINT64_C(3) << 31)) ^
                        ((uint64_t)INT64_MAX - 15);
        uint64_t expected = (a & ~b) ^ bias;
        int64_t x, y;
        memcpy(&x, &a, sizeof x);
        memcpy(&y, &b, sizeof y);
        if ((uint64_t)abi_sparse(x, y, -1) != bias || (uint64_t)sparse(x, y, -1) != bias) return 2;
        if ((uint64_t)abi_mix(x, y, (int64_t)bias) != expected ||
            (uint64_t)mix(x, y, (int64_t)bias) != expected) return 4;
        const uint8_t tag = (uint8_t)(i % 11);
        if (app_labs(tag) != tag + 1 || increment(tag) != tag + 1) return 3;
        unsigned char bytes[3 * sizeof(WirePair)];
        unsigned char *row = bytes + sizeof(WirePair);
        memset(bytes, 0xa5, sizeof bytes);
        row[offsetof(WirePair, tag)] = tag;
        memcpy(row + offsetof(WirePair, first), &a, sizeof a);
        memcpy(row + offsetof(WirePair, second), &b, sizeof b);
        uint32_t flags = (uint32_t)(a ^ b);
        memcpy(row + offsetof(WirePair, flags), &flags, sizeof flags);
        dump(bytes, sizeof bytes);
        putchar(' ');
        memcpy(row + offsetof(WirePair, first), &b, sizeof b);
        memcpy(row + offsetof(WirePair, second), &expected, sizeof expected);
        flags ^= UINT32_C(0x80000001);
        memcpy(row + offsetof(WirePair, flags), &flags, sizeof flags);
        row[offsetof(WirePair, tag)] = (uint8_t)(tag + 1);
        dump(bytes, sizeof bytes);
        putchar('\n');
    }
    return 0;
}
