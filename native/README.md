# 결 · Gyeol 0.2.0-preview.16

An experimental standalone x86-64 compiler. Its parser, type checker and program code generator
are in Gyeol (`src/*.gy`). The OS entry points and initial bootstrap use an
offline assembler written in Python. The generated programs and the two
compiler binaries do not start Python, Node.js, Git or a VM.

[Preview 16](docs/preview16.md) describes compiler-state checks, ownership,
temporary storage, record sequences, bit operations, binary64 arithmetic and verified SIMD.
Try [nearest-point search with SVG output and Hangul text matching](docs/preview16.md#two-small-applications) after the first build.
[The backend](docs/backend.md) explains the typed loop representation,
register allocation, inspection counters and matched comparison runs.
[Verification](docs/verification16.md) gives raw timing data, memory
samples, compile-time costs and limitations for Windows and Linux.
See [the measurement protocol](docs/agent-pilot.md) for the costs that
remain unknown and [decision criteria](docs/decision.md) for the limits
of this experiment.

[Preview 15](docs/preview15.md) covers the shorter syntax, structured
diagnostics, array updates, text indexing, modules and reproducible checks.
[Editing a checked program](docs/editing.md) explains native symbol queries,
byte-exact extraction and the optional offline transaction driver.
[GPT.md](GPT.md) is generated from the canonical [spec](docs/language.json).

## Linux x86-64

~~~sh
cd native
python3 -I -B -S bootstrap/assemble.py linux
./build/gyeol-linux-x64 rebuild -o build/second
./build/gyeol-linux-x64 check examples/sum.gy
./build/gyeol-linux-x64 build examples/sum.gy -o build/sum
./build/sum 100
python3 -I -B -S tests/targets.py
~~~

## Windows x64

~~~powershell
cd native
python -I -B -S bootstrap/assemble.py all
python -I -B -S bootstrap/assemble.py linux
.\build\gyeol.exe check examples\sum.gy
.\build\gyeol.exe build examples\sum.gy -o build\sum.exe
.\build\sum.exe 100
python -I -B -S tests\targets.py
~~~

The expected answer is `5050`. Use a new output filename. Append
`--target linux-x64` or `--target windows-x64` to cross-compile. Linux emits
static position-independent ELF64 with a non-executable stack. Windows emits
PE32+. The test suite runs local outputs and compares all 40 image digests,
including both target formats and timed variants, against a checked-in manifest.

Use Python 3.11+ for the offline bootstrap and test harness. No package install.
`all` is Windows-specific. It compiles the core twice with successive native
compilers and checks the outputs byte for byte. Linux uses the same two-pass
check. Its compiler carries an immutable host prefix and rebuilds the whole
Gyeol core from source. The Windows host uses a pinned separate platform object. `platform/targets.gyt` contains versioned target templates
with an integrity check. It is input to the assembler.

The older preview.11 release is preserved at the repository root.

## Offline release builds

In a portable ZIP, start in the included native directory. The compiler is
ready to run. On Linux, extract with an archive tool that preserves Unix
executable mode. On Windows, keep platform/windows-x64.gyl alongside the
sources when using rebuild. The CLI itself is in build.

~~~sh
./build/gyeol-linux-x64 --version
./build/gyeol-linux-x64 context --budget 2000
./build/gyeol-linux-x64 check examples/compact.gy --json --fix-suggestions
./build/gyeol-linux-x64 build examples/compact.gy -o build/compact
./build/compact 100
~~~

The half-open loop sums 0 through 99 and prints 4950. Use
`.\build\gyeol.exe` and an output path ending in .exe on Windows.

After a native bootstrap on either host, the following commands run
without downloading packages. Use python on Windows.

~~~sh
python3 -I -B -S bootstrap/catalog.py --check
python3 -I -B -S bootstrap/portable.py
python3 -I -B -S tests/run.py
python3 -I -B -S bootstrap/package.py --write
~~~

The portable linker compiles platform/sources.txt with the host Gyeol
compiler, links that same checked core to both platform prefixes and
requires byte identity with the current host compiler. The release test
compares repeated packaging runs, extracts fresh source and portable
trees, rebuilds and exercises the host CLI with an empty PATH. The
independent Windows and Linux runs must agree on the archive digests.
Cross-building the first ELF seed on Windows alone cannot establish this.

The test runner reports a count per suite, optional comparisons that
were skipped, and any failure. Pass --vocab, --previous, --pre-fix,
--review, --stable and --peer to include local reference data. Run tests/run.py
--help for the matching revisions. The runner reports the Windows shell
checks separately because that suite counts rebuilds and tool absence
independently.

The ZIP files under build/packages use the allowlist in
platform/distribution.txt and contain SHA256SUMS. Source archives have
no compiler executable. The initial assembler, release scripts, optional
project driver and test harness still use Python. The native core can
rebuild itself using the fixed platform components. The platform layer
does not yet bootstrap fully from Gyeol.

See [Preview 15 measurements](docs/verification.md) and [next work](docs/next.md).
