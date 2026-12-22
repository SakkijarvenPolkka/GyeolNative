// Check the actual PNG writer with and without an external filter scorer.
// Only the test connector knows the wire format. The writer still chooses
// the filter, compresses the selected row and emits the final PNG.
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>

#ifdef GYEOL_SCORE
static int scores;
#ifdef GYEOL_NATIVE
#include "residual.h"
#include <string.h>
#endif
static int request_score(const signed char *line, int count, unsigned char *scratch)
{
    int expected = 0, actual = 0;
    for (int i = 0; i < count; ++i) expected += abs(line[i]);
#ifdef GYEOL_NATIVE
    // The uncommitted output row is scratch until the filter is chosen.
    // Keep the writer's signed residuals intact for the final PNG payload.
    memcpy(scratch, line, (size_t)count);
    if (residual_magnitudes(scratch, (size_t)count) != 0) exit(2);
    for (int i = 0; i < count; ++i) {
        if (scratch[i] != abs(line[i])) exit(3);
        actual += scratch[i];
    }
#else
    (void)scratch;
    for (int i = 0; i < count; ++i) {
        unsigned x = (unsigned char)line[i];
        putchar('A' + (x >> 4));
        putchar('A' + (x & 15));
    }
    putchar('\n');
    if (fflush(stdout) || scanf("%d", &actual) != 1) exit(2);
#endif
    if (actual != expected) exit(3);
    ++scores;
    return actual;
}
#endif

#define STB_IMAGE_WRITE_IMPLEMENTATION
#include "stb_image_write.h"

int main(void)
{
    static const int widths[] = {1, 15, 16, 17, 67, 257};
    const int h = 9;
    unsigned char pixels[(257 * 4 + 3) * 9];
    uint32_t seed = 483219;
    for (int n = 1; n <= 4; ++n) {
        for (size_t k = 0; k < sizeof widths / sizeof widths[0]; ++k) {
            int w = widths[k], stride = w * n + 3;
            for (int i = 0; i < stride * h; ++i) {
                seed = 1664525u * seed + 1013904223u;
                int y = i / stride;
                pixels[i] = (unsigned char)(y < 2 ? 128 : y < 5 ? i % stride : seed >> 24);
            }
            stbi_flip_vertically_on_write(k & 1);
            char name[64];
            snprintf(name, sizeof name, "%dx%dx%d.png", w, h, n);
            if (!stbi_write_png(name, w, h, n, pixels, stride)) return 1;
        }
    }
#ifdef GYEOL_SCORE
    FILE *out = fopen("scores.txt", "w");
    if (!out) return 4;
    fprintf(out, "%d\n", scores);
    if (fclose(out)) return 4;
#endif
    return 0;
}
