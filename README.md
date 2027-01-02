# GNlang (Gyeol Native)

**AI writes. Humans specify. GNlang proves.**

GNlang (결 in Korean) is a low-level language with a self-hosted compiler for Windows and Linux x86-64. Give a function a formula, an input range and a code-size budget. For supported functions, GNlang checks the **machine code it emits** against those requirements. A failed arithmetic check can give you an input that reproduces the bug.

[한국어](README.ko.md) · [Download](https://github.com/SakkijarvenPolkka/GyeolNative/releases) · [Language guide](native/README.md) · [Examples](native/examples) · [Changes](native/docs/changes.md) · [MIT license](LICENSE)

## A one-character bug

The first function in [affine.gy](native/examples/affine.gy) computes `value × factor + bias`. Its contract covers **65,536** input triples.

```gy
@spec { range0: 0 31 range1: 0 31 range2: 0 63 result: add(mul(x0, x1), x2) }
@machine_contract {
    target: x86_64 max_bytes: 32 max_stack: 0 max_branches: 0
}
fn affine(value:i64, factor:i64, bias:i64)->i64 {
    let product = value * factor;
    return product + bias;
}
```

Change `+ bias` to `- bias` in a copy. GNlang rejects the build with `S324` and reports a counterexample.

| Input | Expected | Actual |
|---|---:|---:|
| `value = 0`, `factor = 0`, `bias = 1` | 1 | −1 |

Restore the addition and set `max_bytes` to `10`. The x86-64 function body takes **11 bytes** in four instructions, excluding any ABI entry code. The arithmetic still holds, but the code exceeds its budget. These are [two independently reproducible checks](native/README.md#try-two-independent-failures) on one function.

## Run it in development mode

Get the 0.2.0 offline ZIP for your host from [GitHub Releases](https://github.com/SakkijarvenPolkka/GyeolNative/releases). Choose `Gyeol-0.2.0-win64-offline.zip` or `Gyeol-0.2.0-linux-x64-offline.zip`. Check the file against `SHA256SUMS`, extract it into a fresh directory and open `native/`. The compiler command is still `gyeol` (`gyeol-linux-x64` in the Linux kit), source files use `.gy`, and package names keep the `Gyeol-` prefix. Preserve executable permissions on Linux. If you're building from source, [start with a trusted compiler](native/docs/selfhost.md#from-source-only).

**Windows PowerShell**

```powershell
.\build\gyeol.exe dev check examples\affine.gy --json
.\build\gyeol.exe dev build examples\affine.gy -o build\affine.exe
.\build\affine.exe
```

**Linux**

```sh
./build/gyeol-linux-x64 dev check examples/affine.gy --json
./build/gyeol-linux-x64 dev build examples/affine.gy -o build/affine
./build/affine
```

The program prints `41` for `12 × 3 + 5`. Use a fresh output name when repeating a build. The `dev` command checks declared function contracts and leaves the project **uncertified**.

## Certify a project

In 0.2.0, `check`, `build`, `object`, `header`, `proof` and `verify` require tools issued for an independently approved project policy. Missing tools or unsupported code stop the command. The compiler never switches to `dev` on its own.

| Check | What it establishes |
|---|---|
| [`@spec`](native/docs/scalar-symbolic.md) | Every function, including `main`, agrees with its approved formula on the declared inputs. |
| [`@machine_contract`](native/docs/leaf-resources.md) | The decoded instructions fit the approved limits on code size, instructions, branches, literals and read-only data. |
| [No More Hardcoding](native/docs/generalization-review.md) | With `nmh:data`, GNlang checks required data and call dependencies and tests equivalent rewrites against the same contracts. |
| [`gyeol-verify`](native/docs/closed-project.md) | A separate executable rechecks the final bytes, symbols, call targets, relocations and evidence. |

### Try the metered bill

The [example policy](native/examples/certified-bill/gyeol.policy.json) sets a base fee of 500 cents and a unit price of 17 cents. [The implementation](native/examples/certified-bill/bill.gy) reads the price from a table. For 27 units and a 4-cent rebate, the result is **955**.

Start in `native/` with Python 3.11 or newer. The digest below identifies **only this example policy**. For your own project, obtain the digest from an independent reviewer and protect the issued tools from edits by project authors.

**Windows PowerShell**

```powershell
py -3 -I -B -S bootstrap/certify.py --compiler build/gyeol.exe --policy examples/certified-bill/gyeol.policy.json --approve-sha256 cb15d7906581421d99e7d29471679c789c05b869b88f09bbb309cd5f63c0037b --out ../approved-tools
cd examples/certified-bill
..\..\..\approved-tools\gyeol.exe build bill.gy -o bill.exe
..\..\..\approved-tools\gyeol.exe verify bill.gy -o bill.exe
.\bill.exe 27 4
```

**Linux**

```sh
python3 -I -B -S bootstrap/certify.py --compiler build/gyeol-linux-x64 --policy examples/certified-bill/gyeol.policy.json --approve-sha256 cb15d7906581421d99e7d29471679c789c05b869b88f09bbb309cd5f63c0037b --out ../approved-tools
cd examples/certified-bill
../../../approved-tools/gyeol-linux-x64 build bill.gy -o bill
../../../approved-tools/gyeol-linux-x64 verify bill.gy -o bill
./bill 27 4
```

Keep the receipt beside its artifact. Both `build` and `verify` should report `"certified":true`. For other outputs, use `verify --artifact object`, `verify --artifact header` or `verify --artifact proof` with the matching file. See [installation and policy migration](native/docs/rc4.md) and the [trust boundary](native/docs/closed-project.md).

### Where the proof ends

Project certification covers one source file with a direct call tree of **1–8 pure `i64` functions** rooted at `main`. Each function takes 1–4 arguments with approved integer ranges, up to 65,536 input combinations. Version 2 policies can distinguish equal-valued constants, table entries and call results by name. A reviewer still has to decide whether the policy expresses the intended behavior.

Use explicit `dev` for loops, recursion, FFI, floating point, dynamic table indexing, indirect calls and multi-file applications. Some [standalone arithmetic proofs](native/docs/spec-extended.md) cover more language features. The project checks cannot establish arbitrary program correctness or rule out every hardcoded shortcut.

## Reproduce the release checks

In a fresh offline kit, run `python3 -I -B -S tests/run.py --mode dev` from `native/`. On Windows use `py -3` in place of `python3`. Follow the kit's README for the separate certification suite.

The [0.2.0 host replay](https://github.com/SakkijarvenPolkka/GyeolNative/actions/runs/53285915830) measured the following counts. The [release gate](native/docs/release-readiness.md) also requires a fresh installation on each host, four generations of self-hosting and a [70,000-function comparison](native/docs/parallel.md) against a serial build with observed worker overlap.

| Host | Regression suites | Checks | Additional CLI cases |
|---|---:|---:|---:|
| Windows x64 | 174 | 47,692 | 146 |
| Linux x64 | 174 | 47,645 | 146 |

For the exact release commit, download `Gyeol-0.2.0-verification.zip`, check its digest and open the extracted directory. Replace `COMMIT` with the independently verified 40-character commit ID.

```sh
python3 -IBS scripts/evidence.py records/windows-x64 records/linux-x64 --require-all --summary verification.json --commit COMMIT
```

For a historical performance comparison, the [Preview 38 Pillow experiment](README.ko.md#pillow의-함수-하나를-바꿔-본-결과) measured 0.48 ns/pixel for Gyeol including the row copy, 0.46 for hand-written SSE2 and 1.52 for Pillow C compiled with GCC 13. These were medians of 15 runs on a single 2.30 GHz Xeon with 1,920-pixel rows. The arithmetic check covered the Gyeol routine alone.

## Explore the compiler

The compiler and seed are written in GNlang and its assembly language. Both hosts emit Linux ELF64 and Windows PE32+ programs, ELF64 and COFF objects, x64 UEFI applications and flat board images for x86-64, AArch64 and RV64IM. Certification applies to the x64 project profile described above.

[Targets and toolchain](native/README.md#choose-a-target) · [Self-hosting](native/docs/selfhost.md) · [Machine code and ABI](native/docs/kernel-abi.md) · [Guide for AI agents](native/GPT.md) · [Contributing](AGENTS.md)

## Contributors

- **ChatGPT (OpenAI)** contributed to language design, compiler implementation, backend development, self-hosting, verification, testing and optimization as an AI co-developer.

GNlang is available under the [MIT License](LICENSE).
