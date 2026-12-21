# Gyeol · Easy Assembly for x86-64

**0.2.0-preview.17-dev** · [Downloads](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.17-dev) · [한국어 설계 및 검증 기록](docs/preview17.md) · [MIT](LICENSE)

Gyeol emits x86-64 machine code. Its kernel compiler checks the **entire exported function** against an explicit machine contract before writing a file. Its application compiler builds standalone Windows PE32+ and Linux ELF64 programs.

## Run your first program

Extract a Windows x64 or Linux x64 release archive and open its `native` directory. For a repository checkout or a source archive, [build the seed](#build-from-source) first. The CLI creates new files only. Use fresh output names when repeating commands.

**Windows x64 · PowerShell**

~~~powershell
.\build\gyeol.exe --version
.\build\gyeol.exe build examples\sum.gy -o build\sum.exe
.\build\sum.exe 100
~~~

**Linux x86-64**

~~~sh
./build/gyeol-linux-x64 --version
./build/gyeol-linux-x64 build examples/sum.gy -o build/sum
./build/sum 100
~~~

[sum.gy](examples/sum.gy) prints `5050` for this input. If your archive extractor dropped the Linux executable bit, run `chmod +x build/gyeol-linux-x64` first.

## Export a kernel

[premultiply_rgba8.gy](examples/premultiply_rgba8.gy) processes a caller-owned RGBA8 buffer in place. The first loop handles four pixels per iteration and the second handles the remaining pixels. One call covers the full frame.

~~~c
int premultiply_rgba8(uint8_t *data, size_t byte_len);
~~~

Pass the buffer size in **bytes**. It must be divisible by four. A zero-length call succeeds even with a null pointer. For positive lengths the caller must supply a valid, exclusively writable region. The function returns `0` on success and `1` for a rejected length, null address with positive length or address wrap. Read the [memory and ABI rules](docs/kernel-abi.md) before integrating it.

**Windows x64 · PowerShell**

~~~powershell
.\build\gyeol.exe object examples\premultiply_rgba8.gy -o build\rgba8.o
.\build\gyeol.exe header examples\premultiply_rgba8.gy -o build\rgba8.h
.\build\gyeol.exe proof examples\premultiply_rgba8.gy -o build\rgba8.json
~~~

**Linux x86-64**

~~~sh
./build/gyeol-linux-x64 object examples/premultiply_rgba8.gy -o build/rgba8.o
./build/gyeol-linux-x64 header examples/premultiply_rgba8.gy -o build/rgba8.h
./build/gyeol-linux-x64 proof examples/premultiply_rgba8.gy -o build/rgba8.json
~~~

Both hosts export a relocatable **ELF64 System V AMD64** object, a C header and a JSON report. Each command verifies the same module. The object needs no Gyeol runtime. The Windows integration test wraps the same function bytes in COFF for testing. The compiler does not export Win64 COFF directly.

### Read the proof

Open `build/rgba8.json` and inspect `exports[0].proof`. The object contains 840 bytes including ELF metadata. The contract applies to the 263 bytes of the function, including guards, loops, tails and returns.

| Contract | Measured from the emitted function |
| --- | --- |
| `max_bytes: 320` | 263 bytes, 62 instructions |
| `max_branches: 8` | 8 branches with 8 verified targets |
| `max_stack: 0` and `allow_spill: false` | 0 explicit stack bytes, 0 spills |
| `allow_calls: false` and `allow_heap: false` | 0 calls, 0 allocations |
| `require_simd: true` | 37 SIMD instructions, 1 vector loop |

A violation or an instruction the verifier cannot establish fails the export. Arithmetic and performance have separate checks. In the [register example](examples/premul.gy), changing one shift from 8 to 9 keeps the same instruction count and size while producing 7,812 wrong results in 65,536 input pairs.

### Call the object from C++

After the Linux export, use a C++17 compiler to build the [optional validation driver](bench/rgba.cpp). It compares the exported function to an independent reference and reports raw timings for a 3840 × 2160 frame.

~~~sh
c++ -std=c++17 -O3 -march=x86-64 -msse2 -mno-avx -Ibuild bench/rgba.cpp build/rgba8.o -o build/rgba
./build/rgba
~~~

See [width examples](examples/widths.gy), [expression form](examples/premul_expr.gy) and [Windows measurements](docs/windows-rgba17.json).

## Rebuild with Gyeol

A trusted seed reads 64 Gyeol sources and 5 text inputs. It assembles the host adapters and links the next compiler without an external language compiler, assembler or linker. The [native rebuild guide](docs/selfhost.md) describes the inputs and reproducibility checks.

~~~powershell
.\build\gyeol.exe rebuild -o build\next.exe
.\build\next.exe rebuild -o build\cross-linux --target linux-x64
~~~

~~~sh
./build/gyeol-linux-x64 rebuild -o build/next
./build/next rebuild -o build/cross.exe --target windows-x64
~~~

## Build from source

From a fresh `native` directory, use Python 3.11+ and its standard library to create the first seed. The offline test and packaging scripts also use Python.

**Windows x64 · PowerShell**

~~~powershell
python -I -B -S bootstrap/assemble.py all
~~~

**Linux x86-64**

~~~sh
python3 -I -B -S bootstrap/assemble.py linux
~~~

Run the following from the full source tree. On Windows substitute `python` for `python3`.

~~~sh
python3 -I -B -S bootstrap/catalog.py --check
python3 -I -B -S bootstrap/host_sources.py --check
python3 -I -B -S bootstrap/portable.py
python3 -I -B -S tests/run.py
python3 -I -B -S bootstrap/package.py --write
~~~

The suite lists any skipped historical comparisons. The packaging command writes deterministic archives and per-file checksums under `build/packages`. For the separate C and C++ integration test, use `python3 -I -B -S tests/link_kernels.py --out build/measure` with `cc` and `c++` on Linux. Windows also requires `--zig PATH` pointing to an existing Zig executable.

## Further reading

- [Application language](GPT.md) · [Editing and diagnostics](docs/editing.md) · [Loop backend](docs/backend.md)
- [Experimental generated IR](docs/target-v1.md) · [Roadmap](docs/next.md)
- [Preview 16](docs/preview16.md) · [Historical measurements](docs/verification16.md) · [Preview 15](docs/preview15.md)
