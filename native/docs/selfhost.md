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

## Release transition policy

Each release must build from the previous released compiler and converge
with the self-compiled Gyeol seed. A change in the host input format needs
an explicit intermediate compiler. Publish the intermediates separately
and verify both host results before publishing the new release.

The Linux workflow pins the Preview 20 Linux ZIP by SHA-256 and stages
only its five host inputs with the current manifest and its named units.
In the two staged host sources it changes the filename literals
`platform/targets.gyt` to `host/program.gya` and `host/programs.gyt` to
`host/services.gya`. Preview 20 reads the historical files in staging.
The resulting transitional CLI reads the new files from the current tree.
It still identifies itself as Preview 20. Use it only for this transition.

1. Run Preview 20's `rebuild` in staging to make the intermediate.
2. Run the intermediate's `rebuild` in the current tree to make stage 1.
3. Run stage 1's `rebuild` to make stage 2. The new assembled runtime sets
   the final trap addresses. Run stage 2's `rebuild` and compare bytes.
4. Build the smaller seed from stage 2, repeat its own build and promote it
   as above. Compare final host and cross-target artifacts.

[The transition job](https://github.com/SakkijarvenPolkka/GyeolNative/blob/native-next/.github/workflows/native-linux.yml)
runs the native chain before any optional Python checks. [The source
sensitivity tests](../tests/selfhost.py) change host instructions, sources
and manifest entries and require real changes or explicit failures.
