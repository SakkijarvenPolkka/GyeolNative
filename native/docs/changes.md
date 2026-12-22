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

## Windows measurement

The test used Windows 11 x64, a Ryzen 7 7735HS and Zig 0.14.1's Clang
19.1.7. Each program initialized one million bytes and made ten passes.
Each invocation warmed up once before measuring. The table gives the
median elapsed milliseconds across 24 measurements per executable with
rotating and reversed order. All outputs matched the independent
calculation. The native C build could use AVX2. Gyeol required only SSE2.

| Workload | Preview 23 | Preview 24 | C -O2 |
| --- | ---: | ---: | ---: |
| Sum | 5.119 | 0.498 | 0.985 |
| Transform and sum | 13.131 | 2.816 | 2.441 |
| Checksum | 21.987 | 20.157 | 16.367 |
| Search | 17.551 | 12.485 | 4.644 |

For summation the C median was 2.505 ms without vectorization and
5.127 ms with unrolling also disabled. The middle half of the timings
for Preview 24 was 0.478–0.716 ms. These are whole-program timings on
one machine. They include initialization and do not predict other
algorithms, memory sizes or compilers.

## Reproduction

From the full source tree with a [built compiler](selfhost.md) in
`native/build`, run the following in `native`. On Linux omit `--zig`
to use the system C compiler.

~~~sh
python3 -I -B -S tests/loops.py
python3 -I -B -S bench/memory.py --zig /path/to/zig --previous /path/to/preview23 --cycles 4 --out build/memory.json
~~~

[The loop tests](../tests/loops.py) compare the executable with an
independent calculation and an unscheduled compiler. They check signed
seeds, unaligned starts, view aliases, tails, the 16-bit index wrap,
traps, excluded dependences and the presence of packed instructions.
The [release evidence](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.24-dev/verification.json)
records raw ticks, flags, rebuild hashes, platform checks and omissions.

See the [previous release](https://github.com/SakkijarvenPolkka/GyeolNative/blob/1b73f447f4d29d5f5871a40c43310dfcf8f78ce2/native/docs/changes.md)
for compiler source changes and the PNG integration procedure.
