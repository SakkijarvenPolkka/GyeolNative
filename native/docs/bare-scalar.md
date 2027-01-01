# Checking standalone scalar arithmetic for bare-x64

The compiler accepts a module of independent scalar formulas. Run from
`native/` and choose a fresh report name.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" dev check examples/bare_scalar.gy --json --target bare-x64
"$cc" dev check --export examples/bare_scalar.gy --json --target bare-x64
"$cc" dev proof examples/bare_scalar.gy -o build/scale.json --target bare-x64
~~~

On Windows, run the same checks from the extracted `native` directory.
Use a fresh file name for each report.

~~~powershell
.\build\gyeol.exe dev check examples\bare_scalar.gy --json --target bare-x64
.\build\gyeol.exe dev check --export examples\bare_scalar.gy --json --target bare-x64
.\build\gyeol.exe dev proof examples\bare_scalar.gy -o build\scale.json --target bare-x64
~~~

In this example, the 16 input values and 5 possible biases give 80 pairs.

~~~gy
@spec {range0:-8 7 range1:-2 2 result:add(mul(x0,3),x1)}
fn scaleBias(x:i64,y:i64)->i64 {
    let scaled = x*3;
    return scaled+y;
}
~~~

Changing the multiplier in the body to 4 gives S324. At `[-8,-2]` the
formula gives -26 and the implementation gives -34. A source span describes
the operation associated with the result. It can point at the addition even
when the multiplier caused the discrepancy.

<a id="four-inputs-at-the-limit"></a>

## Four inputs at the automatic selection threshold

The [pixel offset function](../examples/pixel_offset.gy) computes the
first byte of a pixel in a 32 × 32 surface. Each row occupies 32 to 47
pixels including padding. Each pixel occupies one to four bytes. The
body multiplies the row index by the byte stride. The reference counts
pixels from the start of the surface and then converts that count to bytes.

~~~sh
"$cc" dev check --export examples/pixel_offset.gy --json --target bare-x64
"$cc" dev proof examples/pixel_offset.gy -o build/pixels.json --target bare-x64
~~~

The default sweep checks 32 × 32 × 16 × 4 = 65,536 tuples. Raising the
largest stride to 48 expands the domain to 69,632 tuples and selects a
polynomial proof with a 2 × 2 × 2 × 2 grid. Adding
`work: 1 proof: exhaustive` before `result` in that larger example demands
a complete sweep and produces `S324 spec_budget` because the allowance
cannot cover every tuple.
Adding one to the returned offset gives the counterexample `[0,0,32,1]`.
The [CLI regression](../tests/scalar_cli.py) runs a hosted program over
all tuples, checks the resulting offsets independently, and compares
the bare arithmetic bytes with the Linux export. It does not run hardware.

## Arithmetic profiles

Each function starts with a single `@spec`. Give every argument a signed
inclusive range and refer to each declared position `xN` in `result`.
Use one or more explicit `i64` arguments and an `i64` result. After the
first six integer registers, the leaf reads the remaining arguments in
declaration order from eight-byte slots starting at RSP + 8. Existing
portable name rules apply. A plain check recognizes this mode from the
first function. All functions must qualify. The input ranges are
mathematical preconditions.

Use `let`, local `var` updates and [bounded `for`, `while` and guarded
direct recursion](../examples/scalar_flow.gy). [Mutual recursion](../examples/scalar_mutual.gy)
is also supported between annotated i64 functions. Every call must stay
in the callee's declared ranges. The compiler must expand all iterations
and calls over the domain. The standalone module cannot include ordinary
helper functions.

The supported [integer expressions](kernel-abi.md#ordinary-integer-expressions) include
signed extrema and bit operations. Integer formula operators are `add`, `sub`,
`mul`, `band`, `bor`, `bxor`, `min`, `max`, `shl`, `sar`, `shr`, `div` and `mod`.
Shifts operate on 64-bit words with a literal count from 0 through 63.
Integer division and remainder are available only in the reference. A zero
integer divisor or signed overflow in the reference invalidates the claim.

[Scalar SSE arithmetic](../examples/scalar_float.gy) supports `+`, `-`,
`*` and `/` on f32 or f64 values carried as i64 bit patterns. The same
bit casts allow [fused and elementary operations](spec-extended.md#floating-point-arithmetic).
Executing fused multiply-add requires FMA3 and enabled AVX state.
The bare report retains its i64 signature. Direct f32 and f64 signatures
require a hosted target. To check the loop, mutual recursion or bit-pattern
examples for bare-x64, omit `main` from a copy so that only the annotated
functions remain.

Conditional and early returns use signed comparisons. For example,
this distance covers all 65,536 signed byte pairs.

~~~gy
@spec {range0:-128 127 range1:-128 127 result:sub(max(x0,x1),min(x0,x1))}
fn distance(a:i64,b:i64)->i64 {
    if a < b { return b-a; }
    return a-b;
}
~~~

By default the compiler sweeps up to 65,536 tuples and uses
[automatic selection](kernel-abi.md#automatic-scalar-proofs) for larger
domains. Use `proof:auto` to try it at any size or `proof:exhaustive` to
require a full sweep. Use `proof:poly` to require a polynomial proof for
integer addition, subtraction and multiplication with safe reference bounds.
The signature determines the input count. Put `work: N` after the ranges and
before the proof mode to give one function its own allowance in units of
65,536 elementary operations.

The `spec.cases` field counts tuples for exhaustive verification, grid
points for a polynomial and zero for a symbolic bitvector proof. Only
polynomials carry `spec.grid`. The bare report is still compiler-only.

## What the report covers

The JSON format is `gyeol-bare-arithmetic-v1`. Its target is `bare-x64`,
its basis is `checked-symbol` and `image` is false. The compiler
constructs and checks the same internal x86-64 arithmetic symbols used
for System V scalar proofs. Only after every symbol passes does this
writer copy the mathematical results and exact checked bytes.

Each row in `exports` has the symbol name, `hex`, `inputRanges`, method
in `arithmetic`, and `spec` with the formula, domain, case count and
`decoded-x86-64` evidence. Preserve all signed 64-bit integers when reading
the JSON. `performance` is always `unmeasured`. The report supplies no
object, runtime range checks or assurance about a compiled device image.
Neither `gyeol-verify` nor `gyeol-recheck` accepts a bare report.
To replay hosted code, request a [hosted proof](scalar-proof-targets.md)
for the same functions. The [manifest selection rules](scalar-proof-targets.md)
apply to hosted objects only.

S324 covers mismatches, invalid domains and unavailable proofs.
S350 rejects unsupported body operators,
including conditional polynomial bodies. S353 and S357 identify invalid
ranges and formulas. A mixed module is ineligible. For this source profile,
`build`, `object` and `header` reject with S362. No partial report is
published on failure. Diagnostic source spans are half-open UTF-8 byte
intervals. A diagnostic's `objectOffset` refers to the internal staging
object when present.
