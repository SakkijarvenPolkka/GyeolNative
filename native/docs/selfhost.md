# Native rebuild and source provenance

## What the seed consumes

Start with a trusted Preview 18 compiler for this host. Run from the directory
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
It compiles 64 .gy units, assembles the Windows or Linux .gya host
source and uses the word table and two .gyt tables. All 69 files are
text. The host includes operating system adapters, command dispatch and
diagnostics. The native assembler and image writers live in
`src/host_*.gy`. The .gyt files still contain encoded instruction
fragments and conventional application templates. The ELF kernel path
does not use the application templates.

The [independence test](../tests/selfhost.py) places only those 69 texts
and a seed in a fresh directory with an empty PATH. It rebuilds through
three generations, changes host assembly and checks that the resulting
compiler can rebuild and execute a program. It also exercises restoration,
the opposite target, broken symbols, corrupted tables and existing output
protection. Python orchestrates the test from outside the directory.

## Preview 17 seed transition on Windows

A Preview 18 seed reads the filenames in this tree directly. A Preview 17
seed still opens the previous 64 names. Six small helpers have moved into
their related units. Their former slots now contain the kernel graph,
allocator, map lowering, specification parser, symbolic values and decoder.
The total stays at 64 units and 69 text inputs. The current compiler has
800 function definitions out of 1,024 available slots.

For a one-time migration, use a trusted extracted Preview 17 development
archive from the same lineage as `abd0323`. Set `$previous` to its absolute
`native` directory. Run the following from a fresh Preview 18 `native`
directory with an existing `build` folder. The script stages only Preview
18 input bytes under the names understood by the old seed. It keeps the
staged inputs for inspection. All three compiler invocations run with an
empty search path. Only the current PowerShell process is affected.

~~~powershell
$ErrorActionPreference = 'Stop'
$source = (Get-Location).Path
$stage = Join-Path $source 'build\from-preview17'
if (Test-Path -LiteralPath $stage) { throw 'Choose a fresh staging directory' }
$units = @(Get-Content -LiteralPath .\platform\sources.txt)
$oldNames = @(Get-Content -LiteralPath (Join-Path $previous 'platform\sources.txt'))
$inputs = @(Get-Content -LiteralPath .\platform\inputs.txt)
if ($units.Count -ne 64 -or $oldNames.Count -ne 64 -or $inputs.Count -ne 5) { throw 'Manifest mismatch' }
$null = New-Item -ItemType Directory -Path $stage
foreach ($dir in 'src','host','platform') {
    $null = New-Item -ItemType Directory -Path (Join-Path $stage $dir)
}
$from = $units + $inputs
$to = $oldNames + $inputs
for ($i = 0; $i -lt $from.Count; $i++) {
    foreach ($name in @($from[$i],$to[$i])) {
        if ($name -notmatch '^(src|host|platform)/[a-z0-9_]+\.(gy|gya|gyt|txt)$') { throw $name }
    }
    $dest = Join-Path $stage $to[$i]
    if (Test-Path -LiteralPath $dest) { throw 'Duplicate staged input' }
    Copy-Item -LiteralPath (Join-Path $source $from[$i]) -Destination $dest
}
Copy-Item -LiteralPath (Join-Path $previous 'build\gyeol.exe') -Destination (Join-Path $stage 'seed.exe')
$target = Join-Path $source 'build\via17.exe'
$pathBefore = $env:PATH
try {
    $env:PATH = ''
    Push-Location -LiteralPath $stage
    try {
        .\seed.exe rebuild -o $target
        if ($LASTEXITCODE) { throw 'Preview 17 seed failed' }
    } finally { Pop-Location }
    .\build\via17.exe rebuild -o build\via18.exe
    if ($LASTEXITCODE) { throw 'Preview 18 rebuild failed' }
    .\build\via18.exe rebuild -o build\via18-linux --target linux-x64
    if ($LASTEXITCODE) { throw 'Cross build failed' }
} finally { $env:PATH = $pathBefore }
Get-FileHash -LiteralPath .\build\via17.exe,.\build\via18.exe,.\build\via18-linux
~~~

The two Windows hashes should be identical. The cross-target ELF has its
own hash. With the checked Preview 18 cold build, both Windows generations
matched `build/gyeol.exe` and the Linux output matched `build/gyeol-linux-x64`.
Subsequent rebuilds use the Preview 18 filenames without staging.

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
