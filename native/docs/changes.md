# Preview 37 · Native headers, bootstrap conditionals and floating-point loops

## What to rebuild

Regenerate headers and recompile their users to remove macro substitutions.
Preview 37 keeps the [Preview 36 object naming scheme](kernel-abi.md#match-a-header-to-an-object).
A referenced entry with the same `linkSymbol` can cross those two releases.
Regenerate both sides and recompile callers when moving from Preview 35.
Its unversioned exports could silently accept an incompatible declaration.
The versioned name detects accidental mismatches. It cannot authenticate
an object or prevent deliberate substitution.

* A generated header no longer defines a macro with the exported function
  name. For example, an export called `defined` is usable in supported C
  and C++ modes and including a header leaves a struct member named
  `affine` alone. MSVC uses a translation-unit-local inline wrapper.
  In release mode GCC and Clang bind the source name directly to the
  external symbol. Debug wrappers check the contract before calling it.
  Passing a callback between files works. **Do not assume two files take
  the same address** of a wrapper. Identify the physical entry by
  `linkSymbol` in the proof. [Callback example and limits](kernel-abi.md).
* [Import resolution](foreign.md) now uses the requested export target
  for `check --export`, `object`, `header` and `proof` on either host.
  With no target, those commands choose System V. Two different DLLs
  may supply the same name on Windows. ELF has one search scope, so
  the same pair fails with `S363`. If both the local declaration name
  and the import are duplicated, `S301` can appear first. An ordinary
  executable build still defaults to its host.

A [command matrix](../tests/export_cli_matrix.py) found 42 inconsistent
outcomes in 234 Windows invocations and 48 in 234 Linux invocations on
Preview 36. Repeating the same matrix with Preview 37 found zero on
each host. The Linux comparison used a 1 GiB x64 virtual machine. In
a separate 384 MiB guest both compilers exited with status 139 even on
`--version`. These two observations do not establish the minimum RAM.

On Windows, [MSVC C11 and C++17](../tests/link_header_pairs.py) ran 72
compatible pairs in release and debug configurations. All 96 mismatches
and four missing-name controls failed at link time. [Whole-program
optimization and disabled inlining](../tests/msvc_export_ltcg.py) added
48 working and 48 rejected pairs. A [three-release comparison](../tests/link_export_generations.py)
with Clang on COFF executed 294 compatible pairs and rejected 432
mismatches. An invalid debug call still stopped with fast-fail reason 5.

The public header modes are C11 and C++17. A broader dialect probe on
Windows with GCC and Clang failed 26 of 84 combinations in C23, GNU or
default modes. `typeof` and `typeof_unqual` can be keywords there.
The [header probe](../tests/header_hygiene.py) deliberately reports those
failures. A project prefix such as `image_` passed all 84 cases.
Ordinary Gyeol identifiers keep their existing rules.

## Building the compiler and reading errors

The small seed can now read direct `else if` chains in compiler sources.
Each alternative uses the same enclosing depth. The [seed test](../tests/branch_seed_probe.py)
runs actual rebuilt programs with 129 alternatives, observable conditions
and two deliberate changes to branch order and result. Both bad programs
failed the next rebuild. The [transition](selfhost.md#release-transition-policy)
starts from both released Preview 36 binaries. Both chains reach their
fixed point on the first build. The second and third images agree.

The contract parsers now share the handling of unsupported operators.
A formula using `%` points to the operator and suggests `mod` where
applicable. Operators outside a proof profile still fail compilation.
`S104` highlights the complete overflowing numeric token. `S330` now
distinguishes a layout offset, padded size or alignment error from
an ordinary record limit. [Reading byte ranges and hints](editing.md#locate-a-contract-error).

In the [independent operator audit](../tests/spec_operator_audit.py), 450
of 474 checks matched when comparing the combined change to Preview 36.
The other 24 compared successful header bytes. Two separate builds isolated
the effects. The parser change alone matched Preview 36 in 474 checks.
The combined compiler matched a compiler with only the header change in
474 checks. The verification archive records all three comparisons.

## What changed in the generated instructions

Eligible scalar `f64` values can stay in XMM registers between iterations.
The [allocator](backend.md#binary64-loops-on-x86-64) preserves live values
at call sites and falls back to stack storage when necessary. A multiply
and an add keep their original order and separate rounding steps.

For an eligible expression ending in `trunc_i64`, the final floating-point
value goes straight into the conversion. The old sequence moved it into
RAX and immediately back to XMM0. The [scalar tests](../tests/f64_scalar_codegen.py)
check the instructions, both signed boundaries, non-finite inputs, nested
calls and the evaluation order of operands with observable effects.

The [disassembly audit](../tests/fp_loop_audit.py) measured 17 instructions
in the recurrence loop on Preview 36, including four transfers to XMM
registers and two back. Both the PE and ELF builds of Preview 37 used five
instructions and no such transfers there. The high-pressure case still
needed eight transfers in and four out. These are observations of specific
loops. The independent machine decoder continues to verify the declared
ranges of contracted functions.

The [numerical comparison](../tests/f64_rounding_oracle.py) used 5,666
inputs and 152,982 observations per execution path, plus a second input
set with 42,444 observations per path. It checks direct execution, building
one source and building several together against an independent integer
and rational calculation and a C11 implementation. It rejected eight
deliberate errors. Raw NaN transport checks the payload. Computed NaNs
compare by class because arithmetic can produce different signs or
payloads. [Call tests](../tests/fp_call_liveness.py) cover register
pressure, spills, callbacks and preservation of the full 128 bits of
Windows XMM6 through XMM15.

The [four freestanding targets](../tests/fp_target_isolation.py) still
reject floating point. The integer controls ran under emulation. Physical
boards were not tested.

## Paired measurements

The following medians are in milliseconds on one Windows x64 laptop
with a Ryzen 7 7735HS and GCC 16.2 at `-O2`. The two Gyeol compilers used
identical source and inputs within each row. Each comparison rotated
execution order and checked the results. No original reviewer image was
available. The workloads below are reproducible controls with their own
parameters.

| Image, iteration limit | Preview 36 | Preview 37 | GCC | What the timer covered |
| --- | ---: | ---: | ---: | --- |
| Mandelbrot 1920 × 1080, 160 | 547.96 | 238.60 | 215.88 | In-process, 18 samples |
| Sphere 1920 × 1080, 160 | 22.44 | 22.19 | 7.00 | In-process, 18 samples |
| Mandelbrot 768 × 512, 256 | 154.76 | 87.30 | 79.22 | Whole process, 16 samples |
| Mandelbrot 3840 × 2160, 1024 | 10874.58 | 5139.40 | 4992.71 | Whole process, 3 samples |

The [two 1080p scenes](../bench/f64_picture.py) use separate renders for
pixel verification. The sphere remained about 3.2 times the GCC time.
The 768 × 512 control also took 78.00 ms with a hand-written assembly
loop. The large control compared all 8,294,400 output bytes on each of
nine runs. Only three timings per compiler went into the last row.

### Arrays and loops

For 1,024 doubles the array scan fixture gave these medians over 16
rotations. The [previous report](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.36-dev/native/docs/changes.md)
recorded 67.23 to 69.88 ms for the explicit sum from Preview 35 to 36
in a separate session.

| Operation | Preview 36 | Preview 37 | GCC |
| --- | ---: | ---: | ---: |
| Explicit sum | 72.29 | 21.66 | 19.37 |
| Sum of squares | 78.49 | 31.49 | 20.00 |
| Built-in sum | 19.61 | 19.91 | 19.37 |
| Mixed search | 5.46 | 5.45 | 8.48 |
| Missing element | 8.76 | 8.31 | 11.88 |
| Early match | 11.13 | 11.37 | 3.85 |

Mixed search has substantial variation. In the first 1,024-element
comparison, paired times (Preview 37 divided by Preview 36) had a
median of 0.996 and quartiles of 0.962 and 1.056. With **the same
executable files** and more iterations, 24 rotations gave 53.95
and 54.07 ms respectively, with a paired median of 1.010. Paired
medians for 1,023 and 2,048 elements were 1.024 and 1.007.

For the 1,023-element search the 138 bytes from the first pairwise
load to the end of the function were identical. Across 17 placements
the median ratio was 0.992 and the quartiles were 0.987 and 1.011.
The measurements do not establish a general search speedup.

The [six-loop benchmark](../bench/f64_loops.md) varies length, changes an
element or a scalar input each round and checks the final digest.
The following table uses 1,024 elements and about 4.19 million operations
of the inner loop. Sums have 20 measurements per executable and the
other rows have 12. The full results include lengths 31 and 257.

| Loop | Preview 36 | Preview 37 | GCC |
| --- | ---: | ---: | ---: |
| Explicit sum | 9.87 | 2.89 | 2.76 |
| Built-in sum | 2.78 | 2.78 | 2.76 |
| Dot product | 10.54 | 4.54 | 2.79 |
| Polynomial | 10.87 | 3.13 | 2.87 |
| Recurrence | 18.91 | 5.58 | 5.58 |
| Oscillator | 47.44 | 14.41 | 14.06 |

### What happened on short inputs

A seven-element array scan exposed an avoidable conversion cost. In an
early build the median of the 17 placement ratios was 1.022 relative
to Preview 36. A second experiment held the addition address fixed
between three development builds at each placement. Moving the threshold
load changed the timings inconsistently. Converting directly from XMM0
removed two transfers. Against Preview 36 the median ratios in that
experiment were 1.005 for the early build, 0.992 after rescheduling
and 0.903 with direct conversion. The early build and the rescheduling
control are not release binaries. The verification kit keeps those
records separate from the final measurements.

In the final release comparison the seven-element built-in scan took
8.13 and 7.49 ms over 16 rotations. Extending that workload gave 41.05
and 37.11 ms over 24 rotations. All 24 pairs favored direct conversion,
with a median ratio of 0.913. The median of 17 placement ratios was
0.920. Searching for a value at the beginning of the same array produced
a paired median ratio of 1.003 and still took about 2.4 times the GCC
time in the longer run.

The six-loop benchmark's 31-element built-in sum took 2.30 ms on
Preview 36 and 2.41 ms on Preview 37. A longer run with the same binaries
gave 17.41 and 18.38 ms over 36 rotations. The paired median ratio was
1.053. Ratios at lengths 257 and 1,024 on that repeat were 1.002
and 1.002.

The first scalar addition through the end of that function occupies
the same 123 bytes in both releases. A shorter initialization moved
the loop by 117 bytes. A separate helper reached only two positions
modulo 64, so we also varied a negative-rounds branch in the caller.
We verified both paths and measured only positive rounds. Across 17
placements the median of the paired medians was 1.020, with quartiles
of 0.967 and 1.043. The original was slower by 4.6% in that series.

A second experiment kept the unmodified reference and added 64 inputs
covering every offset modulo 64 once. Across those 64 inputs the median
paired ratio was 0.993 (quartiles 0.976 and 1.026). Comparing medians
at matching offsets across different source files gave a ratio of 1.002
(quartiles 0.988 and 1.013). These checks show sensitivity to placement.
They do not remove the slowdown at the original position.

## Reproduce the checks

Use the [source and matching tools](../README.md) from the
[release](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.37-dev).
The additional [verification kit](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.37-dev/Gyeol-0.2.0-preview.37-dev-verification.zip)
includes independent controls, raw measurements and a script that
recomputes the statistics without running a benchmark. The [verification
record](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.37-dev/verification.json)
lists the commit, native builds, regression results, CI runs and checksums.
These timings describe the listed compiler inputs and one host. They
cannot establish an improvement in general application performance or
model reasoning costs.

[Preview 36 changes](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.36-dev/native/docs/changes.md)
