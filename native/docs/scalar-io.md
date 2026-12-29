# Comparing integer inputs and results

Build [gyeol-recheck](../recheck_scalar.gy) from the native directory.
The reference statement comes from a trusted source independent of the
program producing observations. See the [runnable example](../README.md#recheck-a-table-of-observed-integers).

| Question | Input | Result |
| --- | --- | --- |
| Did these rows match the reference? | `gyeol-recheck STATEMENT.json OBSERVATIONS.jsonl` | `scope="scalar-io"` |
| Do the arithmetic claims match the exported code? | `gyeol-verify PROOF.json --object FILE --manifest MANIFEST.json` | `scope="scalar-arithmetic"` |
| Did the compiler check the standalone formulas? | `gyeol proof FILE.gy -o REPORT.json --target bare-x64` | `scope="standalone-i64"` |

The [object proof](scalar-proof-targets.md) can also be replayed with
inline evidence alone. A [standalone report](bare-scalar.md) has no object
ABI. It supplies no observations for the row checker. Keep the two checker
commands separate even when their formulas have the same name.

Use `gyeol-recheck capabilities --json` to see the accepted schema version
and limits. The scalar-io v1 format supports one to three signed inputs.
Four-input hosted proofs belong to the [proof checker](scalar-proof-v2.md).

## Coverage

Use exactly seven fields in an ASCII JSON object with unique keys. The [example](../examples/scalar_io.json) covers
all 165 pairs in the Cartesian product of the two inclusive ranges.
With `"coverage":"exhaustive"`, number `inputRanges` in argument order
starting at zero. Advance argument zero fastest. Include all values of
unused arguments. Set `cases` to the full product.

To check a list, replace `inputRanges` with `inputs` and set `coverage` to
`listed`. Supply distinct tuples of the same width. For example, save
the following two files as `points.json` and `points.jsonl`.

~~~json
{"schema":"gyeol.scalar-io","version":1,"symbol":"twice","coverage":"listed","inputs":[[3],[-1]],"result":"mul(x0,2)","cases":2}
~~~

~~~text
[3,6]
[-1,-2]
~~~

Run `./build/gyeol-recheck points.json points.jsonl`. Success covers just
these two rows. Change the final result to `-3` to see a `spec_mismatch`
with `recordIndex=1`, expected `-2` and actual `-3`.

Each line contains one JSON array with one to three signed decimal i64
inputs followed by a signed decimal result. Use ASCII, LF or CRLF and an
optional last newline. The checker rejects missing, repeated, reordered
or extra rows. File paths must be relative to the working directory.

## Formula and limits

Use an ASCII symbol starting with a letter. Continue with letters, digits
or underscores. The prefix `gyeol_` and consecutive underscores are
reserved. Write `result` as a prefix expression without spaces. Use
positional arguments `x0` through `x2`, decimal or hexadecimal integer
literals and the binary operators `add sub mul div mod min max band bor bxor`.
The formula may contain at most 32 terms with a nesting depth of 12.
Every intermediate must fit signed i64. Quotients truncate toward zero.
Division and remainder require a nonzero divisor. For the smallest i64
and divisor −1 the quotient overflows and the remainder is zero.

The input statement permits at most 4 MiB, 32,768 JSON values and eight
nested containers. Up to 65,536 cases are allowed. The JSON value limit
can reduce the number of listed tuples. The observations file may use up
to 8 MiB. Each file is read before its length is checked.

Success exits with code 0. Data and arithmetic errors exit with 1.
Unsupported profiles, budget refusals and usage errors exit with 2.
Reported row numbers and byte offsets start at zero. File access errors
use the normal runtime diagnostics.

Each verifier builds from a single file without the other. They share
the signed reference semantics while reading different input formats.
The [comparison test](../tests/scalar_io_interop.py) exercises both
programs and rejects mismatched inputs. A match alone establishes
neither who produced the data nor which program ran.
