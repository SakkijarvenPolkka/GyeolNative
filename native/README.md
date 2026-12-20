# 결 · Gyeol 0.2.0-preview.15

A standalone x86-64 compiler. Its parser, type checker and program code generator
are in Gyeol (`src/*.gy`). The OS entry points and initial bootstrap use an
offline assembler written in Python. The generated programs and the two
compiler binaries do not start Python, Node.js, Git or a VM.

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
