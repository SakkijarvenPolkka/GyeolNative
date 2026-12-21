# Preview 19 · One module, two contracts

A caller should be able to rely on a function even when an AI agent rewrites its body. Keep the result formula and the resource limits separate from that implementation. The reference constrains observable values on declared inputs. The machine contract constrains the final symbol. Editing a function to meet either contract must preserve the other.

## A small, reproducible test

Build [affine.gy](../examples/affine.gy) from the [quick start](../README.md). It prints `41`. Exporting the same module selects `affine` and leaves the application entry point out of the object. The 11 bytes of the symbol are `48 0f af fe 48 01 d7 48 89 f8 c3`. The scalar decoder accounts for four instructions, no explicit stack, spills, branches or calls. It checks 32 × 32 × 64 input tuples without executing the code.

| Edit to a fresh copy | Expected outcome |
| --- | --- |
| Subtract the bias instead of adding it | `S324 spec_mismatch` at the subtraction. For `[0,0,1]` the result is −1 and the reference is 1. |
| Lower the limit to 10 bytes | `S324 max_bytes` with 11 actual bytes |
| Make the third range end at 64 | `S324 spec_budget` with 66,560 required tuples and 65,536 available |
| Replace multiplication with a division | Unsupported body, rejected even for a dead binding |
| Pass 32 as the multiplier from a Gyeol caller | `R008` at the call site |

The [tests](../tests/scalar_contract.py) also exercise negative bounds, compare 48 generated formulas against a separate evaluator and deliberately mutate the code generator. A wrong arithmetic instruction and an unexpected instruction have distinct failure reasons. A rejected module must produce no artifact.

## Shared paths

* A single declaration pass registers application functions, integer contracts and buffer kernels. A module can feed `check`, `build`, `object`, `header` and `proof`. A missing `main` only prevents an application build. `check --export` also requires an export. Invalid private helpers still fail the module.
* Checked bodies are materialized once. The program and object writers consume the same verified code. Tests compare the bytes in PE, ELF executables and ELF objects. [The pipeline](../examples/byte_pipeline.gy) calls the checked code from Gyeol using a byte view. [Generated IR](target-v1.md) can also call named byte and integer contracts.
* The scalar path consumes the application expression IR. The expression graph removes dead definitions and shares repeated expressions. Scheduling considers both orders for commutative nodes. Initializer scratch is released after its last use. The buffer decoder derives invariants from actual register reads and writes. System V buffer code can use XMM0 through XMM7.
* Leaf and buffer code share the SSE2 encoder. The byte decoder remains independent of instruction selection. Buffer structure and arithmetic analyses use the same decoded instructions in dedicated workspaces. Other encoders, the GIR frontend, legacy application optimizations, host assembler and image writers still have distinct responsibilities. Unifying the module does not yet give every function the same IR or allocator.

## Which values can be checked

Ordinary contracted integer bodies support a straight line of local definitions and a result, with one to three `i64` inputs. Use `+ - * & | ^`, unary negation and bitwise complement within this subset. A scalar reference uses `x0` through `x2`. The [core rules](core19.md) describe the signed input ranges.

SIMD maps accept `u8`, `u16` and `i16` elements in groups of one, two or four. Specify `each` for a repeated operation or `lanes` for separate outputs. The decoder first checks which physical input bytes can affect each output. The evaluator then enumerates the relevant inputs for each distinct formula and path. Existing `rgba8` and `pcm16` contracts still work. See [the ABI](kernel-abi.md) for the budgets and the conservative dependency rules.

| Example | Evidence |
| --- | --- |
| [Swap](../examples/byte_pipeline.gy) | Lane order 2, 1, 0, 3. Each output depends on one byte. |
| [Offset](../examples/signed_offset.gy) | 256 × 256 signed argument pairs |
| [Luma](../examples/luma.gy) | Three color inputs, explicit 24-bit budget, unchanged alpha |
| [PCM16](../examples/pcm_double.gy) | Signed saturation on both the vector and short path |

A missing specification is reported as unverified. A requested check outside the supported profile fails. Exclusive access to a foreign buffer and the validity of its allocation are caller obligations. The report measures the named symbol and excludes ABI adapters, application callers and external runtime behavior. Neither exhaustive evaluation over a declared domain nor a structural machine check establishes a wall-clock guarantee.

## Debug through an upper language

The [example translator](../examples/contract_compiler.gy) is written in Gyeol. It reads a title and two small postfix expressions on standard input. The first expression defines the reference and the second defines the implementation. It emits a Gyeol module and a UTF-8 byte map.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" build examples/contract_compiler.gy -o build/translate
printf 'demo\nx 3 * 7 +\n7 x 3 * +\n' | ./build/translate > build/generated.gy
"$cc" build build/generated.gy -o build/generated
./build/generated 5
~~~

The output is `22`. Change the last expression to `x 3 * 7 -` in a new input. The counterexample at zero is 7 versus −7. The `origin` field identifies the minus sign in the original expression. The tests cover both LF and CRLF after a multibyte title. This small translator exercises the public interface. A full upper language remains future work.

## Capacity and release checks

[Scale tests](../tests/scale.py) exercise 513 files and 8,193 functions. The previous 64-file and 1,024-function ceilings are gone. Source and code budgets are each 4 MiB, the token budget is 1,048,576 including EOF, and ordinary functions still have eight parameters and 32 active local slots at most. [Rebuild](selfhost.md) reads the manifest on each invocation.

[Equivalent implementations](../tests/contract_flow.py) cover 765 brightness variants, reordered operands, dead definitions and manual PCM. [Mixed modules](../tests/unified.py) exercise bounds, invalid writes, aliasing and code identity. See [the release record](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.19-dev/verification.json) for platform results, compiler hashes, optional C comparisons and any skipped checks. The release archives include separate compiler binaries for Linux and Windows. A cold source bootstrap and offline test tooling still use Python.
