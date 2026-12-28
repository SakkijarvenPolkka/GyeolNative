# Checking standalone integer arithmetic for bare-x64

Preview 41 uses the signed scalar arithmetic introduced in Preview 40.
It accepts a module of independent signed integer formulas. Run from
`native/` and choose a fresh report name.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" check examples/bare_scalar.gy --json --target bare-x64
"$cc" check --export examples/bare_scalar.gy --json --target bare-x64
"$cc" proof examples/bare_scalar.gy -o build/scale.json --target bare-x64
~~~

On Windows, run the same checks from the extracted `native` directory.
Use a fresh file name for each report.

~~~powershell
.\build\gyeol.exe check examples\bare_scalar.gy --json --target bare-x64
.\build\gyeol.exe check --export examples\bare_scalar.gy --json --target bare-x64
.\build\gyeol.exe proof examples\bare_scalar.gy -o build\scale.json --target bare-x64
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

## P40 arithmetic

Each function starts with a single `@spec`. Give every argument a signed
inclusive range and use `x0`, `x1` and `x2` by position in `result`.
Use one to three explicit `i64` arguments and an `i64` result. Existing
portable name rules apply. A plain check recognizes this mode from the
first function. All functions must qualify. The input ranges are
mathematical preconditions.

Use immutable `let`, addition, subtraction, multiplication, bitwise AND,
OR and XOR, unary minus, complement, signed `min` and `max`. Formula
operators are `add`, `sub`, `mul`, `band`, `bor`, `bxor`, `min`, `max`,
`div` and `mod`. Division and remainder are available only in the reference.
Reference arithmetic must stay within signed i64. A zero divisor or
overflow invalidates the claim.

Exhaustive checking covers up to 65,536 tuples per function. The P40 scalar
language permits signed comparisons and conditional or early returns in
this mode. For example, this distance covers all 65,536 signed byte pairs.

~~~gy
@spec {range0:-128 127 range1:-128 127 result:sub(max(x0,x1),min(x0,x1))}
fn distance(a:i64,b:i64)->i64 {
    if a < b { return b-a; }
    return a-b;
}
~~~

For larger boxes, an explicit `proof:poly` before `result` selects the
existing straight-line polynomial checker for addition, subtraction and
multiplication. Its signed interval proof and 65,536-point grid limit
still apply. `spec.cases` counts tuples for exhaustive verification and
grid points for a polynomial. A polynomial report also contains `spec.grid`.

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
It is separate from the [hosted scalar proof manifest](scalar-proof-v1.md),
which requires a matching object. No independent replay is implied.

Existing P40 arithmetic diagnostics apply. S324 covers mismatches, invalid
domains and unavailable proofs. S350 rejects unsupported body operators,
including conditional polynomial bodies. S353 and S357 identify invalid
ranges and formulas. A mixed module is ineligible. For this source profile,
`build`, `object` and `header` reject with S362. No partial report is
published on failure. Diagnostic source spans are half-open UTF-8 byte
intervals. A diagnostic's `objectOffset` refers to the internal staging
object when present.
