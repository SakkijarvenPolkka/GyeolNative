# Preview 24 · Ordinary byte loops

## What made summation slow

Preview 23 already kept the byte sum in registers. For a normal
`for i in 0..array_len(data)` it removed the per-byte bounds test.
The generated loop loaded one byte, added it to one running total,
incremented the index, compared and branched. There was no runtime call.
Clang 19.1.7 at `-O2` on the Windows test machine used four vector
accumulators to process sixteen bytes per trip. Disabling vectorization
alone still left an unrolled C loop. Disabling both optimizations
reproduced the single-byte loop cost.

The source language, calling conventions and proof domains are unchanged.
For this ordinary function the new compiler uses an unaligned load,
PSADBW with a zero vector and PADDQ on two independent sums. It combines
the halves and the caller's original value once, then processes at most
fifteen remaining bytes with the original scalar code.

~~~gy
fn accumulate(data:[]u8, start:i64)->i64 {
    var total = start;
    for i in 0..array_len(data) { total += data[i]; }
    return total;
}
~~~

## Applicability

[The existing scheduler](../src/loop_vector.gy) passes the checked
loop to [lane selection](../src/loop_bytes.gy). The compiler considers
integer operations, uses, live ranges and view identities after function
inlining. It does not depend on a specific source file or formula.

* The compiler checks the step and the bound after inlining. A `while`
  loop with a final unit increment, a strict signed upper bound and no
  other writes to either bound can use the same code as a `for` loop.
  The scalar path handles other increments and changes to the limit.
* Unit-step loops can copy, transform and combine bytes. Independent
  updates can add, subtract, AND, OR or XOR. The original i64 value can
  be negative or near a wrap boundary. Intermediate lane operations
  preserve the bits needed at each observable use. The compiler must
  establish a byte range before a narrow store or reduction.
* A view index must be the current counter. Whole views can be identical
  or disjoint. Memory operations retain source order within a group.
  An uncertain interval gets a runtime check before the first grouped
  access. A failed check starts the scalar path at the original index
  and retains the first failing source position.
* Offset indexing, an update observed inside the loop, uncertain byte
  values and excess register pressure can all leave the loop scalar.
  The checksum and early-exit search in [the comparison](../bench/memory.gy)
  stay scalar. Their setup can still improve. The [backend guide](backend.md)
  describes the limits and inspection flags. These ordinary loops do not
  receive an arithmetic proof from `@spec`.

## View lifetime

The compiler records actual view uses against the declaration during
validation. Reusing a name for an unrelated field or in a later scope
previously kept a dead allocation live and could cause R023. The
[regression tests](../tests/unified.py) also check that real aliases,
call arguments and indexed stores still retain their storage. Two live
views still share the 32 MiB collection budget.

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
  text pipes. Gyeol checks an ordinary branch-based implementation against
  the kernel followed by an ordinary byte sum. The former stays scalar.
  The latter sum runs in groups. The writer uses that result.

The test compares 1,080 scores per build and the complete streams for
24 images. An intentionally wrong score must fail. The temporary
substitutions test correctness in a real caller. The encoder has no
upstream changes and this test makes no throughput claim.

## Windows measurement

The test used Windows 11 x64, a Ryzen 7 7735HS and Zig 0.14.1's Clang
19.1.7. Each program initialized one million bytes and made ten passes.
Each invocation warmed up once before measuring. The table gives the
median elapsed milliseconds across 24 measurements per executable with
rotating and reversed order. All outputs matched the independent
calculation. The native C build could use AVX2. Gyeol required only SSE2.

| Workload | Preview 23 | Preview 24 | C -O2 |
| --- | ---: | ---: | ---: |
| Sum, original Preview 23 driver | 5.152 | 0.492 | 0.969 |
| Sum, current driver | 9.250 | 0.821 | 0.977 |
| Sum with while | 17.152 | 0.700 | 0.942 |
| Transform and sum | 17.070 | 2.546 | 2.378 |
| Checksum | 20.831 | 20.163 | 16.355 |
| Search | 13.915 | 12.475 | 4.573 |

The first row uses the two unchanged [Preview 23 benchmark sources](https://github.com/SakkijarvenPolkka/GyeolNative/tree/1b73f447f4d29d5f5871a40c43310dfcf8f78ce2/native/bench)
with the same timing harness. C took 2.588 ms without vectorization
and 5.108 ms with unrolling also disabled. The middle half of the
Preview 24 timings was 0.471–0.517 ms. Adding the while workload changed
the driver and code placement. The machine instructions in the hot
summation loops were unchanged. The current driver had a wider middle
half of 0.649–1.310 ms. A separate run of that driver measured 1.080 ms
against 0.961 ms for C. These whole-program timings include initialization.
The gain over Preview 23 held across the runs. The order relative to C
varied.

## Reproduction

From the full source tree with a [built compiler](selfhost.md) in
`native/build`, run the following in `native`. On Linux omit `--zig`
to use the system C compiler.

~~~sh
python3 -I -B -S tests/loops.py
python3 -I -B -S bench/memory.py --zig /path/to/zig --previous /path/to/preview23 --cycles 4 --out build/memory.json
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
traps, excluded dependences and the presence of packed instructions.
The [release evidence](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.24-dev/verification.json)
records raw ticks, flags, rebuild hashes, platform checks and omissions.

See the [previous release](https://github.com/SakkijarvenPolkka/GyeolNative/blob/1b73f447f4d29d5f5871a40c43310dfcf8f78ce2/native/docs/changes.md)
for compiler source changes and the PNG integration procedure.
