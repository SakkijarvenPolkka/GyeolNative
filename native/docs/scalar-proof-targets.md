# Targets for the scalar proof manifest

The checker accepts the unversioned proof alone, the proof with its object, or
both files with a manifest. Select the first matching rule for the whole
module. Check the signature and reference of every export.
[Portable plans](scalar-portable.md) have a separate format and do not
select a native manifest version.

1. Use [v8](scalar-proof-v8.md) if any export has more than six parameters.
2. Use [v7](scalar-proof-v7.md) for a signature that mixes two or more
   of i64, f32 and f64 across its parameters and result. A single f32
   argument with an i64 result qualifies.
3. Use [v6](scalar-proof-v6.md) for a direct f32 or f64 signature, even
   for an identity, or a reference using `fma`, `sin`, `cos`, `exp` or `log`
   in either precision.
4. Use [v5](scalar-proof-v5.md) for a floating arithmetic reference on
   i64 words. SSE instructions in the body alone do not select v5.
5. Use [v4](scalar-proof-v4.md) for five or six inputs, a reference shift,
   more than 32 terms or more than 12 nested reference operations.
6. Use [v3](scalar-proof-v3.md) for a bitvector export, a four-input
   polynomial or more than 65,536 concrete evaluations.
7. Use [v2](scalar-proof-v2.md) for a four-input export.
8. Use [v1](scalar-proof-v1.md) for other supported modules.

Use the raw report for piecewise arithmetic or extended resource fields. The independent verifier checks supplied physical measurements against the decoded bytes. [Image replay](scalar-image.md) requires matching trusted build inputs.

Run `gyeol-verify capabilities --json` to inspect the input limits and formats.
The proof and manifest identify a supported profile using the fields below.

[Bitvector](scalar-symbolic.md) and [piecewise](scalar-pieces.md) reports
require raw proof replay without a v1 or v2 manifest. The
[extended resource profile](leaf-resources.md) also requires an object.
For a linked executable, follow the [image replay procedure](scalar-image.md).

| Compiler target | Proof and manifest `format` | Proof and manifest `abi` | Scalar replay |
| --- | --- | --- | --- |
| `linux-x64` | `ELF64` | `sysv-amd64` | Supported |
| `windows-x64` | `COFF` | `ms-x64` | Supported |
| `bare-x64` | Standalone report only | No object ABI | Unsupported |

A [standalone bare-x64 arithmetic report](bare-scalar.md) has no companion object. The [hosted example](../examples/scalar_proof.gy) mixes a program and arithmetic exports, so the compiler still rejects it with S362 on bare-x64. The native checker reports `unsupported_profile` (exit 2) for a standalone report. A hosted proof with a missing ABI is malformed.

## Native replay

Work from `native/` with the matching [Linux compiler](selfhost.md) and new output paths. This path uses only the source and the compiler. The supplied checker source must be built before it can be invoked.

~~~sh
cc=./build/gyeol-linux-x64
src=examples/scalar_proof.gy
"$cc" dev check --export "$src" --json --target linux-x64
"$cc" dev proof "$src" -o build/scalar.json --target linux-x64
"$cc" dev object "$src" -o build/scalar.o --target linux-x64
"$cc" dev build verify_scalar.gy -o build/gyeol-verify
./build/gyeol-verify build/scalar.json --object build/scalar.o
~~~

The [Gyeol program](../verify_scalar.gy) returns `scope="scalar-arithmetic"`. Here `objectCompared` is true and `manifestCompared` is false. The exhaustive `gap` claim covers 289 inputs. The polynomial `squares` claim uses a 3 × 3 grid. The numbers count arithmetic cases. They have no timing or instruction-count meaning.

## Read the size of one function

In a hosted compiler proof, read `exports[].proof.bytes` and
`exports[].proof.instructions` for the checked function. Both include
the return instruction. Declared upper bounds appear separately as
`maxBytes` and `maxInstructions`. An omitted bound imposes no declared
limit for that field. `objectBytes` describes the entire object.

The [example](../examples/scalar_proof.gy) above gives the following
results with this compiler on `linux-x64`.

| Symbol | Function bytes | Static instructions | Arithmetic cases |
| --- | ---: | ---: | --- |
| `gap` | 24 | 7 | 289 exhaustive |
| `squares` | 15 | 5 | 9 grid points |

The same static counts appear under `functions[].machine.proof` in
`inspect` and `symbol.machine.proof` in `query` for the corresponding
function. The counts describe the checked code range. They do not
measure execution time. The standalone bare report omits these hosted
object metrics. A file length cannot substitute for them.

## Add the companion

Copy the matching tools archive's `native/` contents into the same directory as the sources. Run these commands in the shell used above.

~~~sh
tool=bootstrap/scalar_proof.py
d=build/scalar-bundle
python3 -I -B -S "$tool" emit "$src" --compiler "$cc" --target linux-x64 -o "$d"
cmp "$d/proof.json" build/scalar.json
cmp "$d/object.bin" build/scalar.o
(cd "$d" && ../gyeol-verify proof.json --object object.bin --manifest manifest.json)
python3 -I -B -S "$tool" check "$d/manifest.json" --proof "$d/proof.json" --object "$d/object.bin"
python3 -I -B -S "$tool" create --proof build/scalar.json --object build/scalar.o --checker ./build/gyeol-verify -o build/legacy-v1.json
cmp "$d/manifest.json" build/legacy-v1.json
~~~

`emit` packages the files and reports `independentReplay=false`. Only the native executable computes the arithmetic verdict. With all three files, both comparison flags must be true. The helper requires both exact file hashes and every ordered result before `check` or `create` reports `independentReplay=true`.

If a valid pair returns `checker_unavailable`, build the checker at the default path above or supply its path using `--checker`. On Windows the default is `build/gyeol-verify.exe`. The default is relative to the helper's native directory. Running a helper from a separate tools tree requires the correct executable path. Do not omit a supplied manifest or substitute a Python checker.

## Comparing a hosted object

With `--object`, the native checker reads the matching Gyeol object profile.
Each reported `linkSymbol` must resolve to the corresponding external
function in the executable section. The ELF64 symbol identifies the leaf
and its size. For COFF the symbol and runtime range identify the adapter
at `entryOffset`. Its length must match `adapterBytes`. The metadata check
does not follow the adapter's instructions. In both formats `offset` and `proof.bytes`
describe only the checked arithmetic bytes.

The ELF64 profile has no relocations. COFF permits only the expected
image-relative entries in the separate runtime function table. A missing
or inconsistent object binding fails with `object_mismatch` and exit 1.
The checker never executes object data. Its arithmetic verdict excludes
adapter behavior, unwind correctness, linker behavior and program execution.
Use a trusted manifest to bind the entire files, including unused padding.
Proof-only replay keeps `objectCompared=false`.

## Compatibility rules

- Preserve the original proof bytes, full object, required integer manifest version, field sets, ordered exports and both file hashes. Choose the manifest version from all exports as described above. Copy `symbol`, `linkSymbol`, `arithmetic`, `inputRanges` and `spec` exactly. The COFF proof retains its required `scope`. The companion never gains a `scope` or `target` field.
- Both fields in the table must match. A recognized spelling cannot repair a mixed pair. Neither a filename nor a successful program build determines the proof profile. The profile describes declared artifacts only. Compare the formulas and ranges to a trusted specification.
- Keep the native interface `gyeol-verify PROOF.json [--object FILE [--manifest MANIFEST.json]] [--work N] [--max-bytes N]`. Pass relative paths from the directory containing the files. A successful replay exits 0. Rejected evidence exits 1. Unsupported profiles, budgets and usage exit 2. The native checker has no `--target` option. The [work allowance](scalar-proof-v4.md#replay-allowance) is local to this invocation and applies to every manifest version.
- The default limits in `machine.scalarChecks.readLimits` are 4 MiB per report, 16 MiB per companion and 32 MiB per object. Pass `--max-bytes N` to the checker or projection helper to set a local byte ceiling per artifact. The checker validates lengths after the runtime loads each file. This option does not limit operating-system memory allocations. Concrete exports share the exact remaining operation count. Symbolic replay reserves whole units. Export count has no separate ceiling. `objectBytes` counts the whole object. An export's `proof.bytes` and `proof.instructions` are descriptive static values for its arithmetic body.
- A future flat-image profile needs its own explicit target, artifact identity and independently checkable arithmetic evidence. Do not use either hosted ABI for that purpose. No additional wire version is assigned here.

## Require a particular target

The optional manifest tool extends `check` and `create` with one optional `--target`. For example, append `--target linux-x64` to either helper command above. With a matching profile the command sends the same files and arguments to the native checker. Omitting it preserves the original interface. After validating the file fields, the helper checks the requested pair before invoking the native checker. A different supported pair returns `target_mismatch` with `requestedTarget` and `declaredTarget` and exits 1. The helper rejects unavailable names, aliases and duplicate requests as command syntax with exit 2. It writes no new manifest on failure.

With the developer tools installed, run `python3 -I -B -S tests/scalar_proof_targets.py --selector` to exercise both target filters and the original interface. Use `--native-only` for just the native compiler and checker.
