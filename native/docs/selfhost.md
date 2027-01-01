# Building Gyeol from a Gyeol seed

Run from `native/` on Windows or Linux x86-64. The compiler reads its
source inputs from the working directory. Verify the platform archive
against the release checksum before running its binaries. Each output
path must be new. If a Linux extractor drops execute permissions, run
`chmod +x build/gyeol-linux-x64 build/gyeol-seed-linux-x64` in the
extracted platform archive.

* A **platform archive** includes the full compiler, a smaller seed and
  the source texts. Use the full compiler for `check` and `build`.
  The seed shares the host command menu but only compiles the compiler
  subset. Using it on an application can produce `S507`.
* A **checkout or source archive** supplies text inputs. Start with
  one trusted full compiler or seed for the host. The optional tools
  archive and Python cannot replace that first executable.

## From source only

For a fresh source tree, set `$trusted` to the absolute path of the
matching platform archive’s `native` directory. Run the commands below
in the **source tree’s** `native` directory. These examples start with
one seed and create the full compiler at the path used by the guides.

~~~powershell
if (-not (Test-Path .\build)) { New-Item -ItemType Directory -Path .\build }
& "$trusted\build\gyeol-seed.exe" rebuild -o build\stage.exe
.\build\stage.exe rebuild -o build\gyeol.exe
.\build\gyeol.exe --version
~~~

~~~sh
mkdir -p build
"$trusted/build/gyeol-seed-linux-x64" rebuild -o build/stage
./build/stage rebuild -o build/gyeol-linux-x64
./build/gyeol-linux-x64 --version
~~~

If your trusted executable is already the full compiler, a single
`rebuild` from that same working directory writes the optimized compiler.
Use `-o build\gyeol.exe` on Windows or `-o build/gyeol-linux-x64` on Linux.
To compare against a released binary, use unmodified sources from the
same release and the same target. For a different source version, see
[the transition procedure](#release-transition-policy).

The next two sections assume a platform archive with both executables.

## From the smaller seed

~~~powershell
.\build\gyeol-seed.exe rebuild-seed -o seed-copy.exe
.\seed-copy.exe rebuild -o stage.exe
.\stage.exe rebuild -o optimized.exe
.\optimized.exe rebuild -o again.exe
.\again.exe rebuild-history -o history.exe
Get-FileHash .\build\gyeol-seed.exe,.\seed-copy.exe
Get-FileHash .\build\gyeol.exe,.\optimized.exe,.\again.exe
~~~

~~~sh
./build/gyeol-seed-linux-x64 rebuild-seed -o seed-copy
./seed-copy rebuild -o stage
./stage rebuild -o optimized
./optimized rebuild -o again
./again rebuild-history -o history.exe
cmp build/gyeol-seed-linux-x64 seed-copy
cmp build/gyeol-linux-x64 optimized
cmp optimized again
~~~

The shell launches each program. Only the comparisons use shell utilities.
The first comparison checks that the seed reproduces itself. The new
seed builds `stage` with a simple stack code generator. The resulting
`stage` is a full compiler. It runs the optimizer to produce `optimized`,
which then produces `again`. Compare those two with the release compiler.
The intermediate `stage` can differ from all three.
The Windows checkpoint tool has a separate source and retains its own
version number. The full compiler on either host can produce the tool with `rebuild-history`. Only Windows runs that executable.

## From the full compiler

One `rebuild` produces a new optimized compiler. To reproduce the distributed
seed, run `rebuild-seed` with the full compiler, then run `rebuild-seed`
again with that first seed. The second seed uses its own stack emitter.
Both rebuild verbs accept `--target windows-x64` and `--target linux-x64`.
Use a native first seed to build the other target's self-compiled seed.

~~~sh
./build/gyeol-linux-x64 rebuild-seed -o first
./first rebuild-seed -o small
./first rebuild-seed -o small.exe --target windows-x64
./build/gyeol-linux-x64 rebuild -o next.exe --target windows-x64
~~~

## Inputs and trust

* `platform/sources.txt` lists the full compiler. `seed/sources.txt` lists
  the bootstrap compiler. Each starts with the same `platform/abi.gy`.
  Its service slots are a private compiler ABI. Keep their order fixed.
* [The seed parser](../src/seed.gy) and [stack emitter](../src/seed_expr.gy)
  accept the compiler's explicit integer, boolean and value record subset.
  The seed supports trusted compiler sources with at most eight parameters
  and 127 stack slots in this subset. Use the full compiler for user programs.
  For compiler inputs, an `else if` chain tests boolean conditions in
  order and runs only the first matching block or the optional final
  `else`. Each block has its own scope. A chain adds no nesting per arm.
  [The bootstrap test](../tests/seed_else_if.py) exercises `rebuild-seed`
  and `rebuild` with a modified scanner. The Preview 36 seed still needs
  `else { if ... }` in any source it reads directly during a transition.
* Both use the same [word encodings](../src/word_x64.gy),
  [assembler](../src/host_x64.gy), [image writers](../src/host_image.gy)
  and [linker](../src/link.gy). The five paths in `platform/inputs.txt`
  document the other rebuild inputs. Edit the `.gya` texts directly.
  The host reads these inputs from fixed paths. It validates manifest
  entries before opening files. The validated list retains a separate
  buffer until all paths have been consumed. Its initial 4 MiB scratch
  area can grow independently of the joined source. The [bootstrap
  input tests](../tests/seed_host_bounds_g11.py) verify bounded paths,
  signed integer limits, rel32 fixups and unwind rows.
* [The program source](../host/program.gya) holds the shared JSON data,
  context guide, diagnostic messages and startup instructions. The
  [Linux](../host/linux.gya) and [Windows](../host/windows.gya) hosts
  carry their own `--help` strings. After a banner or command change,
  check the complete output on each host, including the final line.
  Linux writes a byte count and Windows reads a terminated string.
* [Services](../host/services.gya) declare imports, strings, workspace
  symbols and entry points. The assembler constructs
  both application profiles for each OS during a rebuild. Operating system
  APIs remain platform dependencies. [History](../host/history.gya) is a
  separate Windows program.
* The seed executable starts execution. Reproduction alone cannot establish
  how the first executable was made. [The optional Python check](../bootstrap/seed.py)
  independently compiles the full core from its Gyeol sources, discards the
  installed core and uses the native host prefix. The result must rebuild
  the exact installed compiler. This check shares the host and cannot prove
  the trustworthiness of that host. Python, Git, a C toolchain and the test
  directories can all be absent from a clean build.

## Source locations

A producer can attach an original UTF-8 byte range to a generated
instruction with `at FILE START END` in [GIR1](target-v1.md). In a generated
Gyeol unit, start with `//%gy1 COUNT` and supply COUNT ordered rows of
the form `//% A B FILE START END`. A and B address the translated body
after the map and must fall on UTF-8 boundaries. Generated ranges are
nonempty, half open and disjoint. The original ranges can overlap.

Original offsets are independent nonnegative signed 64-bit values with
START less than END. The original file can be larger than the generated
input. The producer owns the original bytes and must ensure its offsets
are meaningful. FILE is positive and FILE + 1000 must fit signed 64 bits.
The diagnostic object carries the original file number, start and end.
A runtime trap prints the tagged file number followed by the two offsets.
The binary GIR representation preserves all three words on a round trip.

[Mapping tests](../tests/origins.py) exercise compile-time diagnostics,
runtime traps, malformed spans and overflows. The [frontend test](../tests/frontend.py)
builds and executes 1,026 functions after 40 MiB of comment data to
exercise physical offsets. A separate program has 30,000 chained bindings
and 640 guards without comment padding. It crosses the former input and
GIR limits through real tokens.

## Source and image storage

The combined source length includes physical byte order marks and one
separator between files. Its representation allows up to 9,223,372,036,854,775,806
bytes so the one-based EOF fits a signed 64-bit word. A direct 4 MiB
window handles the beginning of the joined source. A radix tree maps
further offsets to independent 256 KiB pages. File reads, BOM removal,
symbol display and cache comparisons stop at page boundaries and resume
at the next offset. Windows workers receive the direct prefix and the
allocated pages separately. The [joined input test](../tests/input_pages.py)
varies the direct prefix and checks self-hosting, split byte order marks,
symbol names, error coordinates and cache reuse against another build.
GIR streams and exported artifacts use their own tree. Word accesses
can straddle a boundary. Publication streams each span to the file or
cache writer without joining those pages into a single allocation.
Sparse pages also extend token, metadata, line, formal, constant and GIR
tables. A fresh input starts with empty extension
pages. [Layout tests](../tests/state_layout.py) check row widths, bank
assignments and displacements in both host implementations. The two
retired string pool service positions retain their numbers so older
seeds can still rebuild the new host.

Both x64 hosts track the base address of each remaining flat buffer. They
try geometric growth and retry with just the pages required for live
bytes if spare capacity would exceed the address quota. Linux first uses
`mremap` for separately allocated buffers. Windows and the Linux fallback
allocate a replacement and copy the live prefix before releasing its
predecessor. These paths can require space for both mappings during growth.

When serial ELF or PE compilation outgrows its initial code window, both
hosts extend the raw code with independent pages. Instructions, 32-bit
displacements and 64-bit immediates can cross page boundaries. The ELF
linker records where the sealed code belongs. PE keeps the file header,
section contents, unwind records and relocations in the same logical
image. All PE field widths are checked before placement. Publication
walks the image and its read-only tables in file order.
The output writer can seek over untouched code pages inside a new file.
The incremental writer includes every zero byte in its checksum.

The rebuild manifest has a separate page tree. Path extraction carries
across page boundaries, and the incremental reader and writer use those
same pages. Operating system path limits still apply.

Compiler self-link and explicit
parallel worker exchange still use contiguous mappings. These paths can
run out of address space before the logical offset range is exhausted.
The [startup test](../tests/workspace_startup.py) exercises fresh builds
under Linux address quotas, including an actual allocation failure. The
[stream test](../tests/incremental_stream.py) accepts `--wide-text` on a
sparse Linux filesystem. A private build adds an alignment gap placing
live code above 4 GiB, then checks the ELF segments and executes the file.
The same test accepts `--pe` to compare fresh output and cache replay
against an independent flat build of an image larger than the quota.

The Linux host maps its compilation windows after handling simple CLI
requests. The ELF writable segment covers the fixed core and a control
page. A failed scratch request can now return S501 before creating an
output file. A limit below the loader's own needs can still prevent
entry. [Startup tests](../tests/workspace_startup.py) distinguish the
ELF extent, address-space limits and real builds. The segment size
measures virtual memory only.

[Language limits](language.json) distinguish representation sizes from
separate quotas. Ordinary Gyeol applications keep the Preview 37 placement
when live code fits 4 MiB and every function fits 64 KiB. Code buffers
grow as needed for the complete measured body including the entry
and return sequences. The compiler checks placement during both layout
passes. [Size replay](../tests/size_replay.py) exercises discarded values,
side effects and traps across the former storage boundary.

The shared placement records the text, workspace, pool, constant tables
and aligned end as nonnegative i64 values. The final pass must reproduce
the measured placement. ELF64 uses these values directly for its segments.
PE32+ and EFI check the DWORD fields when building their headers.
The `peImageBytes` catalog value describes field representation only.
Microsoft documents a [2 GB PE32+ image limit](https://learn.microsoft.com/en-us/windows/win32/debug/pe-format#optional-header-image-only).
A header that encodes a larger extent is not evidence that an OS can
load it. For large data, use [hosted range reads](memory.md#binary-files-and-constant-tables)
or the [UEFI file protocol example](systems.md). A layout
overflow or an unrepresentable target field triggers S411.

If the measured span can exceed signed rel32 reach, the compiler repeats
layout with extended calls, branches and data addresses. The long sequence
combines the current instruction address with a 64-bit relative offset.
ELF startup references also use this sequence when needed. System targets
retain their target-specific instruction reach constraints.
An allocation failure is a storage error (S501) and cannot produce an
output image.

The independent decoder checks the entire emitted kernel leaf. Contracts
can impose additional byte, stack and instruction budgets. The seed and
private assembler retain their own frame conventions. Native
functions, files and activation records have separate storage constraints. See the [memory rules](memory.md)
and [GIR1 limits](target-v1.md) for each kind of input.

## Release transition policy

Each release must build from the previous released compiler and converge
with the self-compiled Gyeol seed. A change in accepted source or host input syntax can require
an explicit intermediate compiler. Publish the intermediates separately
and verify both host results before publishing the new release.

### Preview 44.1 to RC1

Use the [Preview 44.1 platform archive](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.44.1-dev)
for the host. Check the archive digest and extract it outside the RC1
source tree. Use that archive's `native` directory for `old` in the
[two native sequences](#preview-38-to-39). Run them from the RC1
`native` directory with new output names. For each of the full and seed
routes compare generations two through four against generation one.
The compiler promoted from the seed must match the direct build.
Check the Linux and Windows compiler and seed pairs and Windows history
tool against the hashes in the release archives.

### Preview 44 to 44.1

Verify the [Preview 44 platform archive](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.44-dev)
for your host. Use its extracted `native` directory as `old` and run the
[two native sequences](#preview-38-to-39) from the Preview 44.1 source
tree. For release verification, repeat both routes for four generations
and check every generation against the first. Compare the optimized
compiler from the seed route with the direct build. The two hosts must
produce the same pair of compilers, pair of seeds and Windows history tool.

### Preview 43 to 44

Download the [Preview 43 platform archive](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.43-dev)
for the current host and verify its hash. Set `old` to its extracted
`native` directory. Run the [two native sequences](#preview-38-to-39)
from the new Preview 44 source tree with an empty build directory.
For the release check, repeat each rebuild twice more, using the
preceding output as the next compiler or seed. All four generations
on each route must match. The optimized result via the seed must
match the direct build. Compare both compilers, both seeds and the
Windows history executable across hosts. The [parallel checks](parallel.md#check-parallel-placement-across-65536-functions)
retain the same Preview 42 serial reference.

### Preview 42.5 to 43

Use the [released Preview 42.5 compiler and seed](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.42.5-dev)
for the current host. Follow the [two native rebuild paths](#preview-38-to-39)
in the Preview 43 source directory using fresh output names. Compare
generations one through four on each path, then compare the optimized
compiler built via the seed with the direct build. Compare both compilers,
both seeds and Windows history across hosts. The [large-module checks](parallel.md#check-parallel-placement-across-65536-functions)
keep the same Preview 42 serial reference as the 42.5 checks.

### Preview 42 to 42.5

Start from the [released Preview 42 compiler and seed](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.42-dev)
on the same host. Run the [two native rebuild paths](#preview-38-to-39)
in the new source tree, using fresh outputs. Compare each of four generations
with the first on the same path. The optimized rebuild through the seed must
match the direct compiler. Compare both targets across hosts, including both
seeds and the Windows history tool. The tests for [parallel placement](parallel.md#check-parallel-placement-across-65536-functions)
use the previous compiler as their serial reference.

### Preview 41.5 to 42

Use the [published Preview 41.5 compiler and seed](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.41.5-dev)
as the two starting executables. Follow the [native build commands](#preview-38-to-39)
in the new source tree with fresh output names. Compare four generations,
including generation one, along each path. Compare the optimized compiler
built through the seed with the direct result. Rebuild the independent
checkers and the hosted examples from the same source tree.

### Preview 41 to 41.5

Use the published Preview 41 compiler and seed with the new sources.
Set `old` to the verified archive's absolute `native` directory and
run the [native commands for both hosts](#preview-38-to-39) from the
new `native` directory. Choose fresh destinations. Compare four successive
rebuilds on each path, including generation one. A full rebuild with
the small seed followed by an optimized rebuild must match the direct
compiler. Build both checker programs from the same revision as their
[documented input formats](scalar-proof-targets.md).

### Preview 40 to 41

Use the Preview 41 sources and the verified Preview 40 platform archive.
Set `old` to its absolute `native` directory. From the new `native`
directory follow the [two native command sequences](#preview-38-to-39)
below with that value of `old`. Use fresh destinations on each run.
Repeat the full compiler and seed rebuilds to generation four. Each
generation must match the first on its own path. The optimized compiler
built via the seed must also match the compiler from the direct path.
The release workflow first rebuilds Preview 40 from Preview 39 and
compares both products to their published hashes on each host.

### Preview 39 to 40

Use the procedure below on the Preview 40 sources with a verified
**Preview 39** platform directory as `old`. Repeat both issuer paths
through the fourth generation using fresh file names. Compare all four
products on each path, then compare the optimized compiler from the
seed route with the full compiler. The seed uses its original scalar
record syntax to compile the sources of the full compiler.

### Preview 38 to 39

For the historical Preview 39 transition, run from the checkout's `native` directory. Set `old` to the absolute
path of the verified Preview 38 platform archive's `native` directory.
Use a fresh `build` directory. The previous full compiler issues the
optimized compiler. The previous small seed issues the next small seed.
Each result must reproduce itself exactly, including the first generation.

~~~sh
mkdir build
env -i "$old/build/gyeol-linux-x64" rebuild -o build/gyeol-linux-x64
env -i "$old/build/gyeol-seed-linux-x64" rebuild-seed -o build/gyeol-seed-linux-x64
env -i ./build/gyeol-linux-x64 rebuild -o build/repeat
env -i ./build/gyeol-seed-linux-x64 rebuild-seed -o build/repeat-seed
cmp build/gyeol-linux-x64 build/repeat
cmp build/gyeol-seed-linux-x64 build/repeat-seed
env -i ./build/repeat-seed rebuild -o build/stack
env -i ./build/stack rebuild -o build/optimized
cmp build/gyeol-linux-x64 build/optimized
~~~

~~~powershell
New-Item -ItemType Directory -Path build
& "$old\build\gyeol.exe" rebuild -o build\gyeol.exe
& "$old\build\gyeol-seed.exe" rebuild-seed -o build\gyeol-seed.exe
.\build\gyeol.exe rebuild -o build\repeat.exe
.\build\gyeol-seed.exe rebuild-seed -o build\repeat-seed.exe
.\build\repeat-seed.exe rebuild -o build\stack.exe
.\build\stack.exe rebuild -o build\optimized.exe
foreach ($file in 'repeat','optimized') {
    if ((Get-FileHash "build\$file.exe").Hash -ne (Get-FileHash build\gyeol.exe).Hash) { throw 'Compiler mismatch' }
}
if ((Get-FileHash build\repeat-seed.exe).Hash -ne (Get-FileHash build\gyeol-seed.exe).Hash) { throw 'Seed mismatch' }
~~~

The full compiler also accepts `rebuild -o NEW --incremental FILE`.
Keep a separate private cache for this purpose. The release comparison
uses fresh, uncached generations. Both hosts check four generations of
each issuer and the independent stack route. The special Linux
reservation check below only applies when issuing Preview 38 from 37.

### Linux compiler workspace transition

The following historical procedure uses the **Preview 38 sources**.
Keep it separate from the Preview 39 comparison above.

Application code limits and the bootstrap template have separate roles.
The issuer locates the compiler workspace using the existing template
and the previous image's writable section. Keep this template geometry
independent of the maximum user code size.

For a large image the linker relocates the fixed startup prefix. It reads
RIP-relative memory references and import calls that point into the ranges
that move. It never searches application functions. During a rebuild the
assembler independently supplies the expected sites and symbol addresses.
For every startup variant the compiler requires the same sequence of sites
and destinations, including the absence of extra candidates. An ambiguous
immediate or a missing reference stops the rebuild with S508. The
[template test](../tests/template_relocations.py) covers both directions.

This check makes the runtime prefix usable even when the previous issuer
does not supply a relocation table. The issuer itself implements the check,
so rebuild a changed host again with its own compiler and seed before
relying on it. Moving a runtime trap also changes the relative calls to
that trap in the next compiler core. Keep those offsets stable across a
direct transition. The Windows compiler and seed from Preview 37 keep
them stable for this source.

The Linux compiler and seed map the fixed host workspace at startup.
Extended rows use a directory of anonymous 256 KiB pages. Reading an
untouched page yields zero. A write allocates its page before publishing
the pointer. The compiler keeps its existing word ABI, rel32 branches
and x86-64 host source format. The smaller writable ELF load segment
changes the virtual address reservation. It does not measure resident
memory or change the application ELF format.

A Preview 37 issuer writes the old workspace reservation into the first
Linux compiler and seed. Count that intermediate as generation 1. Each
needs enough virtual address space for the old mapping. The change in
generation 2 is confined to the 8-byte little-endian `p_memsz` at file
offset 328 in program header 4 (numbering from zero). The single writable
`PT_LOAD` starts at 13,381,632 with zero file bytes. Its length changes
from 759,681,024 to 23,322,624. Only offsets 329, 330 and 331 change.
All other bytes must match. Windows requires equal bytes from generation
1. Application binaries and other transitions keep their existing checks.

Use a fresh directory and set `old` to the verified Preview 37 `native`
directory. Generate all artifacts with the native tools. Compare Linux
generations 2, 3 and 4 in full and compare the seed route to the same
compiler.

~~~sh
mkdir stages
env -i "$old/build/gyeol-linux-x64" rebuild -o stages/full1
env -i "$old/build/gyeol-seed-linux-x64" rebuild-seed -o stages/seed1
env -i ./stages/full1 rebuild -o stages/full2
env -i ./stages/seed1 rebuild-seed -o stages/seed2
env -i ./stages/full2 rebuild -o stages/full3
env -i ./stages/seed2 rebuild-seed -o stages/seed3
env -i ./stages/full3 rebuild -o stages/full4
env -i ./stages/seed3 rebuild-seed -o stages/seed4
cmp stages/full2 stages/full3
cmp stages/full2 stages/full4
cmp stages/seed2 stages/seed3
cmp stages/seed2 stages/seed4
env -i ./stages/seed2 rebuild -o stages/stack
env -i ./stages/stack rebuild -o stages/optimized
cmp stages/full2 stages/optimized
~~~

CI then runs the [transition audit](../tests/transition_37_38.py) from
the optional tools package. It checks the released issuer digests and
source version, reproduces each first image in temporary storage and
checks the ELF program headers and every byte. It also rejects damaged
copies. To replay this test from the same source tree on Linux, run

~~~sh
python3 -I -B -S tests/transition_37_38.py --issuer "$old/build" --stages stages
~~~

For a manual check, use `readelf -lW` and `cmp -l` on each first pair.
The latter reports one-based positions 330, 331 and 332 with octal byte
pairs `320 340`, `107 143` and `055 001`. Any other difference fails the
transition. Keep both original files.

### Historical Preview 37 procedure

For Preview 37, the released Preview 36 full compiler can run
`rebuild` directly and the released Preview 36 seed can run
`rebuild-seed` directly. Each of these first outputs reproduces itself.
Compare each with two more generations, then compare the optimized result
of the seed path with the full build. Set `old` to
the absolute path of the extracted Preview 36 `native` directory
and run in the new `native` directory.

~~~sh
mkdir stages
env -i "$old/build/gyeol-linux-x64" rebuild -o stages/full1
env -i ./stages/full1 rebuild -o stages/full2
cmp stages/full1 stages/full2
env -i ./stages/full2 rebuild -o stages/full3
cmp stages/full2 stages/full3
env -i "$old/build/gyeol-seed-linux-x64" rebuild-seed -o stages/seed1
env -i ./stages/seed1 rebuild-seed -o stages/seed2
cmp stages/seed1 stages/seed2
env -i ./stages/seed2 rebuild-seed -o stages/seed3
cmp stages/seed2 stages/seed3
env -i ./stages/seed1 rebuild -o stages/stack
env -i ./stages/stack rebuild -o stages/optimized
cmp stages/optimized stages/full1
~~~

On Windows use `gyeol.exe` and `gyeol-seed.exe` with the same rebuild
verbs in PowerShell. Give every output a fresh `.exe` name and compare
it with `Get-FileHash`. The earlier
[Preview 22 to 23 transition](https://github.com/SakkijarvenPolkka/GyeolNative/blob/1b73f447f4d29d5f5871a40c43310dfcf8f78ce2/native/docs/selfhost.md#release-transition-policy)
is documented with its original sources.

[The Preview 37 workflow](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.37-dev/.github/workflows/native-linux.yml)
runs the native chain before optional Python checks. The [source
sensitivity tests](../tests/selfhost.py) change host instructions, sources
and manifest entries and require real changes or explicit failures.

### Verification records

The [Preview 37 release](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.37-dev)
and [verification report](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.37-dev/verification.json)
identify the published revision, checksums and matching CI runs.
Check both compilers on their native hosts. For an independent
[seed test](../tests/branch_seed_probe.py), use the new seed with
`--seed build/first` on Linux or `--seed build/gyeol-seed.exe` on Windows.
The test executes the rebuilt stages and deliberately changes the
branch order and the last matching arm’s return value. The next rebuild
must reject both damaged variants.

#### Preview 36

[The Preview 36 release](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.36-dev)
lists the exact source revision and native CI runs. The attached
[verification report](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.36-dev/verification.json)
records each host separately. A host may skip link traversal cases if it
cannot create symbolic links. Keep the local and CI counts separate.

Both Preview 36 CI runs passed for commit
[`f5eec19953d9933d72c523dbc8f7ae4dfad6aaa3`](https://github.com/SakkijarvenPolkka/GyeolNative/commit/f5eec19953d9933d72c523dbc8f7ae4dfad6aaa3).
The table compares the regression totals from `tests/run.py`.

| Record | Linux x64 | Windows x64 |
| --- | ---: | ---: |
| [Run 70 · 51891786251](https://github.com/SakkijarvenPolkka/GyeolNative/actions/runs/51891786251) on `preview36-native-rc2` | 18,305 | 18,399 |
| [Run 71 · 51893326023](https://github.com/SakkijarvenPolkka/GyeolNative/actions/runs/51893326023) on `native-next` | 18,305 | 18,399 |
| [Local release checks](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.36-dev/verification.json) | 18,305 | 18,394 |

The Windows release host recorded `WinError 1314` when creating a
symbolic link. It skipped five checks in `binary` (632 locally, 637
in CI). The other suite totals matched.

#### Previous transition

Both Preview 35 CI runs passed for commit
[`4b78fde9`](https://github.com/SakkijarvenPolkka/GyeolNative/commit/4b78fde9c973de0f4245a8c14fa0305a56d142eb).
The table compares the regression totals from `tests/run.py`.

| Record | Linux x64 | Windows x64 |
| --- | ---: | ---: |
| [Run 67 · 51870285896](https://github.com/SakkijarvenPolkka/GyeolNative/actions/runs/51870285896) on `preview35-native` | 16,387 | 16,472 |
| [Run 68 · 51871191996](https://github.com/SakkijarvenPolkka/GyeolNative/actions/runs/51871191996) on `native-next` | 16,387 | 16,472 |
| [Local release checks](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.35-dev/verification.json) | 16,387 | 16,467 |

The Windows difference is confined to `binary` (637 checks in CI,
632 locally). [The link tests](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.35-dev/native/tests/binary.py#L66-L78)
skip five checks when Windows denies symbolic-link creation with
`WinError 1314`. That condition was reproduced locally. The original
release log records the count but does not record the exception.
