# Preview 36 · Checked layouts and matching native exports

If a project calls Gyeol from C or C++, **regenerate its header, object and
proof together, then recompile every caller**. The source-level function
names stay the same. The external names in ELF and COFF change in this
release.

## What the linker can catch

In Preview 35 a C caller compiled for one `affine` signature could link
to an object with a different signature and read the wrong argument.
The same error could survive optimization. For a referenced function,
Preview 36 requires a matching ABI, ordered parameter and result types,
checked contract and verified body. The proof now reports both the source
`symbol` and the external `linkSymbol`. The latter carries two 64-bit
FNV-1a checksums. They can collide. They provide no authentication against
deliberate modification.

A new caller with an old object and an old caller with a new object both
fail to resolve the referenced entry. Old callers linked against old objects
remain exposed. Rebuild static libraries and any callers using a stored
function pointer. A direct binding must use the exact `linkSymbol` in
the matching proof. See [kernel ABI](kernel-abi.md#match-a-header-to-an-object).

* [Independent C and C++ callers](../tests/link_header_pairs.py) exercise
  release and debug headers, calls and pointers. On Windows x64, both MSVC
  and Zig's Clang driver ran 72 compatible pairs and rejected all 96
  incompatible ones with the final compiler. Four absent-name controls
  failed to link as expected per driver. With Preview 35 as compiler and
  Preview 34 as peer, none of 88 incompatible pairs was rejected. In the
  separate baseline probe, 24 of the 44 executed mismatches gave wrong
  values on each driver. These counts describe the fixtures in this test.
* [Export name checks](../tests/identifier_collisions.py) apply to the C
  export surface. Ordinary Gyeol functions can use names such as `offsetof`,
  `intptr_t` and `INT8_MIN`. A Windows export called `min` or `max` would
  allow an SDK macro to replace a call. It now fails with `S351`.
  In an optimized MSVC test, including a Preview 35 header before
  `windows.h` silently changed 11 to 5 in both C and C++. On the tested
  SDK, defining `NOMINMAX` restored the C++ result. The C library headers
  could still introduce the macros in C. Using a project prefix gave 11
  in all eight combinations of language, include order and macro setting.
  The verification kit includes the reproducer in `sdk_macros.py`.
* [Inspect the actual target](editing.md#inspect-an-object-or-a-program)
  with `inspect module.gy --symbols --target windows-x64`. With a program
  entry point, offsets describe the executable. For an exported module
  without `main`, the report describes its object. COFF `entryOffset` and
  `adapterBytes` identify the adapter independently of the verified leaf.
  Export defaults to System V on both hosts. A file extension never selects
  a calling convention.
* The Windows adapter and its checker read each declared parameter type.
  This keeps existing signature restrictions and the independent instruction
  decoder. The [MSVC tests](../tests/msvc_fastfail.py) observe the actual
  exception reason when debug callers violate a precondition.

## Describe external memory once

~~~gy
struct Packet @layout(16,8) { tag:u8, length:u32, next:i64 }
const LENGTH = offsetof(Packet,length);
fn main()->unit {
    print(LENGTH);
    print(alignof(Packet));
    print(sizeof(Packet));
}
~~~

This prints `4`, `8` and `16`. Omitting `(16,8)` lets the compiler compute the
size and alignment without checking an expected pair. It aligns each field
to its storage width, permits aligned holes via `@offset`, and checks for
overlap and overflow. These declarations carry layout metadata only. They do
not create by-value ABI types, nested or packed records, or memory access
rights. The [firmware example](../examples/device/efi-pages.gy) uses them to
locate fields in external memory. [Independent x64 C and UEFI
measurements](../tests/os_layout.md) cover 13 records, 106 fields and padding.

## Branches and diagnostics

~~~gy
fn classify(x:i64)->i64 {
    if x < 0 { return -1; }
    else if x < 10 { return 0; }
    else { return 1; }
}
fn main()->unit { print(classify(4)); }
~~~

This prints `0`. The compiler processes `else if` arms in order. A chain no longer consumes
one nested source block per test. Each condition runs at most once and only
until a branch is taken. Explicit blocks with their own statements keep their
lexical scope. [Branch tests](../tests/branch_order.py) exercise effects,
early returns, traps, loop control and mixed block forms.

[Diagnostics](editing.md) distinguish immutable assignments, missing values
and unused return values. The structured `S309` information preserves
half-open UTF-8 byte ranges. [Shift diagnostics](../tests/spec_shift_diagnostics.py)
point to the rejected operation and describe an equivalent expression where
the proof profile allows one. Unsupported proof operations still stop compilation.

## Binary64 execution

Pure scalar expressions can keep intermediate values in volatile XMM
registers and inline small single-return helpers. Calls with effects or
excess register demand keep the ordinary path. Fixed-array `array_find`
compares two lanes at a time and chooses the first match. It handles odd
tails, unordered NaNs and signed zero. `array_sum` keeps the left-to-right
order and shares loop control across additions. No reassociation or fused
multiply-add is required. [Bit-level tests](../tests/f64_equivalence.py)
check 43,192 observations per path using `build` and `build-many` on both
hosts and `run` on Windows. The ordinary
floating-point paths are outside the machine proof.

## Measurements on one Windows x64 laptop

Each row is a median in milliseconds. The workloads ran one at a time.
GCC 16.2 used `-O2`. The 1080p scenes also disabled FP contraction in C.
These are synthetic scenes. No original user image was available.

| Workload | Preview 35 | Preview 36 | GCC |
| --- | ---: | ---: | ---: |
| 3840 × 2160 Mandelbrot, 1024 iterations | 31533.20 | 10604.35 | 4892.81 |
| 1920 × 1080 Mandelbrot, 160 iterations | 756.20 | 534.36 | 209.86 |
| 1920 × 1080 sphere | 33.13 | 21.79 | 6.55 |
| Mixed search, 1023 doubles | 16.02 | 5.40 | 8.35 |
| Mixed search, 1024 doubles | 16.89 | 5.80 | 7.95 |
| Hit in the first two positions, 7 doubles | 7.05 | 6.17 | 2.88 |
| Built-in sum, 1024 doubles | 20.08 | 18.99 | 18.98 |
| Explicit sum loop, 1024 doubles | 67.23 | 69.88 | 18.91 |
| Sum of squares loop, 1024 doubles | 70.37 | 70.22 | 19.18 |

The 4K run timed complete processes in three rotated orders. All nine
outputs matched across 8,294,400 bytes. Preview 36 took 10.53–10.69 s
versus 31.33–32.49 s for Preview 35. The [1080p test](../bench/f64_picture.md)
checks both frames against a separate Python renderer before timing.
It used all six orders three times, measuring just the in-process work.

Array rows time batches, with the same initialization and round count
within each row. The previous release and a separate Preview 36 build
with only `scalar_arrays.gy` restored from Preview 35 served as controls.
The latter produced identical explicit loop binaries to Preview 36.
The 1024-element mixed search took 20.73 ms with that control, versus
5.80 ms with the new scan. The same comparison for the built-in sum
was 19.42 vs 18.99 ms. At 2048 elements the new sum took 20.22 ms vs
19.84 ms for the control. The larger gain in search does not extend
to all reductions. Timing changes close to the run-to-run spread should
be treated cautiously. The verification kit includes 16 observations
per configuration, answers, executable hashes and compilation flags.

For the [Windows adapter](../bench/coff_adapter_cost.md), the median
paired difference between the public `affine` call and direct private
leaf call was 1.13–1.15 ns across four placements, 24 pairs each.
System utilization during the timed batches ranged from 8.9% to 13.3%.
For a 4096-byte buffer, the difference ranged from −1.08 to +0.37 ns
and changed sign. This experiment cannot assign a fixed cost to every
call. The adapter uses 88 bytes of stack plus the 8-byte nested return
address outside the verified leaf. Unwind checks and register preservation
are separate tests.

## Rebuild and repeat

The [released Preview 35 compiler and seed](selfhost.md#release-transition-policy)
both build this version directly. The verification archive includes the
source manifest, reproducible transition, independent measurements and exact
test reports. The corresponding [release](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.36-dev)
records the commit and CI runs. Hardware outside the tested hosts and
emulators remains unverified. Source token counts alone cannot establish a
change in model success or reasoning cost.

[Preview 35 changes](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.35-dev/native/docs/changes.md)
