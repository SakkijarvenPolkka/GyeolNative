# No More Hardcoding — physical leaf limits

This private candidate adds three optional fields to a hosted
`@machine_contract`. Declare the existing `target: x86_64` and
`max_bytes` alongside them. A field omitted in source is absent from
the physical declaration. Zero and false are explicit values. Duplicate
fields, negative limits, implicit coercions and unknown fields are errors.

~~~gy
@spec { range0: -10000 10000 proof: symbolic result: max(0,x0) }
@machine_contract {
    target: x86_64 max_bytes: 128
    max_literals: 1 max_rodata_bytes: 0 branchless: true
}
fn nonnegative(x:i64)->i64 { return max(x,0); }
fn main()->i64 { return nonnegative(-8); }
~~~

## Scope and enforcement

* `max_literals` counts decoded integer immediate materializations in
  the final ordinary scalar register leaf. A MOV with a literal counts once,
  including zero or a repeat of an earlier value. Moving a register, choosing
  with CMOV, the identity of a register, an addressing displacement and
  arithmetic without an immediate contribute nothing. The compiler reports
  S324 with reason `max_literals` at the declaration and the first excess
  instruction, along with the full count and allowance.
* `max_rodata_bytes` bounds the total length of the union of referenced
  read-only byte intervals in the same leaf. The current register-only
  profile admits no data addresses. Its set is provably empty after full
  decoding and checking the relocation boundary. An unrecognized memory
  operand, unresolved reference or missing range can never certify zero.
  A nonzero limit does not enable loads or table lookup. Programs outside
  the contracted profile may still use constant data.
* `branchless: true` requires zero control transfers inside the leaf,
  excluding its mandatory terminal return. CMP and CMOV are allowed.
  A source-level conditional may therefore meet this requirement. False
  adds no restriction and never overrides `max_branches` or the existing
  decoder profile. The compiler can also enforce this flag on an existing
  checked buffer loop, counting the decoded branch instructions before
  loop normalization. A violation reports S324 with reason `branchless`
  and the count. The independent arithmetic verifier does not accept
  buffered kernels.

The byte interval excludes host adapters, wrappers and callers. A computed
constant, CMOV-based choice or algorithmically generated table can still
encode special cases. These properties do not establish generality,
constant time, source intent or whole-program correctness.

## Evidence

The source mask reserves bit 9 for standalone scalar specifications.
Bits 10, 11 and 12 mark max_literals, max_rodata_bytes and branchless.
New fields participate in declaration binding and are measured after
decoding, including incremental compilation. Only modules opting into the
new fields get extra raw proof metadata. Legacy fields and artifacts
retain their previous representations.

The independent native path is limited to scalar arithmetic with at least
one new field, the target and maximum byte count, and optionally a maximum
instruction count or maximum branch count. It requires the actual object
for this extended profile. It checks the declared mask, values, decoded
resources, byte interval and binding. Image mode additionally compares
the trusted rebuilt program, symbols, mapped interval and arithmetic code.
A trusted inspection of an extended profile includes the signed i64
declaration binding in decimal string form as declarationWord. The verifier
recomputes this word from the parsed declaration and compares it with
both the object's link symbol and the map. A declaration change can leave
executable bytes identical. The word is a consistency check, not a digital
signature. Keep the matching map from the trusted fresh build.

The physical profile is opt-in even with an explicit zero limit or false.
An extended ordinary arithmetic leaf may use the same signed conditional
selects as standalone exhaustive, piecewise and symbolic claims. Explicit polynomial
mode and legacy mixed declarations keep their existing restrictions.

Other mixed contracts, machine-only arithmetic claims and v1/v2 companion
projections of these new fields remain unsupported. The accepted format
cannot authenticate the original source. Keep trusted inputs and exact
build provenance.

## Reading the evidence

For an extended scalar, inspect --symbols reports immediateLoads and
rodataBytes together alongside branches and the declaration word.
The [operand check](decoded-evidence.md) establishes the complete set of
read operands first. A scalar receipt covers that leaf alone. An unrelated
table or a branch in the caller remains legal. A bound on literal count
cannot detect an incorrect result and a correct formula cannot waive the
bound. Keep both requirements when both matter.

## Reproduce

Build the verifier independently from the same checkout. From native/
pass a writable new report path. Use the Windows compiler and .exe suffix
on a Windows host. Both object formats run in a single invocation.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" build verify_scalar.gy -o build/gyeol-verify
python3 -I -B -S tests/leaf_resources.py --compiler "$cc" --verifier build/gyeol-verify --seed 91863242431 --report build/resource-replay.json
python3 -I -B -S tests/decoded_evidence.py --compiler "$cc" --verifier build/gyeol-verify --seed 917451187 --report build/decoded-evidence.json
~~~

This probe records each positive and negative CLI outcome separately.
For an independent image check produce the map with inspect --symbols
on the same trusted source and compiler as the fresh reference. The
arithmetic verifier requires known objects. It does not run the images.
