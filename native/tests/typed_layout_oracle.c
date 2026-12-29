/* Independent C11 reference. Each input is a signed store operand followed
 * by three records in hex. Copy only the named member, never C padding. */
#include <inttypes.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef struct {
    uint8_t tag;
    uint16_t flags;
    uint32_t length;
    int64_t next;
} Header;

typedef struct {
    int64_t next;
    uint8_t reserved[121];
    uint8_t tag;
    uint32_t length;
    uint16_t flags;
} Sparse;

static int read_bytes(unsigned char *p, size_t n) {
    for (size_t i = 0; i < n; ++i) {
        unsigned b;
        if (scanf("%2x", &b) != 1) return 0;
        p[i] = (unsigned char)b;
    }
    return 1;
}

static void dump(const unsigned char *p, size_t n) {
    for (size_t i = 0; i < n; ++i) printf("%02x", (unsigned)p[i]);
    putchar('\n');
}

#define PROBE(T, member) do {                                                  \
    if (strcmp(argv[1], #T) || strcmp(argv[2], #member)) break;                \
    T row;                                                                     \
    unsigned char bytes[3 * sizeof(T)];                                        \
    unsigned char *ptr = bytes + sizeof(T) + offsetof(T, member);               \
    printf("%zu %zu %zu %zu\n", sizeof(T), _Alignof(T),                       \
           offsetof(T, member), sizeof row.member);                            \
    int64_t value;                                                             \
    while (scanf("%" SCNd64, &value) == 1) {                                   \
        if (!read_bytes(bytes, sizeof bytes)) return 2;                         \
        memcpy(&row.member, ptr, sizeof row.member);                           \
        printf("%" PRId64 " ", (int64_t)row.member);                           \
        row.member = value;                                                    \
        memcpy(ptr, &row.member, sizeof row.member);                           \
        dump(bytes, sizeof bytes);                                             \
    }                                                                          \
    return feof(stdin) ? 0 : 3;                                                \
} while (0)

int main(int argc, char **argv) {
    if (argc != 3) return 1;
    PROBE(Header, tag);
    PROBE(Header, flags);
    PROBE(Header, length);
    PROBE(Header, next);
    PROBE(Sparse, next);
    PROBE(Sparse, tag);
    PROBE(Sparse, length);
    PROBE(Sparse, flags);
    return 1;
}
