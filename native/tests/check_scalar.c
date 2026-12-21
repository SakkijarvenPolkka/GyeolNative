/* Independent System V caller for an ordinary contracted function.
   A debug wrapper must check the original int64_t arguments before entry. */
#include "affine.h"
#include "offset.h"
#include <stdint.h>
#include <stdio.h>

int main(int argc, char **argv) {
    (void)argv;
    if (argc > 1) {
        return (int)affine(INT64_C(4294967296), 2, 3);
    }
    unsigned comparisons = 0, errors = 0;
    for (int x = 0; x != 32; ++x)
        for (int y = 0; y != 32; ++y)
            for (int z = 0; z != 64; ++z) {
                int64_t got = affine(x, y, z);
                errors += got != x * y + z;
                ++comparisons;
            }
    for (int x = -128; x <= 127; ++x)
        for (int y = -128; y <= 127; ++y) {
            errors += signed_offset(x, y) != x + y;
            ++comparisons;
        }
    printf("{\"comparisons\":%u,\"mismatches\":%u}\n", comparisons, errors);
    return errors != 0;
}
