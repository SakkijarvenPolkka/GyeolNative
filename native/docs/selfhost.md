# Building Gyeol from a Gyeol seed

Run from `native/` on x86-64 Windows or Linux. The portable archive
contains a compiler, a smaller seed and the source texts. The source-only
archive needs one trusted executable for its platform. Verify the release
checksum before running it. Every output path must be new.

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
The first comparison checks the seed fixed point. The middle stage executes
the optimizing compiler built with the seed's simple stack code generator.
The next two outputs use the optimizer and must match the release compiler.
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
* Both use the same [word encodings](../src/word_x64.gy),
  [assembler](../src/host_x64.gy), [image writers](../src/host_image.gy)
  and [linker](../src/link.gy). The five paths in `platform/inputs.txt`
  document the other rebuild inputs. Edit the `.gya` texts directly.
  The host reads these inputs from fixed paths. It validates manifest
  entries before opening files.
* [The program source](../host/program.gya) holds the shared CLI text and
  startup instructions. [Services](../host/services.gya) declare imports,
  strings, workspace symbols and entry points. The assembler constructs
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

Both released Preview 27 executables can build Preview 28 directly.
Each transition stage inherits the workspace displacement of its emitter.
Rebuild three times and compare the fourth result. The normal paths
above apply to a matching Preview 28 seed or compiler. Set `old` to
the absolute path of the extracted Preview 27 `native` directory
and run in the new `native` directory.

~~~sh
mkdir stages
env -i "$old/build/gyeol-linux-x64" rebuild -o stages/full1
env -i ./stages/full1 rebuild -o stages/full2
env -i ./stages/full2 rebuild -o stages/full3
env -i ./stages/full3 rebuild -o stages/full4
cmp stages/full3 stages/full4
env -i "$old/build/gyeol-seed-linux-x64" rebuild-seed -o stages/seed1
env -i ./stages/seed1 rebuild-seed -o stages/seed2
env -i ./stages/seed2 rebuild-seed -o stages/seed3
env -i ./stages/seed3 rebuild-seed -o stages/seed4
cmp stages/seed3 stages/seed4
env -i ./stages/seed3 rebuild -o stages/stack
env -i ./stages/stack rebuild -o stages/optimized
cmp stages/optimized stages/full3
~~~

On Windows use `gyeol.exe` and `gyeol-seed.exe` with the same rebuild
verbs in PowerShell. Give every output a fresh `.exe` name and compare
it with `Get-FileHash`. The earlier
[Preview 22 to 23 transition](https://github.com/SakkijarvenPolkka/GyeolNative/blob/1b73f447f4d29d5f5871a40c43310dfcf8f78ce2/native/docs/selfhost.md#release-transition-policy)
is documented with its original sources.

[The transition job](https://github.com/SakkijarvenPolkka/GyeolNative/blob/native-next/.github/workflows/native-linux.yml)
runs the native chain before any optional Python checks. [The source
sensitivity tests](../tests/selfhost.py) change host instructions, sources
and manifest entries and require real changes or explicit failures.
