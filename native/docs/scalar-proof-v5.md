# Scalar proof manifest v5

Check [v7](scalar-proof-v7.md) for mixed signatures first. Then check
[v6](scalar-proof-v6.md) for homogeneous f32 and f64 signatures and
references using fused multiply-add or elementary functions.
For a module of i64 signatures with none of those reference operations,
use [v5](scalar-proof-v5.json) if any reference uses the floating arithmetic
below. Otherwise keep the [earlier selection rules](scalar-proof-v4.md).
The manifest covers the complete raw proof and object, including older
claims in a mixed module. See the [complete selection rules](scalar-proof-targets.md).

## Arithmetic contract

The checked leaf ABI takes and returns i64 words. For binary64 the signed
word denotes its exact 64-bit representation. Binary32 reads the low word
and writes a zero-extended result. Ranges enumerate inclusive signed
**encodings**. For example, 1065353216 through 1065353218 are the first
three binary32 values starting at 1.0. The full signed i64 interval covers
every binary64 encoding, including both zeros, infinities and NaNs.

| Binary32 | Binary64 | Operation |
| --- | --- | --- |
| `f32add(a,b)` | `f64add(a,b)` | Add |
| `f32sub(a,b)` | `f64sub(a,b)` | Subtract |
| `f32mul(a,b)` | `f64mul(a,b)` | Multiply |
| `f32div(a,b)` | `f64div(a,b)` | Divide |

Each input and result in these formulas is a word. Nest operations to
express a sequence with separate rounding at each step. In the body,
convert the inputs using `f32_from_bits` or `f64_from_bits`, operate on
like-typed values and convert back with `f32_bits` or `f64_bits`.
See [scalar_float.gy](../examples/scalar_float.gy).

```gy
@spec {
    range0: 1065353216 1065353218
    range1: 0 2
    result: f32div(x0,x1)
}
fn ratio(a:i64,b:i64)->i64 {
    return f32_bits(f32_from_bits(a)/f32_from_bits(b));
}
```

This profile assumes the usual x86-64 SSE2 control settings in MXCSR.
Rounding is nearest with ties to even, exceptions are masked and
subnormals are preserved on input and output. Callers must establish
those controls. The proof concerns result bits, excluding exception
status flags. No instruction changes the rounding mode. Each operation
is separately rounded, including multiply followed by add.

Floating division by zero follows SSE semantics. Invalid operations with
no NaN operand produce the negative quiet indefinite NaN. Otherwise the
first NaN operand supplies the quieted payload and sign. The contract
compares signed zeros and NaNs bit for bit. This is a target-specific
property of the decoded operations. Ordinary source expressions outside
this profile retain the language's usual NaN rules.

## How the result is established

The compiler decodes each sequence from the final bytes. The two
register transfers, one scalar operation and result transfer count as
four physical instructions. Mismatched precisions, memory operands,
unexpected register pairings and unmatched transfers fail. The offline
checker independently reconstructs these operations from the leaf.
It never executes submitted binaries.

A small box can be swept in full. The compiler evaluates binary32/64 with
an integer significand model and explicit guard, round and sticky bits.
The offline replay instead uses ordinary Gyeol floating operations.
For larger domains a word-level proof can show two expressions agree
for every input by matching each ordered floating operation and its
operands. It can also recognize common integer operations while checking
every reachable integer reference intermediate. Reordering floating
operands or changing the rounding sequence requires separate evidence.
An inconclusive proof never authorizes the export.

Floating arithmetic claims cannot use `proof: poly`. The v5 formula
language excludes transcendental functions, fused multiply-add, general
real-number identities and numerical tolerance. The host adapter and any caller-side conversions remain outside
the checked leaf.

## Reproduce

From `native/` with the rebuilt compiler and verifier, use a new directory.

```sh
python3 -I -B -S bootstrap/scalar_proof.py emit --dev examples/scalar_float.gy \
  --compiler build/gyeol-linux-x64 --target linux-x64 -o build/float-proof
(cd build/float-proof && ../gyeol-verify proof.json --object object.bin --manifest manifest.json)
python3 -I -B -S tests/scalar_float.py
python3 -I -B -S tests/scalar_fp_decode.py
```
