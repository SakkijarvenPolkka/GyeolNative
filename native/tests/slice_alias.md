# Overlapping byte views in ordinary calls

Run this companion to the [nested view checks](slice_windows.md) from
`native/`. Use the full compiler. Choose fresh output and cache paths.

~~~sh
python3 -I -B -S tests/slice_alias.py
./build/gyeol-linux-x64 check tests/slice_alias.gy --json --target linux-x64
./build/gyeol-linux-x64 build --jobs 2 tests/slice_alias.gy -o build/sibling --target linux-x64 --incremental build/sibling.gic
printf '\012\024\036\050\062' | ./build/sibling 1 5 0 4 | od -An -tu1
~~~

The [runner](slice_alias.py) accepts `--compiler PATH` for a candidate.
Run it on Linux and Windows separately. It builds both targets and executes
only the current host's program. The [sample](slice_alias.gy) declares
no exported kernel. Export checking, object, header and proof must agree
on S350 and leave the requested outputs absent.

## What the sample measures

The program places the input between two pairs of guard bytes in a local
buffer. The four arguments select destination [a,b) and source [c,d)
relative to the input. A read-only source may overlap a writable destination
in an ordinary call. See the byte views section in `docs/memory.md`
of the matching source tree.

The example writes five event bytes, the guarded buffer, a retained
read-only view and a fresh allocation. Spaces below separate decimal bytes.

~~~text
1 2 3 4 5
161 162 10 11 13 16 20 177 178
10 11 13 16 20
37 0 0 0 0 0 0 0 48
~~~

The first four events mark evaluation of each bound. The fifth follows a
successful return. An invalid destination emits only 1 and 2, even when
the source is also invalid. An invalid source after a valid destination
emits 1 through 4. Each failure must exit with status 2 and report R007
at the mapped half-open UTF-8 byte interval of the first invalid argument.

## Independent expectations

The sample processes the shorter length in increasing order. At step i it
adds i + 1 to the current source byte modulo 256. A snapshot of the source
would give 10, 11, 22, 33, 44 for the example. A second, disjoint case
checks that both implementations agree when no read depends on a write.

The oracle uses the original input throughout. For a rightward shift
g = a − c > 0, divide i by g to obtain quotient q and remainder r. The
original byte at c + r receives q + 1 additions with spacing g. Their sum
is (q + 1)(r + 1) + gq(q + 1)/2. For a leftward shift or an identical
origin, the byte at c + i receives only i + 1. A second valid edit changes
the increment to i + 2 for the cache checks.

* For lengths 0 through 3, exhaust every endpoint tuple from −1 through
  length + 1. For 4 and 5, exhaust valid pairs of ranges. Include
  signed 64-bit extremes and offsets that wrap to small 32-bit values.
  Sample longer buffers around 8, 16, 32, 256 and 4096 bytes.
* Split the module before `visit` and compile the same `advance` function
  separately from its caller. Compare clean and incremental images.
  Rejected edits cover both argument positions, writes through the reader,
  an expired binding and a returned view. Require matching file numbers,
  UTF-8 spans, absent outputs and an unchanged cache. Restore the source
  and check a whole-image hit with a different job limit.
