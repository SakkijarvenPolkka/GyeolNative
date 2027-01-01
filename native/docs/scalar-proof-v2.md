# Scalar proof manifest v2

Apply the [module selection rules](scalar-proof-targets.md) first to
check for typed signatures and floating operations. Among integer claims,
check [v4](scalar-proof-v4.md) for five or six inputs, reference shifts
and extended formulas. Then check [v3](scalar-proof-v3.md) for bitvector
proofs, four-input polynomials and larger concrete runs. Among the remaining modules,
use version 2 of `gyeol.scalar-proof` exactly when at least one export has four
inputs. Use [v1](scalar-proof-v1.md) when every
export has one to three inputs. This choice applies to the complete module.
For example, a two-input polynomial and a four-input exhaustive claim share
one v2 manifest. Tools reject either version if the raw file requires the
other. Older checkers reject v2. Keep all exports and input ranges intact.

The [v2 schema](scalar-proof-v2.json) is self-contained. Follow the v1 rules
for JSON spelling, file digests, ordering, complete artifact binding and
arithmetic, with these changes.

* A standalone exhaustive scalar function may declare four inclusive signed
  i64 ranges. Each index `argument` is its position, from 0 through 3.
  Its formula may use `x3` for the fourth input. The product of all four
  widths is `cases`, from 1 through 65,536. Argument 0 varies fastest.
* In v2 a polynomial has at most three inputs. Only polynomial claims have
  a `grid`. Additional machine contracts remain outside this checker.
* The object and raw report retain their formats. The link prefix remains
  `gyeol_v1_`. For a four-input function the ABI marker is followed by five
  letters `i`, one result and four parameters. This symbol version and the
  companion version are independent.

## Check the grid example

Run from the native directory with the updated compiler and a fresh output
directory. Substitute the Windows executable names when running on Windows.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" dev check examples/pop_delay.gy --json
"$cc" dev build examples/pop_delay.gy -o build/delay
./build/delay 0 0 6 6
"$cc" dev build verify_scalar.gy -o build/gyeol-verify
python3 -I -B -S bootstrap/scalar_proof.py emit --dev examples/pop_delay.gy --compiler "$cc" --target linux-x64 -o build/delay-proof
d=build/delay-proof
python3 -I -B -S bootstrap/scalar_proof.py check "$d/manifest.json" --proof "$d/proof.json" --object "$d/object.bin" --checker build/gyeol-verify
~~~

The program prints 480. The compiler covers 2,401 tuples. The optional
manifest tool reports `independentReplay=false` on emission and
`independentReplay=true` after the native checker verifies the files.
Changing the multiplier in the body from 40 to 41 produces `S324` on
`[1,0,0,0]` with expected result 40 and actual result 41.
