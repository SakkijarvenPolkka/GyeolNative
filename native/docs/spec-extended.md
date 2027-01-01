# Scalar verification in RC2

## Rebuild

From a patched source tree, run these commands in `native/` with an RC1
compiler. Use a new file name for each output. The distributed binary
package has already completed these steps.

```sh
mkdir -p build
/path/to/rc1/gyeol-linux-x64 rebuild -o build/gyeol-linux-x64
cc=./build/gyeol-linux-x64
"$cc" build verify_scalar.gy -o build/gyeol-verify
"$cc" build examples/scalar_expand.gy -o build/sum
./build/sum
"$cc" proof examples/scalar_expand.gy -o build/sum.json
"$cc" object examples/scalar_expand.gy -o build/sum.o
./build/gyeol-verify build/sum.json --object build/sum.o
```

The example returns 40. Its helper and five iterations become a register-only
leaf. The proof covers the 2,000,001 values of its declared input in two
consecutive evaluations, after bounding the degree of both the decoded
machine expression and the reference. Change the helper from addition
to subtraction to check that the compiler reports a counterexample.

## Selecting a proof

Omit `proof` for an exhaustive sweep up to 65,536 tuples and automatic
selection above that threshold. The threshold preserves the familiar
witness order of existing small sweeps. It does not limit the input box.

- [`proof: pieces`](scalar-pieces.md) splits signed boxes to prove min/max expressions with polynomial grids.
- [`proof: symbolic`](scalar-symbolic.md) requests an exact bitvector proof even on small boxes.
- `proof: auto` keeps small sweeps. Above the threshold it tries a polynomial grid, exact bitvector reasoning with
  reduced ordered binary decision diagrams, then a full sweep if affordable.
  A bitvector claim records zero grid points. It checks the entire box, including
  definedness of the reference. A single incorrect point suffices to reject it.
- `proof: poly` requires polynomial operations and safe signed reference
  bounds. Each axis needs the smaller of its width and the maximum degree
  in that axis plus one. The grid product is checked before multiplication.
- `proof: exhaustive` always requires all tuples, including unused axes.
- [`proof: portable`](scalar-portable.md) checks a separate operation
  plan for software arithmetic over the full floating-point domain.
  Use [bundle verification](scalar-portable.md) to check the final
  executable, its linked arithmetic routines and the trusted rebuild.

No mode accepts sampling or an unfinished proof. For explicitly renewable
scalar work, see [adaptive replay](scalar-symbolic.md). Supply
`work: adaptive(N)` before the proof selector and `--work adaptive:N` to
the independent verifier. Each can also use its own default slice size
by omitting the numeric suffix. A fixed numeric allowance remains strict.

Automatic allowances are independent for each export. A unit pays for
65,536 operations. The default unit count is the larger of the catalog
minimum (256) and the decoded schedule cost plus the number of inputs.
A scalar grid or sweep costs `points * (2 + liveNodes)` operations. Symbolic construction is
metered separately, including an abandoned attempt. The compiler reserves
room for a complete sweep when it fits. Difficult expressions can exhaust
the allowance on small domains. Missing capacity is a refusal.

```gy
@spec { range0:0 8388608 work:257 proof:exhaustive result:x0 }
fn pass(v:i64)->i64 { return v; }
```

`work: N` follows the ranges and sets a strict allowance for one export. Positive N must fit the signed work counter after scaling.
The example needs 8,388,609 checks. Its replay needs `--work 257` or more.
The verifier derives its automatic allowance from each decoded export.
An explicit verifier quota covers the whole report. A producer cannot raise it. Large allowances may take considerable CPU and
memory. The checked defaults live in `machine.scalarChecks` in `docs/language.json`.
Run `python3 -IBS bootstrap/catalog.py --write` and rebuild the compiler and
both tools after changing a default. File budgets can also be selected per
invocation with `--max-bytes N`. See [manifest selection](scalar-proof-targets.md) for replay and
object binding.

## Recovering a difficult proof

A word-level pass matches complete operations and their operands. For
checked reference arithmetic it must prove that every intermediate is
defined. If an interval bound is too broad, split a contributing input
axis, then verify both halves. The proof requires coverage of every
sub-box. A failed attempt consumes work. Testing individual inputs can
supply a counterexample but can never establish equivalence.

For example, [scalar_fallback.gy](../examples/scalar_fallback.gy) proves
a product over two complete i64 axes. It also proves
`(2000000000+x)*(2000000000-x)` over all 4,000,000,001 integers from
-2,000,000,000 to 2,000,000,000. The two factors cannot reach their
maximum together. Bisection yields safe signed product bounds. Both
exports request one work unit each.

If the word-level proof is inconclusive, try an exact decision diagram.
The compiler and the verifier use explicit traversal stacks. The compiler
splits hash buckets as the number of unique entries grows.
The compiler and independent checker reserve work for a complete sweep
when affordable. On a failed diagram, discard every partial result before
starting that sweep. The checker retains the original claim's `cases`
and reports its own fallback count in `replayCases`. When no complete
path fits, increase the explicit `work` or `--work` allowance or narrow the
input box. Resource exhaustion is inconclusive. It supplies no proof.

```sh
cc=./build/gyeol-linux-x64
"$cc" proof examples/scalar_recovery.gy -o build/recovery.json
"$cc" object examples/scalar_recovery.gy -o build/recovery.o
./build/gyeol-verify build/recovery.json --object build/recovery.o --work 1
```

## Floating-point arithmetic

On Linux and Windows, use [direct f32 or f64 arguments](../examples/scalar_direct.gy),
[mix all three scalar types](../examples/scalar_mixed.gy) or
[pass the bits as i64](../examples/scalar_float.gy). Ranges always
describe inclusive integer encodings. Direct f32 arguments use 0 through
4,294,967,295. Binary64 uses signed i64. For a real interval spanning both
signs, check the negative and nonnegative encodings separately. A continuous
interval of encodings can include infinities and NaNs between them.

The checker compares every result bit under the [SSE2 rounding and
subnormal rules](scalar-proof-v5.md). Ordinary multiplication followed
by addition rounds twice. [`fma(a,b,c)`](../examples/scalar_fused.gy)
rounds the exact product plus the addend once. Running that leaf requires
an FMA3 processor and an operating system that enables AVX.

In a native leaf, [elementary functions](../examples/scalar_math.gy)
cover `sin`, `cos` and `exp` on [−2, 2] and natural `log` on [0.5, 2].
The proof requires exact
agreement with a finite recurrence rounded at each step. The
[absolute error certificate](../tests/scalar_series_bounds.py) separately
accounts for truncation and rounding. These bounds do not imply correct
rounding of the exact mathematical function.

For native replay, use [manifest v8](scalar-proof-v8.md) for any module
containing a signature with more than six arguments. Otherwise use [manifest v7](scalar-proof-v7.md) for the entire
module when any one export uses multiple types across its parameters and
result. Otherwise use [v6](scalar-proof-v6.md) if any export has a direct
floating signature or any reference contains a fused or elementary
operation. See the [module selection rules](scalar-proof-targets.md).

## Lowering and scope

- The System V leaf accepts registers and [incoming stack slots](scalar-proof-v8.md),
  including on the COFF path behind its Windows adapter. Choose i64,
  f32 or f64 independently for each argument and the result. Declare a
  separate interval for each source argument. See
  [dot3](../examples/scalar_six.gy) and the
  [floating-point ABI](kernel-abi.md#floating-point-scalar-signatures).
- Input-dependent `for` ranges and `while` loops can expand when the
  compiler can bound every path. Range bounds are evaluated once. The
  while condition is evaluated before each iteration. Guard masks
  preserve the state of paths that already exited. Loop bodies may bind,
  update and nest loops. They cannot return early.
- Standalone scalar specs and pure helpers can use guarded
  [direct](../examples/scalar_flow.gy) or [mutual recursion](../examples/scalar_mutual.gy).
  In [a binary64 cycle](../examples/scalar_real_cycle.gy), two functions
  subtract the smallest positive subnormal until a comparison selects
  the base case. A guard can occur anywhere along the cycle. Each
  reachable call to an annotated peer must meet its input ranges.
  Calls in return expressions can use a work queue. Branch and loop
  continuations use paged stacks. General body expressions retain their
  parser limits. Unresolved cycles and exhausted work are refused.
- Compare two operands of the same scalar type. Floating comparisons
  treat both signed zeros as equal. If either operand is NaN, only
  `!=` succeeds. These tests use the floating values even though
  `rangeN` and `xN` refer to their encodings. The
  [comparison tests](../tests/scalar_real_cycle.py) exercise both widths.
- A conditional arm may update only its own locals. Conditional returns
  require a standalone scalar spec without forced polynomial proof.
  The final leaf has no runtime loop or recursive call. It can use
  [checked private spill slots](scalar-proof-v8.md).
  Its arithmetic and declared resource limits are checked after decoding.
- `shl`, `sar` and `shr` correspond to `<<`, `>>` and `>>>` with immediate
  counts 0 through 63. Integer reference add, subtract and multiply
  check signed overflow. Data-dependent shift counts and integer division
  in leaf bodies remain outside this profile.
- The scalar reference, IR and replay graph grow in pages. Expansion has
  separate counters for steps and IR rows. The automatic reserve comes from
  `machine.scalarChecks.expansionUnits` plus one step per body token and
  parameter. An explicit `work: N` assigns N work units to each counter. For a standalone scalar object the decoder follows
  the emitted interval, subject to declared machine limits, the target
  register profile and the object envelope.
  Existing composition rules for packed SIMD and the separate scalar-io
  v1 observation file are unchanged.
