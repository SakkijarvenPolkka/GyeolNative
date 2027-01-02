# Gyeol · An independent low-level language

**0.2.0** · [Changes](docs/changes.md) · [Download](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0) · [Preview 44](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.44-dev) · [MIT](LICENSE)

Gyeol is an independent low-level language. Its compiler runs on Windows and Linux x86-64 and can also generate code for AArch64 and RV64IM boards. The seed and the compiler are written in Gyeol and Gyeol assembly. The goal is to build a high-level language from the ground up on this foundation. Programmers and AI agents can use `@spec` and `@machine_contract` on supported functions to check arithmetic and resource limits against the final machine code.

## Project certification in 0.2.0

Ordinary check, build, proof, header, object and verify require a separately approved project policy. The native host starts a sibling policy driver and a separate verifier. Each function, including the entry point, needs `@spec`, `@machine_contract` and `nmh:data`. An unconfigured compiler refuses these commands. Start with the [Windows offline kit](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0/Gyeol-0.2.0-win64-offline.zip) or the [Linux offline kit](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0/Gyeol-0.2.0-linux-x64-offline.zip). Verify its SHA-256, extract it into an empty directory and follow the top-level README. The smaller platform archive requires the matching tools overlay for the complete test suite.

Read the [installation and migration guide](docs/rc4.md), [profile limits](docs/closed-project.md) and [release gates](docs/release-readiness.md). Project certification covers a closed tree of pure i64 functions in one file on Windows or Linux x64. The standalone language and scalar proofs described below have a wider scope. Use explicit `dev` for existing applications, loops, FFI, floating point, firmware and unsupported programs. A development result carries no project certificate.

**The compiler also supports extended standalone proofs, paged storage and streamed snapshots.** See [changes](docs/changes.md). The [verifier archive](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0/Gyeol-0.2.0-verifiers.zip) contains the standalone x64 replay tools for Windows and Linux.

**0.2.0 RC1 introduces No More Hardcoding.** Try the
[arithmetic and resource checks](docs/changes.md#try-the-rc1-checks)
and the [offline image comparison](docs/scalar-image.md).
[Source variants](docs/generalization-review.md) exercise vector and matrix
loops. They check numerical results separately from optimization coverage.

Preview 44.1 schedules [binary32 vector writes](docs/changes.md#reproduce-the-vector-comparison)
and can process four independent elements in one instruction.
[Try the f32 example](docs/changes.md#store-and-compute-with-f32) or
use [distinct integer fields](docs/distinct.md#value-records-and-byte-layouts)
to keep identifiers apart. Preview 44 also groups independent matrix
columns in eligible x64 loops. When a requested output is refused,
[look up the reason](docs/parallel.md#why-an-output-was-refused).

[Build the packet example](docs/changes.md#preview-42--read-and-update-a-binary-packet) to read a byte layout, check the
header length and update two fields. Use a [slice](examples/packet.gy) to
lend the payload to a helper and the [endian module](stdlib/endian.gy) to
decode unaligned samples.

The [extended scalar checker](docs/spec-extended.md) derives the input count
from the function signature for [native leaves](docs/scalar-proof-v8.md) and
[Portable plans and linked images](docs/scalar-portable.md). On Linux and Windows, choose i64, f32 or f64 independently for
each input and the result. See the [mixed example](examples/scalar_mixed.gy).
By default it checks each tuple in domains of up to 65,536
combinations and selects a proof automatically for larger domains. Use
[proof: auto](examples/spec_auto.gy) to try symbolic methods on small
domains too. Run `capabilities --json` on the compiler or
either independent tool to see its limits. The compiler supports
standalone formulas with an i64 interface for
[bare-x64](docs/bare-scalar.md). You can also [compare observed results](docs/scalar-io.md)
or [replay a hosted scalar proof](docs/scalar-proof-targets.md).
The [optional CLI](docs/scalar-io.md#one-command-for-three-checks)
selects source, proof or observation checks and returns one JSON verdict.
The 0.2.0 compiler includes the [extended checks](docs/spec-extended.md). To rebuild from source, start with the released RC3 compiler.
[Code and frame storage](docs/selfhost.md#source-and-image-storage) grows
with each program. The linker checks nonnegative i64 offsets and emits position-independent distant references. ELF64 consumes the shared placement directly. PE and EFI retain their format-specific DWORD checks.
Read external data with [read_bytes_at](docs/memory.md#binary-files-and-constant-tables)
in hosted code or [EFI file services](docs/systems.md) before ExitBootServices.
[Incremental builds](docs/incremental.md) replay large snapshots through
checked windows.

## Choose a target

From `native/`, run the full compiler with `.\build\gyeol.exe --help`
on Windows or `./build/gyeol-linux-x64 --help` on Linux. Both hosts
can generate every target below. Pass the same `--target` to `check`
and `build`, or to `check-many` and `build-many`.

Place compiler options anywhere after the command.
Keep each option and its value together. Input files stay in their original
order, including when an option separates them. For example,
`check --json main.gy --target linux-x64` and
`check main.gy --target linux-x64 --json` are equivalent.
Specify each option once. For a path starting with a dash, use `./-data.gy`.
An invalid option returns S500 with a message and usage.

By default, an existing output is protected (S503). To replace it only
after success, add `--force` or `--overwrite` once to `build`, `build-many`,
`object`, `header`, `proof`, `ir-pack` or `ir-dump`. For example,
`build main.gy -o answer.exe --overwrite` keeps the previous program if
compilation fails. Use a new path for compiler rebuilds.
If the destination exists and you did not request replacement, the
compiler keeps the compact `{"ok":false,"code":"S503"}` response. Run
`gyeol explain S503` for guidance. When replacement was requested,
check `outputReason` and `message`. OS failures also identify
the operation in `outputStage` and give the native error in the
[output diagnostic](docs/parallel.md#why-an-output-was-refused).

[Distinct integers](docs/distinct.md) let you distinguish a length from
an offset in records, fixed layouts, freestanding word code and SIMD
kernel signatures. The named vector example produces `42`.

For [local incremental builds](docs/incremental.md), add
`--incremental FILE` to `build`, `build-many` or `rebuild`. Keep the cache
private and separate from every input and output. To limit parallel
workers, use [`--jobs N`](docs/parallel.md) with `build` or
`build-many`. The default is one. See the [two-build example](docs/changes.md#build-twice-then-edit).

| Target | Program or image | Verified function export |
| --- | --- | --- |
| `windows-x64` | PE32+ program | COFF, Microsoft x64 |
| `linux-x64` | ELF64 program | ELF64, System V AMD64 |
| `bare-x64` | Flat x86-64 code | [Standalone i64 arithmetic report](docs/bare-scalar.md) only |
| `bare-arm64` | Flat AArch64 code | Unavailable |
| `bare-rv64` | Flat RISC-V RV64IM code | Unavailable |
| `uefi-x64` | PE32+ EFI application | Unavailable |

Program builds default to the host. **Exports default to `linux-x64`
even on Windows.** For hosted exports, use the same target for `check --export`, `object`,
`header` and `proof`. An extension such as `.obj` cannot select COFF.
In Preview 35, a mismatched pair could link and pass incorrect arguments.
When upgrading, [regenerate the header, object and proof together](docs/kernel-abi.md#match-a-header-to-an-object)
and recompile callers. C calls and machine calling conventions stay
the same. The linker checks for a matching external name.
Preview 36 and 37 can share an object with the same `linkSymbol`.
Regenerate headers and recompile callers to remove the former macros.
For callbacks, keep the pointer you registered. Two translation units
can have different addresses for the same inline wrapper. Use C11
or C++17 explicitly for [dialect-sensitive names](docs/kernel-abi.md#accepted-source).
[Export a System V object](docs/kernel-abi.md#export-a-system-v-object) or
[call a Windows export](docs/kernel-abi.md#call-a-gyeol-function-from-windows).
The Windows entry has separate register and unwind checks. The resource
and arithmetic evidence covers the common machine code body.

[Call a native library](docs/foreign.md) on Windows or Linux x64.
The [worker](examples/ffi/thread.gy) passes a Gyeol callback to an OS
thread and joins it. The [UDP example](examples/ffi/udp.gy) sends
a binary message to a local socket. Both print `42`. Only applications
that declare imports depend on the requested libraries. Check the ABI
and the lifetime of every address crossing that boundary.

[Run one program on a host and two boards](docs/systems.md).
Use `.gy` sources with integer operations and raw pointers for the flat
images and x64 EFI application. These targets omit hosted services,
floating point, GIR input and `--timed`. EFI firmware supplies an image
handle, a system table and a stack.
The [page allocation example](docs/systems.md#taking-pages-after-exitbootservices-in-qemu)
takes control after `ExitBootServices`. Run it only in QEMU.
The full hosted language runs on Windows and Linux x86-64. Use
`@unsafe` explicitly for raw memory access and inline assembly.
The programmer owns the validity and lifetime of those addresses.

[The small compiler](examples/frontend.gy) uses public Gyeol to translate
a language with integer functions, loops, ordinary `if` and `else` blocks,
short-circuit conditions and checked byte buffers. In the
[distance example](examples/contrast.txt), the reference measures the
width of an interval and the implementation takes an absolute difference.
[Build it from one file](docs/frontend.md#try-the-complete-path) to check
the emitted function on every pair of bytes. `@spec` works by itself.
Add `@machine_contract` for explicit resource limits.

The seed, compiler and default applications run without an external
language runtime. Windows uses OS APIs and Linux uses direct system calls.
The [native dependency tests](tests/runtime_deps.py) check both formats.

The distribution includes a [Gyeol bootstrap compiler](src/seed.gy) and assembles its own program runtimes from named instructions. The platform downloads include both executables and the sources needed for a native rebuild. The [previous release](docs/selfhost.md#release-transition-policy) can bootstrap this source tree.

Ordinary functions can pass more than eight arguments and keep more than 32 locals alive. Arrays, extra bindings and wide calls share a checked extension sized from each function’s measured requirements. Entry points and kernel ABIs retain their existing signatures.

## Core source conventions

Every function declares its result, including `->unit`. Write each
parameter type, use braces around the body and terminate simple
statements with semicolons. Update with `=` and append with `vec_push`.
Chain conditions with `else if`. Use [`@layout` and field queries](docs/systems.md#checking-an-external-memory-layout)
when describing an external record.
See [the migration guide](docs/frontend.md#migrating-a-core-source) for
indexed updates, collections and contract ordering. The high-level example
retains its own grammar.

## Run your first program

Extract the Windows x64 or Linux x64 archive and open its `native` directory. For a repository checkout or a source archive, [start with a trusted executable](docs/selfhost.md#from-source-only) first. The examples use fresh output names. See [how to replace an output explicitly](docs/parallel.md#replacing-an-output) before repeating a command.

**Windows x64 · PowerShell**

~~~powershell
.\build\gyeol.exe --version
.\build\gyeol.exe dev build examples\affine.gy -o build\affine.exe
.\build\affine.exe
~~~

**Linux x86-64**

~~~sh
./build/gyeol-linux-x64 --version
./build/gyeol-linux-x64 dev build examples/affine.gy -o build/affine
./build/affine
~~~

[affine.gy](examples/affine.gy) prints `41` for this input. If your archive extractor dropped the Linux executable bit, run `chmod +x build/gyeol-linux-x64` first.

## Process a binary file

Choose an uncompressed 24-bit or 32-bit Windows BMP and a fresh output.
Existing directories are supported. The no-argument form reads raw stdin
and writes the complete result to stdout.

~~~powershell
.\build\gyeol.exe dev build examples\bmp.gy -o build\bmp.exe
.\build\bmp.exe input.bmp gray.bmp
~~~

~~~sh
./build/gyeol-linux-x64 dev build examples/bmp.gy -o build/bmp
./build/bmp input.bmp build/gray.bmp
./build/bmp < input.bmp > build/pipe.bmp
~~~

Shell redirection can replace an existing file. Use the two-path form
for exclusive creation. In that mode the program prints the number of
bytes written on success. Invalid data and name collisions produce
a diagnostic on standard error and exit status 2. They leave the source
and destination untouched. The 32-bit path calls a checked `u8x4`
kernel. The 24-bit path excludes row padding before conversion.
The [format checks](tests/binary.py) compare every output byte, including
row padding, a fourth channel, optional metadata and trailing bytes.

## Try two independent failures

Use [affine.gy](examples/affine.gy) to try an arithmetic error and a machine budget error.

~~~gy
@spec { range0: 0 31 range1: 0 31 range2: 0 63 result: add(mul(x0, x1), x2) }
@machine_contract {
    target: x86_64 max_bytes: 32 max_stack: 0 max_branches: 0
}
fn affine(value:i64, factor:i64, bias:i64)->i64 {
    let product = value * factor;
    return product + bias;
}
~~~

From a Linux release directory, run the following commands. On Windows use `.\build\gyeol.exe` with the same arguments.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" context --budget 2000
"$cc" dev check examples/affine.gy --json
"$cc" dev proof examples/affine.gy -o build/affine.json
"$cc" inspect examples/affine.gy
~~~

1. In a copy, change `return product + bias` to `return product - bias` and run `check` on that copy. The checker reports `S324 spec_mismatch` at the subtraction. For inputs `[0, 0, 1]` the reference returns 1 and the decoded code returns -1.
2. Restore the addition. Change `max_bytes` to 10. The arithmetic is unchanged, but the emitted symbol occupies 11 bytes and the compiler rejects it.

Native scalar `@spec` and `@machine_contract` accept one or more i64 inputs with inclusive signed ranges. A machine contract alone makes no arithmetic claim. The [grid delay](examples/pop_delay.gy) checks all 2,401 pairs of cells on a 7 × 7 board. The [polynomial profile](docs/kernel-abi.md#polynomial-scalar-proofs) proves integer sums and products. [Automatic proofs](docs/kernel-abi.md#automatic-scalar-proofs) also cover signed selections, bit operations and shifts by a literal count. The compiler expands [input-dependent `for` and `while` loops and guarded direct recursion](examples/scalar_flow.gy) when it can bound the expansion over every declared input. Guarded mutual recursion works with [integer](examples/scalar_mutual.gy) and [floating-point](examples/scalar_real_cycle.gy) functions, including pure helpers. Every call to a contracted function must stay within its declared ranges.

On Linux and Windows, use [direct f32 or f64 arguments](examples/scalar_direct.gy), [mixed signatures](examples/scalar_mixed.gy) or the [i64 bit-pattern interface](examples/scalar_float.gy). Floating-point ranges specify IEEE encodings. The checker compares result bits. An export with more than six arguments selects [v8](docs/scalar-proof-v8.md). Otherwise, an export that combines two or more types across its arguments and result selects [manifest v7](docs/scalar-proof-v7.md) for the module.

In a native leaf, [explicit `fma`](examples/scalar_fused.gy) rounds once. Executing it requires FMA3 with AVX enabled by the operating system. [Elementary functions](examples/scalar_math.gy) support `sin`, `cos` and `exp` on [−2, 2] and natural `log` on [0.5, 2]. Verification checks the specified sequence of rounded operations. See the [v6 error bounds](docs/scalar-proof-v6.md) and [extended scalar profile](docs/spec-extended.md). For full-domain software math, [`proof: portable`](docs/scalar-portable.md) checks an operation plan. Native instruction bytes and machine budgets are outside that claim.

For optional input data-flow checks, put `nmh: data` before `result`. See [policy and limitations](docs/scalar-portable.md#signatures-and-optional-source-policy).

Use `proof: exhaustive` to require a complete sweep. Put `work: N` after the ranges and before the proof mode to assign a separate allowance to that function. Each unit covers 65,536 elementary operations. The bitvector proof first compares whole words and can split input ranges to check for reference overflow. If the decision diagram runs out of resources, a complete sweep can still finish a small domain within the allowance. An incomplete proof blocks publication.

A Gyeol call outside a declared input range traps with `R008`. External callers are responsible for the domain. The generated debug header can check it. [Clamp offset](examples/clamp_offset.gy) exercises signed extrema and a domain crossing 2³². `max_instructions` bounds the physical instruction count, including RET.

## Use the same code in an application and a library

[byte_pipeline.gy](examples/byte_pipeline.gy) allocates two byte slices and passes them to fill, copy, search and sum functions. Its channel swap is written as an expression with a lane formula. Build the complete program or export the checked symbol from that file.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" dev check --export examples/byte_pipeline.gy --json
"$cc" dev build examples/byte_pipeline.gy -o build/pipeline
./build/pipeline
"$cc" dev object examples/byte_pipeline.gy -o build/pipeline.o
"$cc" dev header examples/byte_pipeline.gy -o build/pipeline.h
"$cc" dev proof examples/byte_pipeline.gy -o build/pipeline.json
~~~

The application prints `181`. The ELF object exports `swap_components` without application startup or a Gyeol runtime. A single symbol table drives both outputs. A module without `main` can be checked, queried, inspected, extracted and exported. The application build requires `main`.

* [Core module and memory rules](docs/memory.md) cover byte views, ownership, bounds and the scalar profile.
* [Machine and buffer ABI](docs/kernel-abi.md) documents SIMD layouts, native calling conventions, proof budgets and C interop.
* [The backend guide](docs/backend.md) describes what is checked, which paths share code and what remains separate.

## Choose a reference formula

| Example | Check |
| --- | --- |
| [PCM16](examples/pcm_double.gy) | Signed saturation over every 16-bit input, including the two-byte tail |
| [RGBA8](examples/premultiply_rgba8.gy) | Color and alpha over all 65,536 pairs per distinct result, with lane dependencies checked first |
| [Luma](examples/luma.gy) | Weighted RGB conversion over 16,777,216 triples, plus alpha preservation |
| [Small compiler](examples/contract_compiler.gy) | Translate separate postfix formulas for a reference and a body, mapping diagnostics to original UTF-8 bytes |

An exhaustive result concerns the stated formula and input domain. The machine limits apply to the byte interval named by the report. Neither test predicts runtime or proves that a formula expresses the intended behavior. Unverified arithmetic remains explicitly unverified.

## Replay hosted scalar arithmetic

Build the [checker](verify_scalar.gy) as an ordinary Gyeol program.
Use relative input paths under the working directory. Create new outputs.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" dev build verify_scalar.gy -o build/gyeol-verify
"$cc" dev proof examples/scalar_proof.gy -o build/scalar.json
"$cc" dev object examples/scalar_proof.gy -o build/scalar.o
./build/gyeol-verify build/scalar.json --object build/scalar.o
~~~

The checker independently replays the supported arithmetic method.
[Symbolic](docs/scalar-symbolic.md) and [piecewise](docs/scalar-pieces.md)
proofs use the raw report without a v1 or v2 manifest.
It reads the indicated bytes and physical symbols without executing the
object. Omit `--object` for inline evidence only. Add `--manifest FILE`
with an object to check a separately trusted manifest. Use `--work N`
to set the replay allowance independently of the compiler. Check for
[v8](docs/scalar-proof-v8.md) and [v7](docs/scalar-proof-v7.md) first. Otherwise use
[v6](docs/scalar-proof-v6.md) for the whole module if any export has a
direct f32 or f64 signature or any reference uses a fused or elementary
function. Otherwise use [v5](docs/scalar-proof-v5.md) for a floating
arithmetic reference, then [v4](docs/scalar-proof-v4.md) if any export has five
or six inputs, a shift in the formula, more than 32 terms or more than 12
nested reference operations. Otherwise apply the
[v3 selection rules](docs/scalar-proof-v3.md).
Neither a digest nor a correct arithmetic result establishes provenance.
The [extended resource profile](docs/leaf-resources.md) requires an
object and checks only its listed fields. Other machine obligations and
buffer kernels remain outside the independent arithmetic checker.
See [target selection and static counts](docs/scalar-proof-targets.md)
and the separate [bare-x64 arithmetic report](docs/bare-scalar.md).

## Recheck a table of observed integers

Run the [I/O checker](recheck_scalar.gy) with a trusted `gyeol.scalar-io` v1
statement and a file of observed integers. The statement sets the number
of signed i64 inputs. Each line is a JSON array of inputs followed by the
result. Use relative paths and fresh output names.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" dev build recheck_scalar.gy -o build/gyeol-recheck
"$cc" dev build examples/scalar_io.gy -o build/gap
./build/gap > build/gap.jsonl
./build/gyeol-recheck examples/scalar_io.json build/gap.jsonl
~~~

The [example statement](examples/scalar_io.json) declares all 165 input pairs.
Exhaustive ranges advance argument zero first. Listed coverage takes `inputs`
in place of `inputRanges` and visits each distinct tuple in the stated order.
A successful verdict covers only those rows. See [the two input formats](docs/scalar-io.md).
For a hosted proof, `gyeol-verify` can check a [matching manifest](docs/scalar-proof-targets.md)
along with the proof and object. The
[paired example test](tests/scalar_io_interop.py) exercises both commands
with the same integer formula when the tools archive is present.

## Compare complete memory loops

The optional tools archive includes [ordinary Gyeol loops](bench/memory.gy) and [C controls](bench/memory.c) for summation with `for` and `while`, transformation, checksum, search, conditional accumulation, early exits, row scoring and adjacent-byte comparisons. From the source tree with a compiler in `build/`, use `python3 -I -B -S bench/memory.py --out build/memory.json`. Include `--previous PATH` for a previous executable. Timed work includes initialization on both sides. C allocates its buffers before the timer. The report records raw ticks, invocation order and the static scheduling decisions. See [the benchmark method](docs/backend.md).

## Optional C++ comparison on Linux

Use the [separate developer tools](#optional-development-checks) for this comparison.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" dev object examples/premultiply_rgba8.gy -o build/rgba8.o
"$cc" dev header examples/premultiply_rgba8.gy -o build/rgba8.h
c++ -std=c++17 -O3 -march=x86-64 -msse2 -mno-avx -Ibuild bench/rgba.cpp build/rgba8.o -o build/rgba
./build/rgba
~~~

The [driver](bench/rgba.cpp) compares a single call over a 3840 × 2160 image with a separate SSE2 implementation. Nine balanced blocks of sixteen pairs report order-sensitive timing differences and an interquartile interval. This example uses the default ELF64 output on either host. See the [Windows link test](tests/coff.py) for the Microsoft ABI.

## Rebuild with Gyeol

Run these commands in the platform archive’s `native` directory with fresh output names. The full compiler can rebuild itself directly or generate the other platform’s compiler. For a checkout or source archive, follow [the source-only instructions](docs/selfhost.md#from-source-only).

~~~powershell
.\build\gyeol.exe rebuild -o build\next.exe
.\build\next.exe rebuild -o build\cross-linux --target linux-x64
~~~

~~~sh
./build/gyeol-linux-x64 rebuild -o build/next
./build/next rebuild -o build/cross.exe --target windows-x64
~~~

## Start with the Gyeol seed

The smaller seed only bootstraps the compiler. Use the full compiler for
`check` and `build` on user programs. The first `rebuild` below produces
a full compiler using the seed’s stack emitter. The second produces an
optimized compiler. Compare that result with the matching release.

~~~powershell
.\build\gyeol-seed.exe rebuild -o stage.exe
.\stage.exe rebuild -o optimized.exe
Get-FileHash .\build\gyeol.exe,.\optimized.exe
~~~

~~~sh
chmod +x build/gyeol-seed-linux-x64 build/gyeol-linux-x64
./build/gyeol-seed-linux-x64 rebuild -o stage
./stage rebuild -o optimized
cmp build/gyeol-linux-x64 optimized
~~~

The [rebuild guide](docs/selfhost.md) also explains how to reproduce the
smaller seed and build the separate Windows history tool.

## Optional development checks

Run the following from a checkout with a built compiler. For a release
archive, first copy the matching tools archive’s `native/` contents into
the platform archive’s `native/` folder. All files in the overlay are new.
The tools archive contains the Python development scripts and external C, C++
and assembly consumers. The separate verification archive includes replay scripts. On Windows substitute `python` for `python3`.

~~~sh
python3 -I -B -S bootstrap/catalog.py --check
python3 -I -B -S bootstrap/portable.py
# Run these from native in a checkout or an extracted offline kit.
python3 -I -B -S tests/run.py --mode dev
python3 -I -B -S bench/frontends.py
python3 -I -B -S bootstrap/package.py --write
python3 -I -B -S bootstrap/package.py --offline --write
~~~

The [paired examples](bench/frontends.py) run during the suite. Pass
`--vocab PATH` to either command to count finished source with a local
`o200k_base.tiktoken` file. See [measurement limits](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.31-dev/native/docs/changes.md#what-the-token-counts-measure).

The [suite](tests/run.py) includes the [shared module](tests/unified.py), [scalar expressions and counterexamples](tests/scalar_contract.py), [equivalent rewrites](tests/contract_flow.py), [capacity](tests/scale.py) and [mutation](tests/spec_mutations.py) checks. It reports any skipped historical comparisons separately. The packaging command writes deterministic archives and per-file checksums under `build/packages`.

For optional integration tests on Linux with `cc` and `c++`, use a fresh output directory. On Windows supply `--zig PATH` for the validation driver.

~~~sh
python3 -I -B -S tests/link_kernels.py --out build/measure --luma --mutations --all-pixels
~~~

The [pixel sweep](tests/check_pixels.c) covers every RGBA value at four vector positions and three tail positions. It does not enumerate all joint combinations of neighboring pixels. The [RGB check](tests/check_luma.c) sweeps the three independent color channels.

[Language catalog](GPT.md) · [Editing](docs/editing.md) · [Generated IR](docs/target-v1.md) · [Roadmap](docs/next.md) · [Earlier releases](https://github.com/SakkijarvenPolkka/GyeolNative/releases)
