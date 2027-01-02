# Scalar proof manifest v4

The [v4 schema](scalar-proof-v4.json) extends the [v3 arithmetic
profile](scalar-proof-v3.md) to the six integer argument registers of a
System V x86-64 leaf. It keeps the same fields, integer syntax, ordered
export list, digest checks and [object binding](scalar-proof-targets.md).
Check [the module selection rules](scalar-proof-targets.md) for mixed
signatures, floating signatures and floating references first. For
integer-only claims use the first matching rule for all exports.

1. Use v4 for any export with five or six inputs, a reference shift, more
   than 32 reference terms or more than 12 nested calls.
2. Use v3 for a bitvector proof, a four-input polynomial or a claim with
   more than 65,536 concrete cases.
3. Use [v2](scalar-proof-v2.md) for a four-input exhaustive claim.
4. Use [v1](scalar-proof-v1.md) for the remaining claims.

The checker derives the version from the raw claims and rejects a different
label. The structural schema cannot count exact nesting. Choosing a larger
work allowance or changing the implementation alone leaves this rule intact.

## Arithmetic

Each export declares an inclusive signed i64 interval for every input, in
argument order. The positions `x0` through `x5` correspond to RDI, RSI,
RDX, RCX, R8 and R9 at leaf entry. COFF uses an adapter in front of that
same leaf. The checker validates its metadata and replays only the leaf
arithmetic. The separate observation tool retains its own input profile.

Each input, literal and operation occupies one postfix term. Terms, pending
operators, decoded nodes and evaluation slots grow with the input. The
checker validates the leaf interval against the enclosing object and the
selected per-file policy. Declaration checksums preserve historical defaults
of 64 KiB through 65,536 bytes and 128 KiB through 131,072 bytes. Larger
standalone scalar leaves use their emitted length for both default fields.

Exhaustive and bitvector claims support three additional operations.

| Formula | Gyeol | Result |
| --- | --- | --- |
| `shl(x0,3)` | `a << 3` | Shift left and keep the low 64 bits. |
| `sar(x0,3)` | `a >> 3` | Shift right and copy the sign bit. |
| `shr(x0,3)` | `a >>> 3` | Shift right and fill with zeros. |

The second operand must be a direct unsigned literal from 0 through 63.
The result is interpreted as signed i64. Polynomial claims still require
`add`, `sub` and `mul` throughout both expressions and a grid entry per
axis. Exhaustive claims cover the full Cartesian product, including unused
inputs. A bitvector claim uses `cases = 0` and must establish equivalence
and reference definedness across the whole domain.

## Replay allowance

`gyeol-verify` accepts an optional `--work N` in every replay mode. Its
automatic allowance per export is the larger of the catalog minimum
(256 units) and the decoded cost per tuple plus the input count.
An explicit quota is shared across the whole report. Use a positive decimal integer
up to `floor((2^63 - 1) / 65536)`. The optional helpers accept the same
flag on `scalar.py verify` and `scalar_proof.py check` or `create`.

A unit pays for 65,536 operations. For each concrete export, multiply its
case count by two plus the number of live arithmetic steps. Subtract the
exact cost from the remaining pool without rounding each claim up. An identity costs two operations per case, so 65,537
cases require three units.

For a symbolic export, the checker charges for whole-word congruence,
interval checks on disjoint input regions, counterexample searches and
Boolean operations. The allowance also bounds the diagram index. If a
full sweep fits the remaining budget, the checker reserves its cost before
building the diagram. If the diagram cannot finish, the checker can then
replay every tuple and report `replayCases` in its verdict. The original
claim retains `cases = 0`. If no complete proof fits, the checker returns
`spec_budget` and exit 2.

A producer can set `work: N` before `proof:` on a scalar declaration.
This changes the compiler allowance for that export only. Each consumer
chooses its own allowance independently. No field in a proof can increase
the replay quota. The legacy `caseLimit` in capabilities marks the
threshold for automatic method selection.

## Example

From `native/`, use fresh output paths and the matching compiler.

~~~sh
cc=./build/gyeol-linux-x64
cat > build/shift.gy <<'SOURCE'
@spec {range0:0 65536 work:5 proof:exhaustive result:shr(x0,8)}
fn highByte(v:i64)->i64{return v >>> 8;}
SOURCE
"$cc" dev build verify_scalar.gy -o build/gyeol-verify
python3 -I -B -S bootstrap/scalar_proof.py emit --dev build/shift.gy --compiler "$cc" --target linux-x64 -o build/shift-proof
(cd build/shift-proof && ../gyeol-verify proof.json --object object.bin --manifest manifest.json --work 5)
~~~

A successful `emit` packages the compiler output. The final command
independently checks the v4 companion and all 65,537 input values.
