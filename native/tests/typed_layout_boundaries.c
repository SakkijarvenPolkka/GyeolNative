/* C11 reference for the 16-member fixture. The reserved run ends at
 * byte 127. Only fixed-width members contribute bytes to the output. */
#include <inttypes.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

typedef struct {
    uint8_t tag, kind;
    uint16_t flags, mask;
    uint32_t length, count;
    int64_t next, prev;
    uint8_t reserved[95];
    uint8_t left, right;
    uint16_t lo, hi;
    uint32_t span, total;
    int64_t tail;
    uint8_t end;
} Boundary;

#define MEMBERS(F) F(tag) F(kind) F(flags) F(mask) F(length) F(count) F(next) F(prev) \
                   F(left) F(right) F(lo) F(hi) F(span) F(total) F(tail) F(end)

static void report(int64_t value, const unsigned char *p, size_t width) {
    printf("%" PRId64 " ", value);
    for (size_t i = 0; i < width; ++i) printf("%02x", (unsigned)p[i]);
    putchar('\n');
}

#define MEASURE(field) printf("%s %zu %zu\n", #field, offsetof(Boundary, field), sizeof row.field);
#define STORE(field) do {                                                       \
    row.field = operand;                                                        \
    report((int64_t)row.field, (const unsigned char *)&row.field, sizeof row.field); \
} while (0);

int main(void) {
    Boundary row;
    int64_t operand;
    printf("%zu %zu\n", sizeof(Boundary), _Alignof(Boundary));
    MEMBERS(MEASURE)
    while (scanf("%" SCNd64, &operand) == 1) {
        MEMBERS(STORE)
    }
    return feof(stdin) ? 0 : 1;
}
