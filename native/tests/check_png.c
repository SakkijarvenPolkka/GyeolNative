// Optional Linux integration. Use an 8-bit RGBA PNG with fractional alpha.
// The published object replaces a row transform in a libpng client.
// A second decoder loads the same file through Cairo's native PNG path.
#define _POSIX_C_SOURCE 200809L
#include <cairo.h>
#include <inttypes.h>
#include <setjmp.h>
#include <png.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include "rgba8.h"

static int64_t now(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) abort();
    return (int64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}

static int compare(png_structp png, png_infop info, cairo_surface_t *surface) {
    png_read_png(png, info, PNG_TRANSFORM_IDENTITY, NULL);
    const size_t w = png_get_image_width(png, info);
    const size_t h = png_get_image_height(png, info);
    if (png_get_color_type(png, info) != PNG_COLOR_TYPE_RGBA ||
        png_get_bit_depth(png, info) != 8 || png_get_rowbytes(png, info) != w * 4 ||
        cairo_image_surface_get_format(surface) != CAIRO_FORMAT_ARGB32 ||
        (size_t)cairo_image_surface_get_width(surface) != w ||
        (size_t)cairo_image_surface_get_height(surface) != h) return 2;

    cairo_surface_flush(surface);
    const unsigned char *expected = cairo_image_surface_get_data(surface);
    const size_t stride = (size_t)cairo_image_surface_get_stride(surface);
    png_bytepp rows = png_get_rows(png, info);
    size_t partial = 0, mismatches = 0, changes = 0;
    for (size_t y = 0; y < h; ++y) {
        // Cairo ARGB32 on x86-64 stores B,G,R,A. Component-wise multiplication
        // applies to either RGB order, so compare the native 32-bit value.
        const uint8_t *p = rows[y];
        for (size_t x = 0; x < w; ++x, p += 4) {
            partial += p[3] > 0 && p[3] < 255;
            uint32_t argb;
            memcpy(&argb, expected + stride*y + 4*x, 4);
            changes += (argb & 0xffffff) != ((uint32_t)p[0]<<16 | (uint32_t)p[1]<<8 | p[2]);
        }
    }
    int64_t start = now();
    for (size_t y = 0; y < h; ++y) {
        if (premultiply_rgba8(rows[y], w * 4)) return 3;
    }
    int64_t elapsed = now() - start;
    for (size_t y = 0; y < h; ++y) {
        const uint8_t *p = rows[y];
        for (size_t x = 0; x < w; ++x, p += 4) {
            uint32_t argb;
            memcpy(&argb, expected + stride*y + 4*x, 4);
            uint32_t out = (uint32_t)p[3]<<24 | (uint32_t)p[0]<<16 | (uint32_t)p[1]<<8 | p[2];
            mismatches += out != argb;
        }
    }
    printf("{\"pngIntegration\":{\"width\":%zu,\"height\":%zu,\"partial\":%zu,"
           "\"changedPixels\":%zu,\"mismatches\":%zu,\"rowBatchNs\":%" PRId64
           ",\"cairo\":\"%s\",\"libpng\":\"%s\"}}\n",
           w,h,partial,changes,mismatches,elapsed,cairo_version_string(),png_libpng_ver);
    return mismatches || !partial || !changes;
}

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    FILE *input = fopen(argv[1], "rb");
    if (!input) return 2;
    cairo_surface_t *s = cairo_image_surface_create_from_png(argv[1]);
    png_structp png = png_create_read_struct(PNG_LIBPNG_VER_STRING, NULL, NULL, NULL);
    png_infop info = png ? png_create_info_struct(png) : NULL;
    volatile int result = 2;
    if (cairo_surface_status(s) == CAIRO_STATUS_SUCCESS && png && info) {
        if (!setjmp(png_jmpbuf(png))) {
            png_init_io(png, input);
            result = compare(png, info, s);
        }
    }
    if (png) png_destroy_read_struct(&png, &info, NULL);
    cairo_surface_destroy(s);
    fclose(input);
    return result;
}
