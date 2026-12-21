# Preview 22 · Ordinary byte operations and predictable contracts

A [byte pipeline](../examples/byte_pipeline.gy) illustrates the scope.
The fill, copy and sum loops use a scheduled block. The early return
in find keeps ordinary control flow. Both paths emit direct byte
accesses and retain required checks. See [memory rules](memory.md)
and [the allocator and checks](backend.md).

## Changes a caller can observe

* `check-many A.gy B.gy --json` accepts the JSON option independently.
  In modules without main, callers and callees reference the public
  indices in the symbol listing.
* `inspect FILE --symbols` and `query FILE --function NAME` agree on
  validation and final frame use. In the [last-word test](../tests/scale.py)
  4,471 words hold arrays and 9 words stage arguments. Inlining leaves
  4,471 words reserved. Validation still needs all 4,480 words.
* The name index lets a declaration reuse a dead scalar home while
  keeping its name and type available for typo suggestions. A collision
  beyond the probe limit falls back to the binding stack. Unused
  expressions no longer own diagnostics for a later live occurrence.
* [Strict placement](../tests/scalar_contract.py) checks the return
  transfer when choosing a schedule. The reported 33-byte integer
  regression now takes 30 bytes under the same 32-byte limit. The
  second regression fits in 87 bytes. S325 distinguishes GPR and XMM
  pressure. The [GIR test](../tests/gir.py) includes a 123-term loop
  whose lifted definitions previously exhausted the spill area.
* Scalar references check signed 64-bit intermediate values. Buffer
  formulas still use signed 32-bit intermediates. A 24-bit byte sweep
  can reuse computations independent of the fastest-changing input.
  It still visits every tuple and charges the same work budget.
  [Counterexamples](../tests/contract_flow.py) include a formula that
  differs only when all three input bytes equal 255.

## Measure the ordinary path

Use the source distribution, a native compiler in `build/` and a C
compiler. On Windows pass `--zig PATH` for the optional C controls.

~~~sh
python3 -I -B -S bench/memory.py --previous /path/to/previous --out build/memory.json
python3 -I -B -S bench/placement.py --baseline /path/to/p19 --previous /path/to/p20 --out build/placement.json
~~~

The [memory comparison](../bench/memory.py) warms each program, times a
second invocation, rotates execution order and checks every result against
a separate calculation. It includes zeroing, input preparation and ten
traversals of one million bytes by default. C uses three builds, including
a scalar control with automatic vectorization disabled. The compiler can
still optimize C initialization. Times are host-specific. The placement
comparison generates fresh expressions from a recorded seed. It cannot
reconstruct the original reviewer's unpublished sample.

## Load an external PNG

The optional [C client](../tests/check_png.c) takes an RGBA8 PNG. It runs
the exported function on rows read by libpng and compares every pixel with
Cairo's own PNG loader. The test requires partial alpha and pixels changed
by multiplication. It records the time for one batch of rows, excluding
both decoders. The fixed [PNG Suite input](https://github.com/golang/go/blob/go1.23.0/src/image/png/testdata/pngsuite/basn6a08.png)
is downloaded only by [Linux CI](https://github.com/SakkijarvenPolkka/GyeolNative/blob/native-next/.github/workflows/native-linux.yml)
and checked against its SHA-256. The packages contain no external image.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" object examples/premultiply_rgba8.gy -o build/rgba8.o
"$cc" header examples/premultiply_rgba8.gy -o build/rgba8.h
gcc -O2 -Ibuild tests/check_png.c build/rgba8.o $(pkg-config --cflags --libs cairo libpng) -o build/png_check
./build/png_check /path/to/basn6a08.png
~~~

## Scope and history

The [native rebuild](selfhost.md) starts with a trusted previous Gyeol
executable. The [verification report](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.22-dev/verification.json)
has build hashes, compiler checks, measurements, controls and omissions.
A byte kernel still has one in-place view. Calls, arbitrary loops and
memory effects remain outside scalar arithmetic proofs. Windows uses a
test adapter to execute the System V symbols. Native COFF export is open.

The older [module](https://github.com/SakkijarvenPolkka/GyeolNative/blob/cde9e720c6e29e0e327a840db531d10f0887be00/native/docs/preview19.md),
[backend](https://github.com/SakkijarvenPolkka/GyeolNative/blob/cde9e720c6e29e0e327a840db531d10f0887be00/native/docs/preview20.md) and [seed](https://github.com/SakkijarvenPolkka/GyeolNative/blob/cde9e720c6e29e0e327a840db531d10f0887be00/native/docs/preview21.md)
notes live with their historical versions. Target hashes used by regression
tests live in the test directory and stay outside the runtime packages.
