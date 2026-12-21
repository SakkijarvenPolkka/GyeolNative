# Native rebuild and source provenance

## What the seed consumes

Start with a trusted Preview 20 compiler for this host. Run from the directory
containing `platform`, `host` and `src`. A portable archive places these
under `native`. Choose fresh output names. No C compiler, external linker,
Python, Node, Git or package lookup is part of the rebuild.

```powershell
.\build\gyeol.exe rebuild -o build\second.exe
.\build\second.exe rebuild -o build\third.exe
.\build\third.exe rebuild -o build\linux-next --target linux-x64
Get-FileHash -LiteralPath build\gyeol.exe,build\second.exe,build\third.exe
```

```sh
./build/gyeol-linux-x64 rebuild -o build/second
./build/second rebuild -o build/third
./build/third rebuild -o build/windows-next.exe --target windows-x64
```

The source lists are [sources.txt](../platform/sources.txt) and
[inputs.txt](../platform/inputs.txt). The seed knows the input paths.
The seed reads `platform/sources.txt` on every rebuild. The first unit is
`platform/abi.gy`. Remaining entries are individual `src/NAME.gy` files,
with letters, digits, underscore and hyphen in NAME. A missing, malformed
or unsafe entry fails the build. Renaming a module only requires an updated
manifest. The five host inputs in `platform/inputs.txt` are separate.
This revision uses 64 Gyeol units, five host texts and one source manifest.
See [the rebuild tests](../tests/selfhost.py) for a changed manifest,
additional sources, a late diagnostic and cross-target byte comparisons.

## Crossing the Preview 19 boundary

Preview 20 removed 1,193 pre-encoded operations from the platform tables.
A Preview 19 seed expects the old host inputs. To reproduce the native
transition, use two clean source trees and an empty staging directory.

1. Copy `platform/sources.txt` and the 64 files that it names from Preview 20
   into the staging directory, keeping the paths relative to `native`.
2. Copy only the five paths in `platform/inputs.txt` from the
   [Preview 19 tree](https://github.com/SakkijarvenPolkka/GyeolNative/tree/6caff888c88aebaa6f5805a8ee2b291407c5a7ea/native).
   The files include both host sources, the words, targets and programs.
3. Run Preview 19's `rebuild` in staging. Write the intermediate compiler to
   a new path outside the source trees.
4. Run that compiler's `rebuild` from the complete Preview 20 `native`
   directory. Use the current host inputs for this and later generations.
   Compare a subsequent native rebuild with the first Preview 20 output.

The Windows transition produced the same Windows and Linux compiler files
as a cold bootstrap followed by the native cross build. Staging needs no
edits to the compiler sources. The release archives contain a current seed
for users who only need the normal rebuild procedure.

## Trust boundary

A trusted seed and OS services remain necessary for the native path.
The source-only cold start still uses the earlier Python assembler to
create a first seed. The repository retains that path for cross-checking,
plus offline test and packaging tools. Windows and Linux adapters are
checked in as text. Changes to the legacy bootstrap and host adapters
must be kept in sync. Run `python -I -B -S bootstrap/host_sources.py --check`
to compare the legacy host definitions and the three checked-in native
host inputs. After an intentional change to the legacy adapter or embedded
catalog, review the generated changes from `--write`. Neither operation
runs inside the native rebuild. Byte identity between generations is a
reproducibility check. It does not prove compiler correctness or remove
the initial seed trust assumption.

## Original UTF-8 spans

Each producer assigns file IDs 1..65535. Offsets count bytes and spans
are half-open. The origin of one instruction can refer to an entire
expression, even when the generated source is a different length.

For generated .gy sources, prepend a table. The first line supplies a row
count. Each row contains generated start, generated end, file ID,
original start and original end. Generated offsets begin at the first
byte after the last table line. Intervals are ordered, disjoint, nonempty
and aligned to UTF-8 boundaries. The compiler can check the generated
file. The producer must ensure the supplied original span matches its
original file.

```text
//%gy1 1
//% 0 2 7 12 24
fn main()->i64 { return 42; }
```

GIR uses `at 7 12 24` immediately before one operation. The compiler
carries the original span through diagnostics and checked runtime traps.
For mapped locations a JSON diagnostic includes
`"origin":{"file":7,"start":12,"end":24}`. A runtime location such as
`R007 1007:12:24` encodes the same file ID plus 1000. Unmapped sites keep
the generated location. The external object profile returns a status
for invalid slice inputs and has no Gyeol runtime trap handler.

See [mapped diagnostics](../tests/origins.py), [export contract spans](../tests/exports.py)
and [GIR1](target-v1.md) for runnable examples.
