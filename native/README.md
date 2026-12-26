# Gyeol · An independent low-level language

**0.2.0-preview.35-dev** · [Changes](docs/changes.md) · [Releases](https://github.com/SakkijarvenPolkka/GyeolNative/releases) · [MIT](LICENSE)

Gyeol is an independent low-level language for x86-64, AArch64 and RV64IM. The seed and the compiler are written in Gyeol and Gyeol assembly. The goal is to build a high-level language from the ground up on this foundation. Programmers and AI agents can use `@spec` and `@machine_contract` on supported functions to check arithmetic and resource limits against the final machine code. The compiler produces Windows and Linux programs and exports verified functions as System V AMD64 ELF or Microsoft x64 COFF objects.

[Call a verified function from Windows](docs/kernel-abi.md#call-a-gyeol-function-from-windows).
Use `--target windows-x64` with `object`, `header` and `proof` on either
host. The Windows entry has separate register and unwind checks. The
resource and arithmetic evidence covers the common machine code body.

[Call a native library](docs/foreign.md) on Windows or Linux x64.
The [worker](examples/ffi/thread.gy) passes a Gyeol callback to an OS
thread and joins it. The [UDP example](examples/ffi/udp.gy) sends
a binary message to a local socket. Both print `42`. Only applications
that declare imports depend on the requested libraries. Check the ABI
and the lifetime of every address crossing that boundary.

[Run one program on a host and two boards](docs/systems.md).
The flat targets support integer functions and raw pointers. A separate
x64 EFI target accepts the firmware's image handle and system table.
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

Ordinary functions can pass more than eight arguments and keep more than 32 locals alive. Arrays, extra bindings and wide calls share a checked 4,480-word extension per activation. Entry points and kernel ABIs retain their existing signatures.

## Core source conventions

Every function declares its result, including `->unit`. Write each
parameter type, use braces around the body and terminate simple
statements with semicolons. Update with `=` and append with `vec_push`.
See [the migration guide](docs/frontend.md#migrating-a-core-source) for
indexed updates, collections and contract ordering. The high-level example
retains its own grammar.

## Run your first program

Extract the Windows x64 or Linux x64 archive and open its `native` directory. For a repository checkout or a source archive, [start with a trusted seed](docs/selfhost.md) first. The CLI creates new files only. Use fresh output names when repeating commands.

**Windows x64 · PowerShell**

~~~powershell
.\build\gyeol.exe --version
.\build\gyeol.exe build examples\affine.gy -o build\affine.exe
.\build\affine.exe
~~~

**Linux x86-64**

~~~sh
./build/gyeol-linux-x64 --version
./build/gyeol-linux-x64 build examples/affine.gy -o build/affine
./build/affine
~~~

[affine.gy](examples/affine.gy) prints `41` for this input. If your archive extractor dropped the Linux executable bit, run `chmod +x build/gyeol-linux-x64` first.

## Process a binary file

Choose an uncompressed 24-bit or 32-bit Windows BMP and a fresh output.
Existing directories are supported. The no-argument form reads raw stdin
and writes the complete result to stdout.

~~~powershell
.\build\gyeol.exe build examples\bmp.gy -o build\bmp.exe
.\build\bmp.exe input.bmp gray.bmp
~~~

~~~sh
./build/gyeol-linux-x64 build examples/bmp.gy -o build/bmp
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
"$cc" check examples/affine.gy --json
"$cc" proof examples/affine.gy -o build/affine.json
"$cc" inspect examples/affine.gy
~~~

1. In a copy, change `return product + bias` to `return product - bias` and run `check` on that copy. The checker reports `S324 spec_mismatch` at the subtraction. For inputs `[0, 0, 1]` the reference returns 1 and the decoded code returns -1.
2. Restore the addition. Change `max_bytes` to 10. The arithmetic is unchanged, but the emitted symbol occupies 11 bytes and the compiler rejects it.

The signed argument ranges are inclusive. The default scalar `@spec` checks up to 65,536 tuples. The [polynomial profile](docs/kernel-abi.md#polynomial-scalar-proofs) proves larger domains for integer sums and products. A Gyeol call outside a declared input range traps with `R008`. External callers are responsible for the domain. The generated debug header can check it. [Clamp offset](examples/clamp_offset.gy) exercises signed extrema and a domain crossing 2³². `max_instructions` bounds the physical instruction count, including RET.

## Use the same code in an application and a library

[byte_pipeline.gy](examples/byte_pipeline.gy) allocates two byte slices and passes them to fill, copy, search and sum functions. Its channel swap is written as an expression with a lane formula. Build the complete program or export the checked symbol from that file.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" check --export examples/byte_pipeline.gy --json
"$cc" build examples/byte_pipeline.gy -o build/pipeline
./build/pipeline
"$cc" object examples/byte_pipeline.gy -o build/pipeline.o
"$cc" header examples/byte_pipeline.gy -o build/pipeline.h
"$cc" proof examples/byte_pipeline.gy -o build/pipeline.json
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

## Compare complete memory loops

The optional tools archive includes [ordinary Gyeol loops](bench/memory.gy) and [C controls](bench/memory.c) for summation with `for` and `while`, transformation, checksum, search, conditional accumulation, early exits, row scoring and adjacent-byte comparisons. From the source tree with a compiler in `build/`, use `python3 -I -B -S bench/memory.py --out build/memory.json`. Include `--previous PATH` for a previous executable. Timed work includes initialization on both sides. C allocates its buffers before the timer. The report records raw ticks, invocation order and the static scheduling decisions. See [the benchmark method](docs/backend.md).

## Optional C++ comparison on Linux

Use the [separate developer tools](#optional-development-checks) for this comparison.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" object examples/premultiply_rgba8.gy -o build/rgba8.o
"$cc" header examples/premultiply_rgba8.gy -o build/rgba8.h
c++ -std=c++17 -O3 -march=x86-64 -msse2 -mno-avx -Ibuild bench/rgba.cpp build/rgba8.o -o build/rgba
./build/rgba
~~~

The [driver](bench/rgba.cpp) compares a single call over a 3840 × 2160 image with a separate SSE2 implementation. Nine balanced blocks of sixteen pairs report order-sensitive timing differences and an interquartile interval. This example uses the default ELF64 output on either host. See the [Windows link test](tests/coff.py) for the Microsoft ABI.

## Rebuild with Gyeol

The full compiler can rebuild itself directly. The smaller seed can rebuild itself and produce the first stage of an optimizing compiler. [The rebuild guide](docs/selfhost.md) covers promotion, cross compilation, release transitions and trust.

~~~powershell
.\build\gyeol.exe rebuild -o build\next.exe
.\build\next.exe rebuild -o build\cross-linux --target linux-x64
~~~

~~~sh
./build/gyeol-linux-x64 rebuild -o build/next
./build/next rebuild -o build/cross.exe --target windows-x64
~~~

## Start with the Gyeol seed

~~~powershell
.\build\gyeol-seed.exe rebuild -o stage.exe
.\stage.exe rebuild -o optimized.exe
.\optimized.exe rebuild-history -o history.exe
~~~

~~~sh
./build/gyeol-seed-linux-x64 rebuild -o stage
./stage rebuild -o optimized
cmp build/gyeol-linux-x64 optimized
~~~

## Optional development checks

Run the following from a checkout with a built compiler. For a release
archive, first copy the matching tools archive’s `native/` contents into
the platform archive’s `native/` folder. All files in the overlay are new.
The tools archive contains the Python development scripts and external C, C++
and assembly consumers. The separate verification archive includes replay scripts. On Windows substitute `python` for `python3`.

~~~sh
python3 -I -B -S bootstrap/catalog.py --check
python3 -I -B -S bootstrap/portable.py
python3 -I -B -S tests/run.py
python3 -I -B -S bench/frontends.py
python3 -I -B -S bootstrap/package.py --write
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
