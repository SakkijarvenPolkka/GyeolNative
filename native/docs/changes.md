# 0.2.0

[Install and migrate](rc4.md) · [Supported project profile](closed-project.md) · [Release checks](release-readiness.md)

- The default hosted commands require independent project approval, a specification and a machine contract for every function, NMH checks and separate replay of the finished product. Keep existing general programs on the explicitly uncertified `dev` path. Review the JSON status and the exit code together.
- Contracted entry functions and constant table lookups use the same compiler front end on both paths. The verifier still checks the original policy and program independently. Policy version 2 distinguishes named values, table entries, literals and results of direct calls. An ambiguous older policy requires manual review, approval of the new digest and a fresh installation.
- Integer identities can disappear from generated code without increasing the declared limits. Physical budgets still apply to the actual product. Normalization covers bounded families of expressions. A refusal can indicate an unsupported proof, a mismatch or an exhausted limit.
- Use `verify FILE -o OUTPUT --artifact object`, `--artifact header` or `--artifact proof` for the matching receipt. Executable verification remains the default. A receipt for one kind cannot substitute for another.
- The offline kit contains the compiler, seed, sources, issuer, examples and tests. Use the installation instructions at the root of the kit. Source upgrades start with the public RC3 compiler and seed. Earlier entries below describe their own versions.

# 0.2.0 RC3

[Installation and migration](rc3.md) · [Profile and evidence](closed-project.md) · [Release gates](release-readiness.md)

The hosted compiler now requires an approved policy, per-function specification, physical budget, NMH variants and independent final image replay by default.
Applications outside the supported pure integer profile use explicit `dev`. A successful development build reports `"certified":false`. Existing standalone proof profiles remain available in development mode.
Use the matching RC2 seed and compiler for the upgrade. Each host reissues four generations and compares the optimized compiler, small seed and cross-target products. Earlier release notes below describe their respective releases.

# 0.2.0 RC2

This integration combines the RC1 resource checks, image replay and
generalization tests with extended scalar proofs and the 64-bit linker
and cache. For independently runnable proof and scalar-I/O checks,
download [gyeol-verify and gyeol-recheck](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-rc.2/Gyeol-0.2.0-rc.2-verifiers.zip) or build them from source.

* Windows builds now test the scalar work limit with a valid executable
  path. A refusal must still report S359 and leave no artifact.
* [Parallel validation](parallel.md) keeps the historical RC1 checks
  against Preview 42. The RC2 70,000-function workload compares complete
  files with an independent serial compiler issued from the seed.
* Indexed byte operations preserve operand evaluation and the first
  failing access. The stream workload checks changed business rules as
  well as equivalent source edits and reuse of unchanged snapshots.

* For [scalar contracts](spec-extended.md) the signature determines input
  storage. The default sweep threshold is a policy setting. Larger input
  boxes can use polynomial grids, exact bitvector reasoning, automatic
  fallback or an explicitly funded sweep. [Piecewise proofs](scalar-pieces.md)
  keep a split flag per axis and charge the actual partition and grid work.
  Unsupported symbolic operations report `spec_path`. Exhausted work reports
  `spec_budget`. An incomplete proof never authorizes publication.
* Verify the object whenever a resource declaration supplies physical
  evidence. Use the raw report with [linked image replay](scalar-image.md)
  for resource or piecewise claims. [Portable bundles](scalar-portable.md)
  include a separate trusted rebuild check. The existing native manifests
  v1 through v8 still describe their published subsets.
* Source and function tables retain their initial ABI layout. Address
  calculations continue into separately allocated pages for additional
  files, functions, dependency records and indexes. The 64-bit intermediate
  image supports distant calls. PE and COFF fields retain their format widths.
* [GIC2](incremental.md) compares the producing executable during the
  checksum scan. The writer gathers the generated metadata from pages
  and streams the other sections into a temporary file. A warm hit still
  reads the snapshot. Use [external data](systems.md) for arbitrary
  64-bit offsets in hosted programs and chunked UEFI data.

## Rebuild and check RC2

Start in `native/` with a trusted RC1 compiler. Choose fresh output paths.
The platform workflow also rebuilds from pinned RC1 tool digests.

~~~sh
mkdir -p build
/path/to/rc1/native/build/gyeol-linux-x64 rebuild -o build/stage
build/stage rebuild -o build/gyeol-linux-x64
build/gyeol-linux-x64 rebuild -o build/repeated
cmp build/gyeol-linux-x64 build/repeated
build/gyeol-linux-x64 build verify_scalar.gy -o build/gyeol-verify
build/gyeol-linux-x64 build recheck_scalar.gy -o build/gyeol-recheck
python3 -IBS bootstrap/catalog.py --check
python3 -IBS tests/scalar_image_wide.py
python3 -IBS tests/incremental_stream.py
python3 -IBS tests/efi_boot.py --model
~~~

For the optional scale checks run `python3 -IBS tests/function_pages.py`
and `python3 -IBS tests/unit_pages.py --large` separately. The latter uses
a manifest with repeated empty units and a distinct last file. It tests
file indexing and diagnostics. The firmware model checks file protocol
behavior. Actual OVMF boot requires the separate QEMU run.

---

# 0.2.0 RC1 · No More Hardcoding

RC1 compares the results of equivalent programs and checks optional
properties of the final machine code. These checks have different scopes.
A formula can be wrong for the application even when every input agrees.
A function can meet a literal budget and still contain special cases.

## Try the RC1 checks

Use the platform archive and start in `native/` with fresh output names.
On Windows use `.\build\gyeol.exe` and add `.exe` to the verifier name.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" build verify_scalar.gy -o build/gyeol-verify
"$cc" check examples/scalar_proof.gy --json
"$cc" proof examples/scalar_proof.gy -o build/demo.json
"$cc" object examples/scalar_proof.gy -o build/demo.o
./build/gyeol-verify build/demo.json --object build/demo.o
~~~

* The [default sweep](scalar-proof-v1.md) still visits at most 65,536
  tuples and varies the first input fastest. [Auto](scalar-symbolic.md)
  tries a sweep, a complete polynomial grid, then a bounded exact
  bitvector decision for eligible inputs. `proof: symbolic` requests the
  last method explicitly. Its zero sweep count denotes a symbolic result.
  [Piecewise polynomials](scalar-pieces.md) require `proof: pieces`.
  A missing proof or exhausted budget fails the check.
* Declare [physical limits](leaf-resources.md) for immediate loads,
  referenced read-only bytes and control transfers. A branchless leaf can
  use conditional moves. Register-only leaves cannot load a lookup table,
  even with a positive data allowance. Ordinary code can still use tables.
* [Independent replay](decoded-evidence.md) checks supported decoded
  counts. [Image replay](scalar-image.md) binds the arithmetic object to
  symbols and a separately trusted rebuild of a hosted x64 executable.
  It does not authenticate the producer or verify unrelated code.
* [Loop regressions](generalization-review.md) distinguish lost optimization
  from wrong values. They vary local bindings, compare repeated reads with
  named values and exercise overlapping ranges and scalar tails. A changed
  index or an intervening write can invalidate reuse.
* File-scope integer constants can use static expressions. For example,
  `const WIDTH = 2 * (3 + 1);` evaluates to 8. A missing separator remains
  a syntax error. [Rebuild RC1 from Preview 44.1](selfhost.md#preview-441-to-rc1).

Measurements below belong to the versions named in their sections.

# Preview 44.1 · Checked binary32 vector writes

A direct replacement of an element in a hosted `vec[f32]` now reaches
the numeric loop scheduler. The following update uses a four-byte stride.

~~~gy
fn axpy(a:f32,x:vec[f32],y:mut vec[f32])->unit {
    for i in 0..vec_len(x) { y[i]=a*x[i]+y[i]; }
}
~~~

The [interval pass](backend.md#binary32-and-binary64-loops-on-x86-64)
can group four independent elements. It keeps the original multiply
and add separate. Offsets, bounds and forward dependencies are checked
before the first group. An invalid range goes through the checked loop
with its original diagnostic positions. A reduction such as a dot
product keeps scalar order. The eight-column matrix optimization still
requires `i64` or `f64`.

When a narrowing result stays in an XMM register, the compiler clears
the destination before conversion. A literal conversion in an eligible
loop executes in the preheader. Decimal literals still have type `f64`.
Use `f32_from_bits` when a specific binary32 encoding matters.
See [the cross-profile checks](../tests/f32_stores.py).

## Reproduce the vector comparison

With the matching tools overlay in `native`, choose an unused report path.

~~~sh
python3 -I -B -S bench/f32_writes.py --baseline /path/to/44/gyeol-linux-x64 --earlier /path/to/43/gyeol-linux-x64 --out build/paired.json
~~~

~~~powershell
python -I -B -S bench/f32_writes.py --baseline C:\p44\native\build\gyeol.exe --earlier C:\p43\native\build\gyeol.exe --out build\paired.json
~~~

The [driver](../bench/f32_writes.py) alternates execution order, checks
the digest of every output and records individual wall times. The table
shows median milliseconds for 12 process launches per binary after one
warmup on one Windows x64 laptop. Each vector run initializes the same
five buffers, performs 200 passes over 100,000 elements, then hashes the
output. Startup and initialization are included. Other work on the host
can affect these numbers.

| Operation | Preview 44 | Preview 44.1 |
| --- | ---: | ---: |
| `y[i]=a*x[i]+y[i]` | 78.3 | 33.4 |
| `y[i]=x[i]*to_f32(2.5)` | 71.1 | 31.3 |
| `y[i]=x[i]*w[i]+x[i]` | 98.8 | 54.5 |
| Narrow from `f64` | 58.2 | 49.4 |
| Convert from `i64` | 51.4 | 42.4 |

The separate `f64` control ran four 192 × 192 × 192 products per launch
in i-j-k order. Preview 43 took 68.4 ms, Preview 44 took 29.4 ms and
Preview 44.1 took 29.3 ms. The last two executables were byte-identical.
This measurement covers one source form and does not compare against C++.

`explain S202` lists `f32`, and the guide includes `array_sum` on
`f32` arrays. For protected outputs, use [the S503 guide](parallel.md#why-an-output-was-refused).
[Rebuild from Preview 44](selfhost.md#preview-44-to-441).

# Preview 44 · Single precision, matrix loops, distinct integers and output diagnostics

## Store and compute with f32

On Windows and Linux x86-64, use `to_f32` for an explicit conversion.
Arithmetic on two f32 values rounds at binary32 precision. The following
program prints 42. Save it as `answer44.gy` in the extracted `native`
directory and build it with a new output name.

~~~gy
fn main()->i64 {
    vec samples:f32;
    vec_push(samples, to_f32(10));
    vec_push(samples, to_f32(11));
    let total = samples[0] + samples[1];
    return trunc_i64(total * to_f32(2));
}
~~~

~~~sh
./build/gyeol-linux-x64 build answer44.gy -o build/answer44
./build/answer44
~~~

~~~powershell
.\build\gyeol.exe build answer44.gy -o build\answer44.exe
.\build\answer44.exe
~~~

Fixed arrays and vectors store each element in four bytes.
Ordinary record slots still occupy a word. Use `f32_bits` and
`f32_from_bits` for the bit representation and `to_f64` for widening.
See the [memory rules](memory.md) and [floating-point tests](../tests/f32_scalar.py).

## Process independent matrix columns together

For eligible nested loops over owning `vec[i64]` or `vec[f64]` inputs,
the [x86-64 backend](backend.md#binary32-and-binary64-loops-on-x86-64)
can accumulate eight adjacent output columns at once. Each output keeps
its original order of multiplication and addition. The checked path
handles the final partial group and any range or overlap that cannot
use the grouped path. The packed f32 layout uses its own four-byte
stride. [Matrix tests](../tests/matrix_bits.py) compare the output
words for different loop orders and build profiles.

## Keep distinct names at the type boundary

Two identifiers can share a storage width and still denote different
types. [Value records and byte layouts](distinct.md#value-records-and-byte-layouts)
now preserve field identities, including names declared in a later
input file. The four [freestanding targets](distinct.md#freestanding-code)
accept named integer words for parameters, locals and results. Passing
whole records by value there remains unsupported.

The [hosted x64 kernel examples](distinct.md#hosted-x64-kernels) show
which named lanes, packed words, lengths and result codes each profile
accepts. The existing machine representation, caller ABI, register
limits and proof domains still apply.

## Understand rejected outputs

`--force` and `--overwrite` still protect the source, compiler and cache.
For example, a destination that aliases an input reports `S503` and
`outputReason` set to `input_alias`. The `message` explains the refusal.
A failed OS operation can also include `outputStage` and its `win32`
or `errno` code. An OS code may cover more than one underlying cause.
Without a replacement flag, an occupied name keeps its original compact response.
See the [reason table](parallel.md#why-an-output-was-refused) and
[replacement checks](../tests/cli_output_reasons.py).

[Rebuild from Preview 43](selfhost.md#preview-43-to-44).

# Preview 43 · Scalar contracts, vector loops and CLI outputs

## Reuse the original scalar formula

The saturating addition, grid distance and bowling score from
[issue 18](https://github.com/SakkijarvenPolkka/GyeolNative/issues/18)
all failed with `S325` on Preview 42.5. All three original sources now
compile for both hosted targets. Their proof reports cover 65,280, 81
and 14,641 input tuples respectively. Changing the result in each body
still causes `S324` with a counterexample.

The [allocator](backend.md) tries the existing schedule first. When it
runs out of registers it can recompute a small shared expression at
its last use. Retries are bounded. The decoder checks the emitted bytes
under the same resource limits. Some valid expressions still get
`S325`. See the [placement tests](../tests/scalar_placement.py).

## Build again after an edit

In the platform archive's `native` directory, choose a new output name
for the first build. Both builds below produce an executable that prints
`41` with the unmodified example.

```sh
./build/gyeol-linux-x64 build examples/affine.gy -o build/affine43
./build/gyeol-linux-x64 build --overwrite -o build/affine43 examples/affine.gy
./build/affine43
```

Keep the input order and each option with its value. You can put options
before, between or after input files. Invalid or repeated options give
`S500`. Both hosts honor the exact application output path. On Windows,
use `.exe` or omit the suffix when you omit `--target`. An explicit
application target also accepts other suffixes. Use `./--target` for
a file literally named `--target`.

An existing output is protected by default (`S503`). Specify either
`--overwrite` or `--force` once to replace it on success. Keep the
destination separate from inputs and caches and use a single writer.
See [supported commands and filesystem limits](parallel.md#replacing-an-output).
Compiler rebuilds still need fresh names.

## Maze and loop measurements

In a counted loop that appends invariant words to distinct vectors,
the compiler can fill the spare capacity shared by all of them. Growth
still goes through the original operations in source order. Separately,
a scalar integer loop that computes both a quotient and a remainder
may reuse one division when the operands have not changed. See the
[vector tests](../tests/vector_fill.py) and [division tests](../tests/loop_divmod.py).

The table uses the [unmodified maze and its phase controls](https://github.com/SakkijarvenPolkka/GyeolNative/issues/19)
on one Windows x64 Ryzen 7 7735HS machine. Each entry is the median of
nine runs per version, alternating which version ran first. Times include
process startup. All printed fields matched. The full runs include both
searches and path reconstruction. The individual modes include maze
generation, so their times overlap.

| Original program arguments | Work | 42.5 ms | 43 ms |
|---|---|---:|---:|
| `200 200 1 20` | Full | 545.9 | 422.5 |
| `64 64 1 400` | Full | 1,118.8 | 852.2 |
| `400 400 1 6` | Full | 706.2 | 551.5 |
| `200 200 1 1000020` | Generate and checksum | 122.9 | 94.5 |
| `200 200 1 2000020` | Generate and run A* | 424.8 | 321.5 |
| `200 200 1 3000020` | Generate and run BFS | 245.7 | 191.6 |

Adding division reuse left the maze executable byte-identical to the
vector change alone. In separate programs, filling vectors took
579.3 → 206.2 ms, computing paired quotients and remainders took
329.3 → 177.0 ms, and the heap control stayed at 583.9 → 584.1 ms.
Those runs measure each sample in isolation. They do not establish a
general speed ratio for collections, machines or languages.

The [callback performance issue](https://github.com/SakkijarvenPolkka/GyeolNative/issues/21)
and [callback remainder issue](https://github.com/SakkijarvenPolkka/GyeolNative/issues/23)
remain open in this version. In the reported callback shape, both
`%` and `/` still fail with `S363`. The equivalent ordinary functions
compile. The scalar loop changes do not change callback code generation.

[Rebuild from Preview 42.5](selfhost.md#preview-425-to-43).

# Preview 42.5 · Parallel builds of large modules

A hosted parallel build could fail with `S501` after 65,536 functions
even when a serial build of the same module succeeded. The sizing pass
mixed a worker's local code position with module-wide function IDs.
Workers now return lengths. Only the coordinator fills the compact
directory at the final positions. It still checks each resolved range.
The serial layout, instruction encoding and size limits are unchanged.

On Linux, a child waits for the coordinator to finish recording the
workers in its round. The coordinator also releases and reaps a partial
group if it cannot launch every worker. The shared launch word adds
eight bytes to each mapping. Waiting can cost CPU time when process
creation is slow. The Windows host keeps its existing launch protocol.

Use the [large-module and G07 checks](parallel.md#check-parallel-placement-across-65536-functions)
with a verified Preview 42 compiler. `--jobs` is a ceiling. The checks
require enough capacity to observe every requested worker. A matching
file alone cannot establish that a requested parallel schedule ran.

The [language catalog](language.json) now describes integer mnemonics
in scalar bodies, conditional depth in exhaustive specifications, indexing
a fixed array read from a collection, attribute spacing, job counts and
Windows test arguments. For arrays of records, use only scalar fields.
The short `explain array` text still omits that qualification. See the
[bootstrap procedure](selfhost.md#preview-42-to-425) to rebuild from 42.

# Preview 42 · Read and update a binary packet

[packet.gy](../examples/packet.gy) checks the length in a little-endian
header, reads pairs of big-endian samples, and replaces the two sums in
the header. The program leaves the payload intact. An invalid packet
returns status 2 and writes a diagnostic to stderr before producing any
output. The code uses hosted byte views and the [endian module](../stdlib/endian.gy).

Start in `native` with a [rebuilt compiler](selfhost.md#preview-415-to-42).
Use fresh output names, including the files used for redirection.

~~~sh
./build/gyeol-linux-x64 build-many -o build/packet examples/packet.gy stdlib/endian.gy
printf '\000\000\000\000\010\000\000\000\000\001\000\002\000\003\000\004' | ./build/packet | od -An -tx1
~~~

~~~powershell
.\build\gyeol.exe build-many -o build\packet.exe examples\packet.gy stdlib\endian.gy
[byte[]]$packet = 0,0,0,0,8,0,0,0,0,1,0,2,0,3,0,4
[IO.File]::WriteAllBytes("$PWD\build\in.bin", $packet)
$p = Start-Process -FilePath .\build\packet.exe -WindowStyle Hidden -Wait -PassThru -RedirectStandardInput build\in.bin -RedirectStandardOutput build\out.bin
if ($p.ExitCode -ne 0) { throw "packet failed" }
[BitConverter]::ToString([IO.File]::ReadAllBytes("$PWD\build\out.bin"))
~~~

Pairs `(1,2)` and `(3,4)` give totals 4 and 6. The expected output is
`04 00 06 00 08 00 00 00 00 01 00 02 00 03 00 04`. The
[packet test](../tests/packet.py) checks empty and incomplete inputs,
wraparound, and a changed then restored implementation. It compares
serial, parallel and cached builds for both x64 hosts.

## How the checks fit together

* A layout gives byte offsets and widths. `layout(Header,header).length`
  reads a field as an integer. `store_field` changes just the selected
  field, including when a layout has padding between fields. Both
  operations check the full layout size and alignment before access.
  A narrow store also checks that the value fits. A violation traps
  with `R007`.
* A file-level `static_assert` checks the assumed header size and length
  offset at compile time. A false assertion gives `S380`. The condition
  can include layout queries and constant operators. Calls, conversions
  and typed instructions still require a runtime expression, even inside
  a skipped operand.
* [Distinct integers](distinct.md) give the byte count its own type.
  Converting back to `i64` makes a comparison with the actual payload
  length explicit. The integer operations `i64.add`, `i64.sub`, `i64.and`
  and `i64.or` evaluate their operands once from left to right. They use
  the same wrapping and bitwise rules as the ordinary operators.
* A slice `v[lo..hi]` borrows the half-open range. Omit either bound to
  use the start or end. A nested slice counts from its parent's start.
  `sums[..]` borrows a mutable local array so the helper can update it.
  Views cannot escape through a return value.
* The endian library accepts widths 1, 2, 4 and 8 bytes. A read outside
  the supplied view gives `Err("bounds")`. An unsupported width gives
  `Err("width")`. The code checks the range before reading any byte.

These operations target ordinary hosted programs. Existing arithmetic
proof domains and budgets are unchanged.

# Preview 41.5 · Four inputs on one scalar contract

The [grid example](../examples/pop_delay.gy) takes the coordinates of two
cells. Its implementation uses signed differences, and its reference uses
the distance between each pair of extrema. The compiler checks all
7 × 7 × 7 × 7 = 2,401 tuples. From opposite corners the answer is 480.
Change the final multiplier to 41 and the first failing tuple is
`[1,0,0,0]`, with expected value 40 and actual value 41.

Use the [41.5 compiler](selfhost.md#preview-41-to-415) in `native/`.
Start with fresh output names. The compiler and both checkers run without
an external language runtime.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" check examples/pop_delay.gy --json
"$cc" build examples/pop_delay.gy -o build/delay
./build/delay 0 0 6 6
"$cc" proof examples/pop_delay.gy -o build/delay.json --target linux-x64
"$cc" object examples/pop_delay.gy -o build/delay.o --target linux-x64
"$cc" build verify_scalar.gy -o build/gyeol-verify
./build/gyeol-verify build/delay.json --object build/delay.o
"$cc" build recheck_scalar.gy -o build/gyeol-recheck
"$cc" capabilities --json
./build/gyeol-verify capabilities --json
./build/gyeol-recheck capabilities --json
~~~

* The [optional selector](scalar-io.md#one-command-for-three-checks)
  runs the matching native command for a source file, proof or table
  of observations. Run `python3 -I -B -S bootstrap/scalar.py --help` from
  the native directory after installing the development tools.
* Both Linux banners use their encoded length. The version command
  prints the complete catalog version followed by a newline, including
  versions with an extra numeric component.
* [Issue 13](https://github.com/SakkijarvenPolkka/GyeolNative/issues/13)
  lets a scalar contract declare one to four i64 parameters. A static
  limit alone makes no arithmetic claim. The exhaustive limit is still
  65,536 tuples, including unused axes. Polynomial proofs retain three
  input axes and at most 65,536 grid points.
  With both annotations, the compiler checks the declared arithmetic
  domain and the static limits. The independent object checker does
  not accept this mixed profile.
* [Issue 12](https://github.com/SakkijarvenPolkka/GyeolNative/issues/12)
  distinguishes an excess parameter, an incorrect type, a malformed
  index and a missing range. The compiler reports UTF-8 byte spans.
  See the [diagnostic table](kernel-abi.md#ordinary-integer-expressions).
* The hosted checker accepts standalone exhaustive proofs with four
  inputs. If any export has four inputs, a companion for that object
  must use [v2](scalar-proof-v2.md). The separate row checker accepts
  one to three inputs in a scalar-io v1 statement.
* The [pixel offset example](bare-scalar.md#four-inputs-at-the-limit)
  checks the entire 65,536-tuple domain of a row-padded surface. The
  bare report describes arithmetic only. Neither independent checker
  consumes it. See the [CLI checks](../tests/scalar_cli.py).

## Preview 41 · Three ways to check integer arithmetic

Choose the check that matches the evidence you have. Run the examples
from `native/` with [Preview 41](selfhost.md#preview-40-to-41) and fresh
output names. Use the Linux commands below or [start on Windows](../README.md).

| Evidence | Command | What a pass covers |
| --- | --- | --- |
| Independent signed integer functions | `gyeol proof --target bare-x64` | Each function's arithmetic over the declared ranges |
| Observed inputs and outputs | `gyeol-recheck` | The listed rows or every tuple in the specified order |
| A hosted scalar proof with its object | `gyeol-verify --object` | The claimed arithmetic and the corresponding code and symbols in that object |

## Check a standalone formula

~~~sh
cc=./build/gyeol-linux-x64
"$cc" check examples/bare_scalar.gy --json --target bare-x64
"$cc" proof examples/bare_scalar.gy -o build/scale.json --target bare-x64
~~~

[Scale and bias](../examples/bare_scalar.gy) has 16 possible values of `x`
and five of `y`. The compiler checks 80 pairs. Change the multiplier in
the body from three to four and run `check` again. S324 identifies the
input `[-8,-2]`, expected value `-26` and actual value `-34`.

[The standalone report](bare-scalar.md) has no object ABI and makes
no claim about a device image or hardware execution. Passing it to
the hosted proof checker gives `unsupported_profile`. Ordinary board
programs still follow the [flat image rules](systems.md).

## Compare 165 input and output rows

~~~sh
cc=./build/gyeol-linux-x64
"$cc" build recheck_scalar.gy -o build/gyeol-recheck
"$cc" build examples/scalar_io.gy -o build/gap
./build/gap > build/gap.jsonl
./build/gyeol-recheck examples/scalar_io.json build/gap.jsonl
~~~

Supply a [trusted reference statement](../examples/scalar_io.json)
independent of the program that produced the rows. The [row checker](scalar-io.md)
compares signed integers. The verdict cannot establish which program
produced them. For a hosted object use the proof replay example below.
[Supported proof targets](scalar-proof-targets.md) explains how the
format and ABI select a checker and what the static counts mean.

## Preview 40 · Arithmetic replay and collection results

Run from `native/` with a [fresh compiler](selfhost.md#preview-40-to-41)
and new output names. The examples below use Linux x64. On Windows,
use `build\gyeol.exe`, append `.exe` to executable names and select
`--target windows-x64` on both export commands for a COFF object.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" build examples/owner_returns_g74.gy -o build/owners
./build/owners
"$cc" build examples/scalar_branches.gy -o build/branches
./build/branches
"$cc" build verify_scalar.gy -o build/gyeol-verify
"$cc" proof examples/scalar_branches.gy -o build/branches.json
"$cc" object examples/scalar_branches.gy -o build/branches.o
./build/gyeol-verify build/branches.json --object build/branches.o
~~~

Both examples print `42`. [The index](../examples/owner_returns_g74.gy)
returns a structure with a vector of rows and a map from names to indices.
The caller can mutate distinct fields independently. A local constructor
moves its collection inputs once. Returning a borrowed parameter, copying
an owner or storing another owner inside a collection is rejected.
Read the [lifetime rules](memory.md) before retaining large results.

[The branch example](../examples/scalar_branches.gy) computes a distance
using a comparison and two returns. The reference computes the width of
an interval using signed extrema. The standalone exhaustive profile checks
all 65,536 pairs. Change one subtraction to addition to get a counterexample.
Each condition compares two signed integers. Every path must return.
Complex expressions can still exceed the available registers (S325).
Polynomial claims and explicit machine contracts retain the straight-line
body requirement. A scalar byte budget failure now identifies the first
instruction crossing the allowance.

The [Gyeol checker](../verify_scalar.gy) independently replays every
listed scalar claim. With an object it compares the reported code and
symbol names. A [v1 manifest](scalar-proof-v1.md) also binds the exact
file hashes and the ordered declarations. Creating a bundle with the
optional packaging tool alone gives no independent verdict. The checker
reports unsupported profiles separately from arithmetic disagreement.
A successful result says nothing about omitted declarations or code
outside the checked arithmetic. The original proof format is unchanged.
The arithmetic method in inspect and query now matches the proof.

[Incremental](incremental.md) and [parallel builds](parallel.md) still use
the ordinary checks. The [combined regression](../tests/scalar_owner_builds.py)
compares complete images and verifies that rejected edits preserve the last
valid snapshot. Old snapshots cannot supply proof results to this verifier.

## Preview 39 · Incremental and parallel builds

Both native compilers can reuse work between builds. They can also
split eligible application code generation across processes. The
default is an uncached, serial build. Start with the
[Preview 38 to 39 bootstrap](selfhost.md#preview-38-to-39). Use a
fresh output path for each command below.

## Build twice, then edit

Run from `native`. Keep the cache private. On Windows use
`build\gyeol.exe` and add `.exe` to each executable name.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" build --jobs 2 examples/affine.gy -o build/a --incremental build/affine.gic
"$cc" build --jobs 1 examples/affine.gy -o build/b --incremental build/affine.gic
cmp build/a build/b
./build/b
~~~

The example prints `41`. On a writable, supported filesystem with a new
cache name, the first response reports `written` and the second `hit`.
Changing the job limit alone leaves the generated bytes unchanged.
A hit skips worker launch. If the cache cannot be published, the
compiler can still produce the program and report `bypass`.

To test an edit, work on a copy of [affine.gy](../examples/affine.gy)
and use that same input path and a new cache for all three steps.

1. Build the original. Change the call from `affine(12, 3, 5)` to
   `affine(12, 3, 6)`. The next executable must print `42`. Build it
   again without either flag and compare the files.
2. Change `product + bias` to `product - bias` in the function body.
   The contract must fail with S324, even with a populated cache.
   No new executable should appear.
3. Undo only the incorrect operation. The last good snapshot remains
   usable. Keep the cache directory under your own control. Its
   checksums detect damaged bytes but do not authenticate the author.

[Incremental builds](incremental.md) explains whole-image hits, partial
reuse, counter meanings, and how declaration changes affect callers.
Only `build`, `build-many` and full-compiler `rebuild` accept
`--incremental FILE`. Place that option last.

## Where jobs run

Use `--jobs N` immediately after `build` or `build-many`.
The coordinator type checks, evaluates contracts, assigns addresses,
validates worker results and publishes the image. The workers can
emit disjoint ranges of eligible functions. Memory, CPU and process
limits can reduce their number. Short inputs can take longer with
multiple processes. Measurement and resolution stay in function order
at the point of assembly, even when the processes finish out of order.

Only the coordinator writes files. Windows requires an available job
and child-process budget for parallel execution. On Linux the filesystem
must support anonymous temporary files for executable publication.
See [output requirements and failure modes](parallel.md#output).
Use an existing writable directory and distinct names for the source,
cache and each destination.

## Flat x64 images

The existing `bare-x64` target now plans integer register homes and stack
slots across a function. It can retain intermediate values, move pure
loop invariants, inline eligible leaf functions and use forward string
instructions for matching fill and copy loops. Forward copies preserve
the source loop's behavior even when the regions overlap. A nonpositive
count touches neither region. An unsupported plan falls back to the
ordinary device emitter.

~~~sh
d=examples/device
./build/gyeol-linux-x64 build-many -o build/samples "$d/samples.gy" "$d/host.gy"
./build/samples
./build/gyeol-linux-x64 build-many -o build/samples.bin "$d/samples.gy" "$d/raw.gy" --target bare-x64
~~~

The hosted exercise prints `42`. The flat image expects a System V AMD64
caller with a valid stack, pointer and element count. See the
[device calling convention](systems.md). The device path stays serial
and accepts whole-image cache hits. This work leaves the hosted and
UEFI calling conventions and the separate machine-contract limits intact.

## Reproduce the checks

After the standard [development checks](../README.md#optional-development-checks),
run the [edited-build comparisons](parallel.md#independent-checks)
with a verified Preview 38 reference and the [dependency tests](incremental.md#differential-tests).
The following commands use a source tree with the optional test tools.

~~~sh
python3 -I -B -S tests/incremental_policy.py --compiler build/gyeol-linux-x64 --out build/policy
python3 -I -B -S tests/cache_limits_linux.py
python3 -I -B -S tests/bare_x64_plans.py
~~~

The last command compares fresh, cold and warm device images and
checks rejection. Give it `--unicorn-dir PATH` to also execute the test
vectors against the independent memory and arithmetic model.

[Preview 38 changes and measurements](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.38-dev/native/docs/changes.md)
