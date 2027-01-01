# Exact scalar arithmetic in the local candidate

A standalone `@spec` on an ordinary i64 leaf may ask for a bounded
symbolic proof. The existing input limit is four inclusive signed ranges.

~~~gy
@spec {
    range0: -1000000000 1000000000
    range1: -1000000000 1000000000
    proof: symbolic
    result: add(x0,x1)
}
fn carry_sum(a:i64,b:i64)->i64 {
    return (a ^ b) + 2*(a & b);
}
fn main()->i64 { return carry_sum(-11,17); }
~~~

Save this as `sum.gy` in the native tree. Use new output names each time.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" build verify_scalar.gy -o build/gyeol-verify
"$cc" check sum.gy --json
"$cc" proof sum.gy -o build/sum.json
"$cc" object sum.gy -o build/sum.o
"$cc" build sum.gy -o build/sum
./build/sum
./build/gyeol-verify build/sum.json --object build/sum.o
~~~

## Choosing a method

* Omit the selector to keep the exhaustive profile and its 65,536-tuple cap.
* `proof: poly` retains the existing complete polynomial grid,
  at most three arguments and 65,536 grid points. A grid needs a valid
  degree bound per argument and a defined reference throughout the box.
* `proof: auto` uses exhaustive replay on small boxes. Above that limit
  it tries a legal complete grid, then exact bitvectors on eligible leaves.
* `proof: symbolic` requests bitvectors even for small boxes. The raw
  report records the selected method as `bitvector` with `cases` equal
  to zero. This count describes concrete sweep points. A nonempty declared
  domain and a complete equivalence decision are still required.

The supported operations are add, subtract, multiply, signed min and max,
bitwise AND, OR and XOR over i64. Each reference intermediate must fit
in signed i64. The implementation follows the wrapping machine instructions.
Returning the right bits after a reference overflow remains a failure.
Loops, arbitrary control flow, division, floating point, memory reads,
recursive calls and foreign code are outside this profile.

## What gets checked

The compiler reconstructs a word expression from the final decoded
instructions. Structurally equal expressions with safe signed intervals
can discharge directly. Other cases build reduced ordered binary decision
diagrams over the admitted signed input ranges. Any reference overflow
or unequal result sets a violation. A satisfying assignment must survive
concrete replay. Counterexamples follow signature order with the first
input varying fastest, independent of the range declaration order.

The separate native verifier parses the raw artifact, decodes the bytes
itself, compares the optional ELF or COFF object, and checks the link
binding. It uses bottom-up expression classes and an independent Boolean
encoding with offsets from each lower bound, low bits first. A report
alone supplies no trusted original requirements. Keep the source and
trusted build when using [linked image replay](scalar-image.md).
The existing v1 and v2 companions represent exhaustive and polynomial
methods only. A module containing even one symbolic claim must use raw
evidence. The observation checker replays selected examples separately.

The two implementations can reach different resource limits. Neither
promotes an incomplete result. Both charge up to 256 module work units
of 65,536 elementary operations, including previously checked claims.
The compiler reserves two terminal IDs within 262,144 decision IDs and
charges decision work, unique-table comparisons and concrete witness replay.
The separate verifier caps its logical key/value index at 16 MiB and
accounts for word-class and Boolean work independently. These limits do
not represent total process memory. A compiler budget error is S324
with reason `spec_budget`. Independent replay exits 2 for insufficient
budget or unsupported input, 1 for a mismatch or invalid artifact, and 0
only on success.

## Reproduce the field probe

~~~sh
python3 -I -B -S tests/scalar_symbolic.py --compiler "$cc" \
  --verifier build/gyeol-verify --seed 52660996161 --report build/sum-probes.json
~~~

The probe checks actual outputs against a separate integer oracle,
including counterexample order, a fourth input, intermediate overflow,
reversed subtraction, controlled refusals and mixed-profile artifacts.
Each run writes a new report. Additional seeds exercise unseen formulas.
