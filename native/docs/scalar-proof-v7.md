# Mixed scalar signatures

The [v7 manifest](scalar-proof-v7.json) applies to an entire hosted
module if every export has at most six inputs and at least one uses
two or more distinct scalar types
across its arguments and result. Check [v8](scalar-proof-v8.md) first. A module with only homogeneous signatures
keeps [the previous selection rules](scalar-proof-v6.md). For example,
an integer identity and a binary32 identity together still select v6.

```gy
@spec {
    range0: 0 4294967295
    range1: 0 4294967295
    result: f32add(x0,x1)
}
fn combine(n:i64,z:f32)->f32 {
    return f32_from_bits(n)+z;
}
```

Each argument and the result can independently be `i64`, `f32` or `f64`.
The [example](../examples/scalar_mixed.gy) mixes all three. Argument
indices in formulas and ranges follow declaration order. A binary32
argument's interval contains unsigned encodings from 0 through 4294967295.
Binary64 arguments use signed 64-bit encodings. An integer interval stays
signed even when the result is binary32. Bit casts preserve signed zero
and NaN payloads. Use `f32_from_bits` or `f64_from_bits` for encodings
and `f32_bits` or `f64_bits` to obtain the word. Cross-type arithmetic
still requires explicit conversions.

## Binding and calling convention

The `gyeol_v1_` link prefix is followed by `s` for System V or `w` for
Microsoft x64. The next letter identifies the result, then one letter per
parameter follows in declaration order. The type letters are `i` for
`i64`, `f` for `f32` and `r` for `f64`. The ELF symbol for `combine`
therefore begins with `gyeol_v1_sfif_`. The two binding words and exported
name follow as in v6. The verifier checks the complete signature, argument
count, ranges, formula and leaf bytes against the claim.

The System V leaf assigns integer parameters to RDI, RSI, RDX, RCX, R8
and R9 in order. Floating parameters independently occupy XMM registers
starting at XMM0. At entry the leaf copies their low lanes into the
remaining integer registers in order with MOVD or MOVQ. A floating result
moves from RAX to XMM0 immediately before RET. For MOVD the decoder
checks that the producer has already cleared the high 32 bits. This
prevents truncation from hiding a wrong result. Integer results use RAX.

Microsoft x64 callers use positional registers for the first four
arguments and stack slots thereafter. The compiler checks the COFF
adapter that maps these positions into the two System V register banks.
Offline arithmetic replay covers the leaf. The v6 floating environment,
arithmetic definitions and domain requirements continue to apply.

## Reproduce

Run in the native directory with a rebuilt compiler and verifier.

```sh
python3 -IBS bootstrap/scalar_proof.py emit --dev examples/scalar_mixed.gy \
  --compiler build/gyeol-linux-x64 --target linux-x64 -o build/mixed
(cd build/mixed && ../gyeol-verify proof.json --object object.bin --manifest manifest.json)
python3 -IBS tests/scalar_mixed.py
```

On Linux x86-64 add `--gcc` to the test for native C calls through
both ABIs. This check requires GCC and objcopy.
