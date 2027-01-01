# Typed scalar leaves and elementary arithmetic

If any export mixes types across its parameters and result, select
[manifest v7](scalar-proof-v7.md) for the module. Otherwise select
[manifest v6](scalar-proof-v6.json) for the entire module when any
scalar export has a direct floating signature or a formula containing one
of the new operators below. Earlier modules keep their [v5 and earlier
selection rules](scalar-proof-v5.md). The independent verifier binds the
declared signature, formula, ranges, object and proof. It reconstructs
the arithmetic from the final bytes and never executes a submitted object.

## Direct floating signatures

```gy
@spec {
    range0: 0 4294967295 range1: 0 4294967295 range2: 0 4294967295
    result: f32fma(x0,x1,x2)
}
fn fused(x:f32,y:f32,z:f32)->f32 {
    return fma(x,y,z);
}
```

A v6 signature accepts one through six parameters and uses the same
type for the parameters and return value. Each range denotes an
inclusive interval of **encodings**. The binary32 interval must be inside
0 through 4294967295. For binary64 the encoding is the signed i64 word.
A numerical interval spanning zero generally takes two encoding intervals.
The [direct example](../examples/scalar_direct.gy) includes both widths.
The [word interface](scalar-proof-v5.md) continues to accept bit casts.

| Type | Signature letter | Leaf entry | Leaf result |
| --- | --- | --- | --- |
| i64 | i | System V integer argument registers | RAX |
| f32 | f | low 32 bits of XMM0 through XMM5 as needed | low 32 bits of XMM0 |
| f64 | r | low 64 bits of XMM0 through XMM5 as needed | low 64 bits of XMM0 |

The internal scalar allocator operates on bit patterns. The leaf
decoder requires all entry transfers in argument order and the result
transfer immediately before RET. Each counts against the resource
limits. The COFF adapter receives its fifth and sixth floating arguments
from the caller's stack. The compiler checks this adapter separately.
Arithmetic replay covers the register leaf. Callers must meet the
declared ranges and the SSE control settings in the v5 profile. The
bare arithmetic report and scalar-io observer keep their prior interfaces.

## Fused multiply-add

| Formula | Body | Result |
| --- | --- | --- |
| `f32fma(a,b,c)` | `fma(x,y,z)` on binary32 | VFMADD231SS |
| `f64fma(a,b,c)` | `fma(x,y,z)` on binary64 | VFMADD231SD |

The arguments in the formula are encodings. Each body intrinsic takes
typed operands of matching precision. A user-defined function of the same
name takes precedence. The intrinsic is available within scalar contracts.
Ordinary multiply followed by add still rounds twice. The explicit fused
operation evaluates the exact product plus the addend and rounds once,
nearest with ties to even. Executing [the example](../examples/scalar_fused.gy)
requires x86 FMA3 and OS support for AVX. There is no CPU dispatch stub
in the verified leaf. The compiler and verifier use integer models, so
they can check this operation without running an FMA instruction.

The first NaN in x, y, z order supplies the quieted payload and sign.
Invalid operations without a NaN operand produce the x86 negative quiet
indefinite NaN. Exact cancellation gives positive zero under nearest-even.
Equal signed zeros retain that sign. Gradual underflow applies to the final
sum. The compiler keeps the product in two limbs. The offline verifier
accumulates aligned base-2^27 digits and independently rounds the result.

## Elementary functions

| Formula names | Body | Real argument domain |
| --- | --- | --- |
| `f32sin`, `f64sin` | `sin(x)` | [-2, 2] radians |
| `f32cos`, `f64cos` | `cos(x)` | [-2, 2] radians |
| `f32exp`, `f64exp` | `exp(x)` | [-2, 2] |
| `f32log`, `f64log` | `log(x)` | [1/2, 2], natural logarithm |

The table covers native x86-64 leaves. For full-domain software math,
[`proof: portable`](scalar-portable.md) checks an operation plan under
separate rules. Its evidence does not establish a native byte range.

Each native formula denotes the rounded recurrence below. The compiler emits
ordinary add, subtract, multiply and divide operations with no external
calls. The reference includes an input-domain check. Every exported
claim must establish that check on all inputs, including inner function
arguments in nested formulas. An inconclusive interval bound can require
subdivision or a complete sweep. A concrete out-of-domain argument gives
`spec_domain`. The numerical guarantees here apply to calls within the
stated domains. The body expansion does no run-time argument reduction.
For a proof of a transcendental approximation use its matching reference
operator. The profile does not guarantee correctly rounded libm results.

Let p equal 24 or 53 according to the format. Round **every arithmetic
operation** to that format. Integer control calculations below are
exact. Start with k = 0 and B = 8 times 2^p. While B exceeds one, advance
k by one and replace B by ceil(2B/k). For log advance k by two and use
ceil(B/9) instead. Set n = k-1.

* For exp start y = 1. While n is positive replace y by 1 + ((x y)/n),
  then decrease n by one.
* For sin and cos reduce n to the nearest lower or equal odd and even
  degree respectively. Set q = x x and y = 1. While n is at least two
  replace y by 1 - ((q y)/(n(n-1))), then decrease n by two. The
  denominator is an exactly representable integer. Return x y for sin
  and y for cos.
* For log set z = (x-1)/(x+1), q = z z and y = 1/n. While n exceeds
  one decrease n by two, then replace y by (1/n) + (q y). Return (z+z) y.

The initial Taylor remainder for exp, sin and cos is at most 8·2^k/k!
on the stated interval. For log, |z| is at most 1/3 and the omitted
tail is bounded by the geometric series starting at degree n+2.
[The rational bound calculation](../tests/scalar_series_bounds.py)
propagates these errors and all roundoff terms. Each operation adds
at most 2^-p times the unrounded magnitude plus half the smallest
positive subnormal. The following uniform absolute bounds include
roundoff and truncation for one invocation on an exactly represented input.

| Function | binary32 degree | absolute bound | binary64 degree | absolute bound |
| --- | ---: | ---: | ---: | ---: |
| sin | 15 | 16 / 2²⁴ | 23 | 16 / 2⁵³ |
| cos | 14 | 19 / 2²⁴ | 24 | 19 / 2⁵³ |
| exp | 15 | 53 / 2²⁴ | 24 | 52 / 2⁵³ |
| log | 17 | 7 / 2²⁴ | 35 | 7 / 2⁵³ |

The checker proves bitwise equality to the specified sequence. The error
analysis is a separate mathematical bound for that sequence. Neither
sampled values nor a tolerance enter a successful bitwise proof.

## Reproduce

In the native directory with a rebuilt compiler and verifier, use a new
output directory for each emission.

```sh
python3 -IBS bootstrap/scalar_proof.py emit --dev examples/scalar_math.gy \
  --compiler build/gyeol-linux-x64 --target linux-x64 -o build/elementary
(cd build/elementary && ../gyeol-verify proof.json --object object.bin --manifest manifest.json)
python3 -IBS tests/scalar_series_bounds.py
python3 -IBS tests/scalar_math.py
python3 -IBS tests/scalar_direct.py
python3 -IBS tests/scalar_typed_manifest.py
python3 -IBS tests/scalar_mutual.py
```
