# Preview 25 · Branches and early exits

## What slowed down a search

A condition in a loop used to exclude the entire body from scheduling.
In [the Preview 24 search](https://github.com/SakkijarvenPolkka/GyeolNative/blob/ba8749183b590dd1c148d86a290bb6e3c26c7a65/native/bench/memory.gy),
`inspect` reported zero scheduled loops. On every miss the generated
code saved and reloaded the view through the stack, checked the index,
converted a comparison into 0 or 1, tested it and took a forward jump
around the return block. The loop then took its backedge.

The [same scheduler](../src/loop_ir.gy) now retains forward edges
across inlining. A sole adjacent branch can consume flags directly.
An exit block can follow the latch. A miss now falls through to the
increment. In the scalar search the loop body on Windows is

~~~asm
movzx ebp, byte ptr [rbx+rdi+8]
cmp   rbp, rsi
je    found
add   rdi, 1
cmp   rdi, r12
jl    loop
~~~

The [SSE2 pass](../src/loop_bytes.gy) can additionally compare groups
of bytes, combine compatible predicates and skip groups with no exit.
The first group containing an exit runs again from its first element
in the same scalar body. A store or reduction before an exit prevents
that optimization. Conditional writes preserve inactive bytes. If a
guard cannot establish safe loads, control returns to the checked
scalar path before the first group. The [backend guide](backend.md)
describes exact ranges, alias limits, offset handling and register use.

This release changes no syntax, ABI, instruction set requirement or
public proof scope. Use `inspect FILE --symbols` to see `scheduledLoops`
and bit 4 of `machine.ir.flags` for resident vector values or a packed
prefix. These are static facts about generated code. They do not tell
whether a particular input took that path. The ordinary scheduler has
no general `@spec` proof.

## Windows measurements

One Windows 11 x64 machine with a Ryzen 7 7735HS ran both release
compilers and the C programs built with Zig 0.14.1's Clang 19.1.7.
Each measurement includes initialization of one million bytes and ten
traversals, after a separate warmup. C allocates storage before the timer.
The native C build may use the host ISA. Gyeol uses SSE2. All outputs
were checked against the [independent calculation](../bench/memory.py).

### Isolating the cost

All five builds used the original Preview 24 source for their language.
The only match was at the final byte. Two temporary compilers isolated
the scalar schedule and the placement of terminal blocks. The current
compiler and both controls emitted identical `fill` and `main` bodies.
The table gives median milliseconds and the middle half of 30 runs
per build. Order rotated within each group of five and reversed after
each group.

| Build | Search body, bytes | Median ms | Q1–Q3 ms |
|---|---:|---:|---:|
| Preview 24 | 225 | 12.430 | 12.269–12.880 |
| Scalar, original order | 166 | 12.383 | 12.213–12.569 |
| Scalar, exits after latch | 171 | 4.253 | 4.175–4.469 |
| Preview 25, packed and scalar | 279 | 0.658 | 0.646–0.699 |
| Clang -O2 | — | 4.495 | 4.377–4.767 |

To reproduce the controls, copy the compiler sources to private build
directories. In `lane_width`, reject `IR_TEST` and `IR_BR` before calling
`lane_instruction`. This leaves the scalar schedule and straight-line
SIMD setup intact. To also disable exit placement, bypass the
`exit_arm` choice in `loop_body_code` so every instruction goes through
`loop_step`. Rebuild each compiler and run the [unchanged driver](https://github.com/SakkijarvenPolkka/GyeolNative/tree/ba8749183b590dd1c148d86a290bb6e3c26c7a65/native/bench)
with arguments `1000000 10 3`. The expected result is 9,999,990.

### Varied workloads

The [Gyeol](../bench/memory.gy) and [C](../bench/memory.c) drivers
exercise eleven workloads. Each of six builds ran 24 times in rotating
and reversed order. Values are median milliseconds. The raw report also
includes C with optimizations disabled and two scalar controls.

| Workload | Preview 24 | Preview 25 | C -O2 |
|---|---:|---:|---:|
| Sum | 0.501 | 0.486 | 0.963 |
| Sum, while | 0.537 | 0.505 | 1.134 |
| Transform and sum | 2.529 | 2.834 | 2.365 |
| Sequential checksum | 20.790 | 20.624 | 16.374 |
| Return at final byte | 16.796 | 1.222 | 4.846 |
| Count below a threshold | 16.133 | 1.111 | 1.477 |
| While, no match | 20.706 | 0.723 | 4.402 |
| Return a sum halfway through | 8.236 | 0.485 | 4.404 |
| Signed residual magnitudes | 21.860 | 1.415 | 2.723 |
| Skip selected bytes | 18.423 | 0.667 | 2.105 |
| Adjacent threshold crossings | 35.377 | 0.938 | 6.594 |

The expanded driver changes layout and setup. The middle half of the
Preview 25 search timings here was 0.689–1.373 ms. The original driver
measured 0.646–0.699 ms. In that controlled comparison scheduling and removing
temporary memory traffic while retaining the exit layout did little. Moving the exit off the miss
path made the largest scalar difference. Packing then reduced the
number of comparisons and branches per byte.

A hit near the start can leave no complete group to skip. Short
inputs can pay the setup cost without saving any iterations. The sequential checksum still
depends on the previous iteration and ran slower than Clang. Transform
and sum also had a higher median than Preview 24 on this run. Its
middle half was 2.415–3.265 ms, overlapping Preview 24's 2.437–3.001 ms.
Timings are specific to the workload, build, layout and host. No timing threshold controls code selection.

## External workload

The [upstream stb PNG writer](https://github.com/nothings/stb/blob/21866938dc8288aec83f31bb02e655a0d3847cd7/stb_image_write.h#L1335-L1355)
selects a row filter by summing magnitudes of signed residual bytes.
The [test](../tests/stb_png.py) uses a pinned copy of the writer. It
compares the untouched encoder with two builds using the same
[Gyeol source](../tests/stb_score.gy).

* In the linked build, a checked kernel converts signed residuals to
  unsigned magnitudes in the available output row. C sums them. Linux
  links the original ELF object. The Windows test puts exactly the same
  function bytes in a test-only COFF section. Both check the linked bytes.
* In the standalone build, the encoder exchanges rows and scores over
  text pipes. The ordinary read-only conditional loop supplies the score.
  The test cross-checks it against the kernel followed by a separate byte
  sum and requires vector code in both ordinary loops.

The test compares 1,080 scores per build and the complete streams for
24 images. An intentionally wrong score must fail. The temporary
substitutions test correctness in a real caller. The encoder has no
upstream changes and this test makes no throughput claim.

## Reproduction

From the full source tree with a [built compiler](selfhost.md) in
`native/build`, run the following in `native`. On Linux omit `--zig`
to use the system C compiler.

~~~sh
python3 -I -B -S tests/loops.py
python3 -I -B -S bench/memory.py --zig /path/to/zig --previous /path/to/preview24 --cycles 4 --out build/memory.json
~~~

To repeat the optional integration, download the pinned upstream header
linked above as `build/stb_image_write.h`. The test checks its SHA-256
before compiling. On Windows add `--zig /path/to/zig.exe`.

~~~sh
python3 -I -B -S tests/stb_png.py build/stb_image_write.h
~~~

[The loop tests](../tests/loops.py) compare the executable with an
independent calculation and an unscheduled compiler. They check signed
seeds, unaligned starts, view aliases, tails, the 16-bit index wrap,
first hits in each lane, competing exits, short-circuit traps, conditional
stores, unsupported dependences and the presence of packed instructions.
The [release evidence](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.25-dev/verification.json)
records raw ticks, flags, rebuild hashes, platform checks and omissions.

See the [previous release](https://github.com/SakkijarvenPolkka/GyeolNative/blob/ba8749183b590dd1c148d86a290bb6e3c26c7a65/native/docs/changes.md)
for the original straight-line byte optimizer and the lifetime change.
