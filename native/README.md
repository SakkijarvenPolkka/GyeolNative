# Gyeol · Easy Assembly for x86-64

**0.2.0-preview.18-dev** · [Verification record in Korean](docs/preview18.md) · [Preview 18 downloads](https://github.com/SakkijarvenPolkka/GyeolNative/releases/tag/v0.2.0-preview.18-dev) · [MIT](LICENSE)

Gyeol emits x86-64 machine code. Its kernel compiler checks the **entire exported function** against an explicit machine contract before writing a file. Its application compiler builds standalone Windows PE32+ and Linux ELF64 programs.

## Run your first program

Extract the [Windows x64](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.18-dev/Gyeol-0.2.0-preview.18-dev-win64.zip) or [Linux x64](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.18-dev/Gyeol-0.2.0-preview.18-dev-linux-x64.zip) archive and open its `native` directory. For a repository checkout or a source archive, [build the seed](#build-from-source) first. The CLI creates new files only. Use fresh output names when repeating commands.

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

## Write and check a kernel

Write the implementation as immutable expressions and give a separate
scalar reference for each output. For example, [PCM16](examples/pcm_double.gy)
doubles a signed sample with saturation.

~~~text
@spec { layout: pcm16 sample: min(32767,max(sub(0,32768),mul(s,2))) }
@machine_contract { target:x86_64 max_bytes:160 max_branches:8 require_simd:true }
fn pcm_double(data:*mut u8, byte_len:usize)->i32 {
    kernel i16 {
        let sample:i16 = load(data);
        return add_sat(sample,sample);
    }
}
~~~

The compiler assigns registers, emits a 16-byte loop and a 2-byte tail,
then checks the final bytes against the declared formula. Replacing
`add_sat` with `add_wrap` preserves the 135-byte size and 33 instructions.
It fails with `S324` on sample 16384, where wrapping gives −32768 and
the declaration requires 32767. Run `proof examples/pcm_double.gy -o build/pcm.json`
with the same compiler as below.

## Export an image kernel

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

Open `build/rgba8.json` and inspect `exports[0].proof`. The object contains 840 bytes including ELF metadata. The contract applies to the 262 bytes of the function, including guards, loops, tails and returns.

| Contract | Measured from the emitted function |
| --- | --- |
| `max_bytes: 263` | 262 bytes, 62 instructions |
| `max_branches: 8` | 8 branches with 8 verified targets |
| `max_stack: 0` and `allow_spill: false` | 0 explicit stack bytes, 0 spills |
| `allow_calls: false` and `allow_heap: false` | 0 calls, 0 allocations |
| `require_simd: true` | 37 SIMD instructions, 1 vector loop |

The expression version uses 19 instructions in its wide loop and 10 in
its tail. The [manual control](examples/premultiply_rgba8_asm.gy) uses
18 and 9 respectively. See `proof.loopBodies` for decoded costs.
The adjacent `spec` record shows the physical input masks and both
verified paths. The compiler establishes independence per output, then
checks all 65,536 input pairs against the supplied reference.
`arithmetic` remains `unverified` for unannotated functions, including
the [register example](examples/premul.gy). Timings come from a separate run.

### Call the object from C++

After the Linux export, use a C++17 compiler to build the [optional validation driver](bench/rgba.cpp). It compares the exported function to an independent reference and reports raw timings for a 3840 × 2160 frame.

~~~sh
c++ -std=c++17 -O3 -march=x86-64 -msse2 -mno-avx -Ibuild bench/rgba.cpp build/rgba8.o -o build/rgba
./build/rgba
~~~

See [width examples](examples/widths.gy), [expression form](examples/premul_expr.gy) and [Windows measurements](docs/windows-kernels18.json).

## Rebuild with Gyeol

A trusted Preview 18 seed reads 64 Gyeol sources and 5 text inputs. It assembles the host adapters and links the next compiler without an external language compiler, assembler or linker. The [native rebuild guide](docs/selfhost.md) describes the inputs and reproducibility checks.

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

The suite includes [arithmetic checks](tests/arithmetic.py),
[expression tests](tests/kernel_expr.py), [signed audio](tests/pcm.py)
and [985 mutations](tests/spec_mutations.py). It lists any skipped historical comparisons. The packaging command writes deterministic archives and per-file checksums under `build/packages`. For the separate C and C++ integration test, use `python3 -I -B -S tests/link_kernels.py --mutations --out build/measure` with `cc` and `c++` on Linux. Windows also requires `--zig PATH` pointing to an existing Zig executable.

Add `--all-pixels` for the optional long [pixel sweep](tests/check_pixels.c).
It covers all 2^32 RGBA values at each of four vector positions and three
tail positions. The [recorded Windows run](docs/windows-pixels18.json)
compared 30,064,771,072 output pixels with zero discrepancies. It does not
enumerate every joint combination of neighboring pixels.

## Further reading

- [Application language](GPT.md) · [Editing and diagnostics](docs/editing.md) · [Loop backend](docs/backend.md)
- [Experimental generated IR](docs/target-v1.md) · [Roadmap](docs/next.md)
- [Preview 16](docs/preview16.md) · [Historical measurements](docs/verification16.md) · [Preview 15](docs/preview15.md)
