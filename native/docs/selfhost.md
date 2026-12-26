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
  entries before opening files.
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

The combined file and separator length must fit 2,147,483,646 bytes.
This leaves room for one-based signed coordinates. The initial 4 MiB
input window grows as needed. Sparse pages extend token, metadata, line,
formal, constant and GIR tables. A fresh input starts with empty extension
pages. [Layout tests](../tests/state_layout.py) check row widths, bank
assignments and displacements in both host implementations. The two
retired string pool service positions retain their numbers so older
seeds can still rebuild the new host.

[Language limits](language.json) distinguish representation sizes from
separate quotas. The ordinary Gyeol backend still has 65,536 bytes per
function and a 4 MiB code section. Native functions, files and activation
records have separate storage constraints. See the [memory rules](memory.md)
and [GIR1 limits](target-v1.md) for each kind of input.

## Release transition policy

Each release must build from the previous released compiler and converge
with the self-compiled Gyeol seed. A change in accepted source or host input syntax can require
an explicit intermediate compiler. Publish the intermediates separately
and verify both host results before publishing the new release.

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
