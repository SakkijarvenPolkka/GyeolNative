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
with the self-compiled Gyeol seed. A change in accepted source or host input syntax can require
an explicit intermediate compiler. Publish the intermediates separately
and verify both host results before publishing the new release.

Preview 23 uses explicit discards and hexadecimal integers in the
compiler itself. Preview 22 needs the [transition sources](https://github.com/SakkijarvenPolkka/GyeolNative/tree/a512e37689f504041def4b9878274da3939a1936/native)
to read them. The [bridge ZIP](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.23-dev/Gyeol-0.2.0-preview.23-dev-bridge.zip)
contains the small intermediate seed for each host and the texts to
recreate it. Skip this step if you already have a Preview 23 executable.

To reproduce the Linux transition, set `old`, `bridge` and `current` to
the absolute paths of the respective `native` directories. Run in a
new output directory.

~~~sh
out=$PWD
cd "$bridge"
env -i "$old/build/gyeol-linux-x64" rebuild-seed -o "$out/step"
env -i "$out/step" rebuild-seed -o "$out/bridge"
env -i "$old/build/gyeol-seed-linux-x64" rebuild-seed -o "$out/other"
cmp "$out/bridge" "$out/other"
cmp "$out/bridge" build/gyeol-seed-linux-x64
cd "$current"
env -i "$out/bridge" rebuild-seed -o "$out/seed"
env -i "$out/seed" rebuild-seed -o "$out/repeat"
cmp "$out/seed" "$out/repeat"
env -i "$out/seed" rebuild -o "$out/stack"
env -i "$out/stack" rebuild -o "$out/full"
env -i "$out/full" rebuild -o "$out/next"
cmp "$out/full" "$out/next"
~~~

On Windows use `gyeol.exe` and `gyeol-seed.exe`, give each output a
`.exe` suffix, and compare with `Get-FileHash`. The intermediate seed
retains the Preview 22 host text. Its identity is recorded by digest.
The [previous release](https://github.com/SakkijarvenPolkka/GyeolNative/blob/5996309d92735c4208d71fda03edc61a6dc48b80/native/docs/selfhost.md#release-transition-policy)
describes the earlier transition.

[The transition job](https://github.com/SakkijarvenPolkka/GyeolNative/blob/native-next/.github/workflows/native-linux.yml)
runs the native chain before any optional Python checks. [The source
sensitivity tests](../tests/selfhost.py) change host instructions, sources
and manifest entries and require real changes or explicit failures.
