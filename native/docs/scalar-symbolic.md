# Exact scalar arithmetic in RC2

A standalone `@spec` on an ordinary i64 leaf may ask for a bounded
symbolic proof. Each input needs one inclusive signed range. The signature determines the axis count.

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
"$cc" dev build verify_scalar.gy -o build/gyeol-verify
"$cc" dev check sum.gy --json
"$cc" dev proof sum.gy -o build/sum.json
"$cc" dev object sum.gy -o build/sum.o
"$cc" dev build sum.gy -o build/sum
./build/sum
./build/gyeol-verify build/sum.json --object build/sum.o
~~~

## Choosing a method

* Omit the selector or use `proof: auto` to sweep small boxes. Beyond the catalog threshold the planner first tries a polynomial grid, then bitvector reasoning, reserving work for a complete sweep when affordable.
* Use `proof: exhaustive` to require full enumeration within the available work.
* Use `proof: poly` to request a complete polynomial grid, with one degree per input axis. An unsupported operator rejects the request.
* Use `proof: symbolic` for an exact bitvector proof. This profile reports zero concrete cases on success. Failure to finish is inconclusive.
* Use [pieces](scalar-pieces.md) for explicitly partitioned min/max polynomials.
* [Extended scalar contracts](spec-extended.md) describe supported bounded loops, recursion and floating operations. Each proof method accepts only its supported operators.

## What gets checked

The compiler reconstructs a word expression from the final decoded
instructions. Structurally equal expressions with safe signed intervals
can discharge directly. Other cases build reduced ordered binary decision
diagrams over the admitted signed input ranges. Any reference overflow
or unequal result sets a violation. A satisfying assignment must survive
concrete replay. Decision diagrams choose a counterexample in signature order with the first input varying fastest. A concrete counterexample on a large domain may also be found before diagram construction.

The separate native verifier parses the raw artifact, decodes the bytes
itself, compares the optional ELF or COFF object, and checks the link
binding. It uses bottom-up expression classes and an independent Boolean
encoding with offsets from each lower bound, low bits first. A report
alone supplies no trusted original requirements. Keep the source and
trusted build when using [linked image replay](scalar-image.md).
Consult [the manifest selector](scalar-proof-targets.md) before projecting a companion. The two implementations can reach different resource limits. Each requires a complete decision. The catalog defines the automatic sweep threshold, the work unit size and default allowances. Compiler declarations can request a local `work: N`. The verifier has independent `--work N` and `--max-bytes N` arguments. These settings do not measure total process memory. A compiler budget error is S324 with reason `spec_budget`. Independent replay exits 2 for insufficient budget or unsupported input, 1 for a mismatch or invalid artifact, and 0 only on success.

## Reproduce the field probe

~~~sh
python3 -I -B -S tests/scalar_symbolic.py --compiler "$cc" \
  --verifier build/gyeol-verify --seed 52660996161 --report build/sum-probes.json
~~~

The probe checks actual outputs against a separate integer oracle,
including counterexample order, a fourth input, intermediate overflow,
reversed subtraction, controlled refusals and mixed-profile artifacts.
Each run writes a new report. Additional seeds exercise unseen formulas.
