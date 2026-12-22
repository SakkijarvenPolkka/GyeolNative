# Preview 26 · Process a binary file in Gyeol

The [BMP filter](../examples/bmp.gy) reads a file, validates the layout,
changes each pixel to grayscale and saves a new file. It uses only public
Gyeol operations. The compiled program needs no other compiler, image
library, Python interpreter or host-side conversion.

## Run the example

From the `native` directory, put a supported `input.bmp` in the current
directory. Choose a new output name for every invocation.

~~~powershell
.\build\gyeol.exe build examples\bmp.gy -o build\bmp.exe
.\build\bmp.exe input.bmp gray.bmp
~~~

~~~sh
./build/gyeol-linux-x64 build examples/bmp.gy -o build/bmp
./build/bmp input.bmp gray.bmp
~~~

The supported subset is uncompressed Windows BMP with a 40, 52, 56,
108 or 124-byte DIB header, one plane and 24 or 32 bits per pixel. The
file size field must match the file. Both row orders work. Before
multiplying the dimensions, the program checks that the available space
can hold every padded row. It also checks the header extent, pixel
offset, declared color table and optional image size.

Each pixel becomes `(29*blue + 150*green + 77*red + 128) >> 8` in all
three color channels. The fourth byte, row padding, headers, gaps and
trailing bytes are preserved. The filter ignores color management
metadata. It does not decode compressed or indexed images. A rejected
format creates no output. A destination collision leaves the old file
intact. The program prints the byte count on success.

## Public operations

* `read_bytes(name)` returns initialized mutable bytes. The text and binary
  paths share filename checks, regular-file checks and handle lifetime.
  Binary reads skip UTF-8 decoding and verify the measured length.
* `byte_slice(view, start, end)` borrows a checked half-open range, including
  an empty range. The result keeps the source's permissions. Nested and
  overlapping views see writes to the original storage.
* `write_bytes_new(name, view)` writes just that interval to a new local
  file. It returns false on collision. Timed builds reject file writes.
* `const WEIGHTS = [29,150,77];` defines a read-only i64 table. File-scope
  tables and literal arrays share the existing 8 KiB pool. A table costs
  one length word plus its elements. The small bootstrap subset still
  uses scalar declarations.

The collection arena remains 32 MiB. Each root and each slice now uses a
24-byte descriptor. Roots also pay for the payload rounded up to eight
bytes. Compared with Preview 25, the maximum single allocation in an empty
arena decreases by 16 bytes to 33,554,408 bytes. Allow extra space for
slices or concurrent allocations. See [ownership and errors](memory.md).
A loop writing through multiple bindings falls back to scalar order when
one binding is a subview. This covers overlapping windows without
assuming that different names imply different storage.

## Integer min and max

Both operations now enter the typed IR. Arguments evaluate exactly once
from left to right. Constant propagation, ordinary code and scheduled
loops use the same signed i64 semantics. Exact bytes and bounded signed
differences can use SSE2. A full-width operand, unsupported dependency
or unavailable register keeps the scalar path. The
[backend notes](backend.md#processing-iterations-in-groups) describe the
bounds that permit a narrower selection.

The following measurements compare the released Preview 25 compiler
with Preview 26 on one Windows x64 laptop. Each row gives the median
elapsed time in milliseconds for the entire batch over 12 samples of
each version and form. Columns refer to the same three functions in one
timed executable per compiler.

| Bytes | Repetitions | 25 max | 25 if | 25 direct | 26 max | 26 if | 26 direct |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | 100,000 | 2.744 | 3.351 | 4.449 | 1.441 | 3.376 | 1.330 |
| 16 | 100,000 | 4.690 | 0.920 | 7.383 | 1.046 | 1.172 | 1.427 |
| 31 | 80,000 | 6.932 | 3.514 | 11.682 | 2.955 | 3.188 | 2.533 |
| 64 | 50,000 | 9.024 | 1.219 | 15.225 | 1.275 | 0.900 | 1.954 |
| 257 | 25,000 | 27.190 | 0.742 | 45.114 | 2.302 | 1.325 | 3.018 |
| 1,000,000 | 10 | 38.711 | 2.288 | 50.132 | 2.776 | 1.439 | 3.708 |

The first form binds `x=a[i]` and `y=b[i]` and adds `max(x-y,y-x)`.
The second adds the positive difference using an `if/else`. The third
uses `max(a[i]-b[i], b[i]-a[i])` directly. Each timed call initializes
the two arrays with `(31*i+13)&255` and `(113*i+29)&255`, then repeats
the reduction. The driver rotates the six invocations and reverses
their order in the second half. Every result is checked against a
separate integer sum.

At one million bytes the middle half of the measurements for the first
form was 31.520–50.856 ms in Preview 25 and 2.534–3.345 ms in Preview 26.
The Preview 26 branch form still took only 1.417–1.815 ms over its
middle half. These times include setup, depend on code layout and
workload, and do not predict performance relative to C. Both forms of
`max` now show one scheduled loop and flag 4 in `inspect --symbols`.
That flag records the presence of a packed path. A short input can
still run entirely in the scalar tail.

## Verification boundary

[Binary tests](../tests/binary.py) compare every byte of valid outputs,
exercise malformed BMPs and check collisions, empty ranges, exhausted
storage and overlapping copies. [Loop tests](../tests/loops.py) compare
signed extrema with an independent oracle and an unscheduled compiler,
including all 65,536 ordered pairs of byte inputs and full-width seeds.

[Mixed-module checks](../tests/unified.py) invoke the same contracted
kernel on unaligned subviews, preserve adjacent bytes and reject invalid
lengths before any store. The symbol extracted from the program must
match the verified object. `@spec` and `@machine_contract` still apply
to supported function bodies. The ordinary optimizer, descriptor adapter
and BMP parser are outside that proof boundary.

The [bootstrap policy](selfhost.md#release-transition-policy) compares
the previous compiler and the small seed. The
[Preview 25 report](https://github.com/SakkijarvenPolkka/GyeolNative/blob/76dd5c3102bab9d0b5752cbf0667183da73b60d3/native/docs/changes.md)
retains the earlier measurements. The [next experiment](next.md) uses
a small language to test the compiler interface.
