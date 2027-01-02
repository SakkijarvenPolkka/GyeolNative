# Scalar proof manifest v3

Use the smallest compatible version of `gyeol.scalar-proof` for the entire
module. Check [typed and floating claims](scalar-proof-targets.md)
first. Then check whether any export requires [v4](scalar-proof-v4.md)
because it has five or six inputs, a reference shift, more than 32 terms
or more than 12 nested operations. For all remaining modules, apply these
rules in order.

1. Use v3 if any export has `arithmetic = "bitvector"`, a four-input
   polynomial or more than 65,536 concrete evaluations.
2. Otherwise use [v2](scalar-proof-v2.md) if an export has four inputs.
3. Otherwise use [v1](scalar-proof-v1.md).

The compiler records the method it actually used. A source declaration
with `proof:auto` can therefore produce any supported manifest version.
Changing just the version field always invalidates a manifest.

## Coverage

The [v3 schema](scalar-proof-v3.json) retains the v1 lexical, digest, ordering
and object binding requirements. Each export declares one through four
inclusive signed i64 ranges. The formula may refer to any declared position
from `x0` through `x3`. The signed integer `spec.cases` counts concrete
evaluations. The method determines how to verify coverage.

| Method | Required cases | Required arithmetic evidence |
| --- | --- | --- |
| `exhaustive` | Product of all range widths | Replay every tuple, including unused axes. |
| `polynomial` | Product of the widths in `spec.grid` | Derive every grid dimension from both expressions and check all grid points and reference bounds. |
| `bitvector` | 0 | Prove the equality of the two outputs and the definedness of each reference operation throughout the declared ranges. |

Only a polynomial proof includes `grid`. A bitvector proof has no concrete
test points. Its reference permits `add sub mul min max band bor bxor`.
Intermediate reference arithmetic must stay within signed i64. The
implementation follows the decoded machine operations, including wrapping
integer arithmetic. The checker reconstructs the Boolean functions from
the formula and decoded bytes. It rejects a differing result, an undefined
reference or an incomplete search.

The old case boundary distinguishes wire versions. Resource limits apply
separately during compilation and independent replay. The [replay allowance](scalar-proof-v4.md#replay-allowance)
applies across manifest versions. A successful `emit`
only packages the artifacts. To obtain an independent arithmetic verdict,
run the native checker with the exact proof, object and companion. A
replay refusal leaves the claim unverified.

## Example

From `native/`, choose a fresh output directory.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" dev build verify_scalar.gy -o build/gyeol-verify
python3 -I -B -S bootstrap/scalar_proof.py emit --dev examples/spec_auto.gy --compiler "$cc" --target linux-x64 -o build/auto-proof
(cd build/auto-proof && ../gyeol-verify proof.json --object object.bin --manifest manifest.json)
~~~

The [target rules](scalar-proof-targets.md) restrict independent replay to
standalone scalar exports in the hosted ELF64 and COFF profiles. Bare
reports and additional machine contracts remain outside this verdict.
