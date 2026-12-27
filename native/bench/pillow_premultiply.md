# Replacing one function inside Pillow

[Pillow](https://pypi.org/project/pillow/) calls `rgbA2rgba` to multiply
colors by alpha. `Image.resize` and `Image.transform` run it on RGBA images
unless the filter is nearest neighbor. This experiment replaces that one C
function with [a Gyeol kernel](pillow_premultiply.gy) and leaves the rest of
Pillow 13.0.0 in C.

The contract states the definition, `c*a/255` rounded to nearest. The body
keeps Pillow's shortcut, `t=c*a+128` followed by `((t>>8)+t)>>8`. The
published Preview 38 compiler evaluates the decoded machine code against the
definition for all 65,536 pairs, for each output byte of both loops.

## A mistake that the tests miss

Writing `127` for `128` changes 128 of the 65,536 pairs by one. We made that
edit in Pillow's C code and ran the tests shipped in its source archive.
Gyeol received the same edit in the kernel.

| Edit | Pairs that change | Pillow tests | Gyeol |
| --- | ---: | --- | --- |
| Round with 127 | 128 | **5,301 pass, 0 fail** | `S324`, `c=128 a=1` gives 0, expected 1 |
| Shift by 8 once, as if dividing by 256 | 15,808 | 4 fail | `S324`, `c=213 a=3` gives 2, expected 3 |

The archive omits some test images, so 423 tests were skipped in every run.
Pillow's own CI may cover more. Pillow's published code is correct. Its
result matches the definition for every pair.

## Speed

Median nanoseconds per pixel on one shared Xeon at 2.30 GHz, 15 samples,
random pixels. Lower is better. `sse2_c` is the same arithmetic written by
hand with SSE2 intrinsics.

| Row width | Pillow C, GCC 13 `-O3` | Pillow C, Clang 18 `-O3` | Gyeol | `sse2_c`, GCC |
| ---: | ---: | ---: | ---: | ---: |
| 16 | 1.65 | 1.17 | 0.66 | 0.49 |
| 256 | 1.50 | 1.17 | 0.51 | 0.46 |
| 1920 | 1.52 | 1.14 | 0.48 | 0.46 |
| 3840 | 1.52 | 1.14 | 0.48 | 0.46 |

The gain over Pillow comes from SIMD. Intrinsics in C take 4 to 11% less
time than Gyeol from 256 pixels up and about 25% less at 16 pixels. Gyeol kernels
work in place, so the replacement copies each row first. The Gyeol column
includes that copy.

The same change seen from Python, on a random 3840x2160 RGBA image. Each cell
shows the medians of two separate runs in milliseconds.

| Call | Pillow | With the Gyeol kernel |
| --- | ---: | ---: |
| `convert("RGBa")` | 21.8, 25.1 | 9.1, 9.1 |
| `resize` to 960x540, bicubic | 85.3, 91.4 | 72.7, 73.2 |
| `resize` to 1920x1080, Lanczos | 139.7, 142.7 | 126.9, 127.4 |

Both builds returned identical pixels for all three calls and passed the same
5,301 tests.

## What is not proved

* The arithmetic proof covers the kernel. The compiler checks its loop
  bounds, strides and memory access separately. The C wrapper, the copy and
  the row pointers Pillow supplies are outside both checks.
* This object needs x86-64 and the System V ABI. Pillow also ships for ARM64
  and other targets, which would keep the C version.
* A proof is only as good as its formula. This one is short enough to read.
* The kernel profile fits this function. `rgba2rgbA`, the reverse conversion,
  divides by alpha and has no equivalent here.

## Reproduce

From `native/` on Linux with Python 3 and GCC. Choose a new output directory.

~~~sh
python3 -I -B -S bench/pillow_premultiply.py --samples 15 --out build/pillow
~~~

[The driver](pillow_premultiply.py) builds the proof, confirms that four
wrong kernels are rejected without writing an object, then links
[the C comparison](pillow_premultiply.c). It compares 264,193 rows, covering
every pair and every tail length, with guard bytes after each row. Omit
`--samples` to skip timing.

To rebuild Pillow, unpack its 13.0.0 source archive, copy
`pillow_premultiply.o` and `pillow_premultiply.h` from the output directory
into a new `src/gyeol/`, apply this patch with `patch -p1` and run
`python setup.py build_clib build_ext --inplace`.

~~~diff
--- a/setup.py
+++ b/setup.py
@@ -1086,7 +1086,9 @@
     os.path.join("src/libImaging", src_file + ".c") for src_file in _LIB_IMAGING
 )
 ext_modules = [
-    Extension("PIL._imaging", files),
+    Extension(
+        "PIL._imaging", files, extra_objects=["src/gyeol/pillow_premultiply.o"]
+    ),
     Extension("PIL._imagingft", ["src/_imagingft.c"]),
     Extension("PIL._imagingcms", ["src/_imagingcms.c"]),
     Extension("PIL._webp", ["src/_webp.c"]),
--- a/src/libImaging/Convert.c
+++ b/src/libImaging/Convert.c
@@ -33,6 +33,7 @@
  */
 
 #include "Imaging.h"
+#include "../gyeol/pillow_premultiply.h"
 
 /* ITU-R Recommendation 601-2 (assuming nonlinear RGB) */
 #define L(rgb) ((INT32)(rgb)[0] * 299 + (INT32)(rgb)[1] * 587 + (INT32)(rgb)[2] * 114)
@@ -404,15 +405,8 @@
 
 static void
 rgbA2rgba(UINT8 *out, const UINT8 *in, int xsize) {
-    int x;
-    unsigned int alpha, tmp;
-    for (x = 0; x < xsize; x++) {
-        alpha = in[3];
-        *out++ = MULDIV255(*in++, alpha, tmp);
-        *out++ = MULDIV255(*in++, alpha, tmp);
-        *out++ = MULDIV255(*in++, alpha, tmp);
-        *out++ = *in++;
-    }
+    memcpy(out, in, (size_t)xsize * 4);
+    gy_premultiply(out, (size_t)xsize * 4);
 }
 
 /* RGBa -> RGBA conversion to remove premultiplication
~~~
