# Preview 38 · Large native programs

Preview 38 expands the size of native programs a full build can produce.
[Preview 37](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.37-dev)
is the compatibility reference. To rebuild Preview 38, follow the
[compiler and seed transition](selfhost.md#linux-compiler-workspace-transition).
Windows retains a direct bootstrap from the published Preview 37
compiler and seed. On Linux, the old issuer still writes the previous
writable segment size into its first compiler and seed images. Inspect
that difference separately before comparing subsequent full images.

## Which limits apply?

| Measurement | Boundary | Diagnostic |
| --- | --- | --- |
| One ordinary Gyeol function, from first instruction through return | 128 KiB | S405 |
| Program code | 1 GiB | S405 |
| Linked address span including data, constants, gaps and alignment | 2 GiB | S411 |
| Verified x64 kernel leaf | 64 KiB and any tighter declared contract | [Kernel ABI](kernel-abi.md) |

The compact placement covers up to and including 4 MiB of code when
every function fits 64 KiB. The compiler keeps the old placement for
these programs. A larger function can use extended storage without
moving the data section if the code still fits. The hosted linker moves
later sections by whole pages when it needs more room. Growth preserves
the signed 32-bit branch and RIP-relative encodings. An address or
encoded field that does not fit is an error.

For the standard hosted x64 frame, count the 29-byte prologue and
18-byte epilogue. A 131,025-byte instruction body fills the function
limit exactly. Inter-function padding counts toward the section.
The catalog uses `limits.bodyBytes` for the complete ordinary function.
The size test derives the shorter body measurement from the
instruction range between entry and exit.
[GIR1](target-v1.md) and the compiler's private bootstrap assembler
have their own checks. See [board targets](systems.md) for instruction
alignment and branch reach.

## Storage and diagnostics

The compiler grows its buffers as input arrives. Offsets and lengths
use checked 64-bit calculations before conversion to file-format fields.
The [memory layout](selfhost.md#source-and-image-storage) separates the
address space used by the compiler from that used by a generated program.
The limits describe representable sizes. An OS allocation can fail
earlier with S501. The Linux loader also needs enough space to start
the process.

A linked GIB1 file still carries two unsigned 32-bit lengths. Before
scanning declarations the reader now checks that the record section
ends with a complete end marker. A corrupt boundary can therefore give
S343 before a secondary error in the declaration. For a structurally
valid file the verifier still checks the linked function against its
declaration.

The contract language and proof formats are unchanged. The existing
polynomial method label can differ between `proof` and `inspect` or
`query`. For C consumers use project-specific export names. Avoid
library names such as `labs` and `llabs` and C23 keywords such as
`typeof` and `typeof_unqual`. A C compiler can reject a declaration
or substitute a built-in operation before linking.

## What was checked

The local test runs covered 85 suites on each host. Windows passed
19,960 checks and Linux passed 19,872. Five conditional symlink checks
could not run on Windows because the account lacked permission to
create links. Linux ran those checks. The [release report](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.38-dev/verification.json)
lists CI results separately.

Programs were built and run one byte below and above 4 MiB and 64 MiB,
and at exactly 4 MiB. The ordinary x64 function checks covered 65,535,
65,536, 65,537, 131,071 and 131,072 bytes. At 131,073 bytes the compiler
reported S405 without creating an executable. The 1 GiB and 2 GiB
endpoints were checked by arithmetic and relocation encoding only.
Board checks used emulation. No physical board test was performed.

A separate host dependency audit used positive and negative controls on
both operating systems. It has not been added to the CI workflow.
The regular executable import checks remain in the suite.

## Full build measurements

These are local wall time medians in milliseconds. Each build started
a fresh process with OS file caches retained. Each pair compared P37
with P38 on the same input. The edited case changes one literal and
rebuilds the entire program. The table uses the same compiler binaries
as the release, verified by SHA-256.

| Host | Lines | Pairs | Initial P37 / P38 | Edited P37 / P38 | P38 peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Windows | 12 | 40 | 26.575 / 25.514 | 26.827 / 25.159 | 7.777 |
| Windows | 10,000 | 12 | 207.258 / 203.958 | 204.126 / 202.727 | 10.602 |
| Windows | 100,000 | 8 | 2102.382 / 2007.382 | 2040.713 / 2041.222 | 25.156 |
| Linux | 12 | 40 | 2.906 / 0.855 | 2.782 / 0.802 | 2.004 |
| Linux | 10,000 | 12 | 142.688 / 145.372 | 149.986 / 145.904 | 4.754 |
| Linux | 100,000 | 8 | 1996.225 / 1969.161 | 1983.426 / 2035.196 | 20.379 |

Peak memory is the larger of the two input variants on a host. Windows
uses peak working set. Linux uses four separate GNU time samples for
each variant. The initial 10,000-line Linux median and both edited
100,000-line medians increased. The larger samples are noisy. No
million-line workload was run. Incremental and parallel compilation
are planned for Preview 39.

## Reproduce the checks

Run from `native`. Set `CC38` and `CC37` to absolute paths to the full
compilers for the current host. Use a fresh directory for every report.
The test drivers need the separate development tools. Native builds
use the compiler directly.

~~~sh
python3 -I -B -S tests/run.py --peer "$CC37"
python3 -I -B -S tests/x64_code_growth.py --compiler "$CC38" --baseline "$CC37" --stress 4
python3 -I -B -S tests/x64_code_growth.py --compiler "$CC38" --baseline "$CC37" --stress 64
python3 -I -B -S tests/link_limits_g09.py --compiler "$CC38" --reference "$CC37" --out build/links --large-objects
python3 -I -B -S tests/spec_stage1_compat.py --compiler "$CC38" --reference "$CC37" --out build/proof-compare
python3 -I -B -S bench/full_builds.py --baseline "$CC37" --candidate "$CC38" --lines 10000 --pairs 12 --out build/timing
~~~

The stress tests build and run programs near 4 and 64 MiB of emitted
code. The checks near 1 and 2 GiB use size calculations and relocation
encoders. [Startup](../tests/workspace_startup.py) and
[function sizing](../tests/size_replay.py) have separate regression tests.

The [paired benchmark](../bench/full_builds.py) starts a fresh process
for each full build, changes one literal and rebuilds the entire input.
It compares complete file bytes and executes the generated programs.
It leaves the OS file cache alone. Timings describe full builds only.

[Preview 37 changes and measurements](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.37-dev/native/docs/changes.md)
