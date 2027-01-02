# Comparing integer inputs and results

Build [gyeol-recheck](../recheck_scalar.gy) from the native directory.
The reference statement comes from a trusted source independent of the
program producing observations. See the [runnable example](../README.md#recheck-a-table-of-observed-integers).

| Question | Input | Result |
| --- | --- | --- |
| Did these rows match the reference? | `gyeol-recheck STATEMENT.json OBSERVATIONS.jsonl` | `scope="scalar-io"` |
| Do the arithmetic claims match the exported code? | `gyeol-verify PROOF.json --object FILE --manifest MANIFEST.json` | `scope="scalar-arithmetic"` |
| Did the compiler check the standalone formulas? | `gyeol dev proof FILE.gy -o REPORT.json --target bare-x64` | `scope="standalone-i64"` |

The [object proof](scalar-proof-targets.md) can also be replayed with
inline evidence alone. A [standalone report](bare-scalar.md) has no object
ABI. It supplies no observations for the row checker. Keep the two checker
commands separate even when their formulas have the same name.

Use `gyeol-recheck capabilities --json` to see the accepted schema version
and current resource defaults. In scalar-io v1 the number of input ranges
or the width of the first listed tuple determines the input count.
The checker enforces that width on every row, including unused inputs.

## One command for three checks

The optional development tools include [bootstrap/scalar.py](../bootstrap/scalar.py).
It selects a native program and prints one JSON reply. It never evaluates
the formula itself. The compiler and both checkers still run directly
without Python. Use the native commands in the table above if you only
have the platform archive.

From `native/`, build the two checkers with the matching compiler. Use
fresh output names. On Linux, the following sequence checks all three
kinds of input. Redirect the observation program to a new file.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" dev build verify_scalar.gy -o build/gyeol-verify
"$cc" dev build recheck_scalar.gy -o build/gyeol-recheck
"$cc" dev proof examples/pop_delay.gy -o build/delay.json --target linux-x64
"$cc" dev object examples/pop_delay.gy -o build/delay.o --target linux-x64
"$cc" dev build examples/scalar_io.gy -o build/gap
./build/gap > build/observed.jsonl

python3 -I -B -S bootstrap/scalar.py --help
python3 -I -B -S bootstrap/scalar.py source --dev examples/pixel_offset.gy --target bare-x64
python3 -I -B -S bootstrap/scalar.py verify build/delay.json --object build/delay.o
python3 -I -B -S bootstrap/scalar.py recheck examples/scalar_io.json build/observed.jsonl
~~~

| Mode | JSON `scope` | Successful example |
| --- | --- | --- |
| `source` | `scalar-source` | The compiler checked all 65,536 pixel offsets. The driver discards the temporary report and sets `independentReplay` to false. |
| `verify` | `scalar-arithmetic` | The native proof checker replayed 2,401 combinations and compared the supplied object. |
| `recheck` | `scalar-io` | The native row checker matched 165 ordered observations. This does not identify the program that produced them. |

`source` uses the compiler's export default `linux-x64`. It also accepts
`windows-x64` and `bare-x64`. It handles standalone arithmetic claims.
Use the compiler's `proof` command directly to save an artifact. Neither
checker accepts the bare report. Run a subcommand with `--help` for its
options. Set `--compiler PATH` on `source` or `--checker PATH` on the
other modes to use a trusted executable outside the default `build/`
directory. The runner never searches PATH for a substitute. All checker
input names are passed through as relative paths.

With `verify`, a raw report is sufficient to replay its inline evidence.
`--object FILE` additionally compares the object. `--manifest FILE`
requires `--object` and compares the companion as well. Inspect
`objectCompared` and `manifestCompared` for the actual coverage.
A missing or mismatched file cannot fall back to a weaker check.

Exit code 0 means `ok=true` in the reported scope. Code 1 reports a
mismatch or invalid data. Code 2 reports a usage, file, tool, budget or
unsupported profile error. For example, an absent object gives
`{"ok":false,"reason":"io_error","code":"R019","scope":"scalar-arithmetic"}`.
Direct native tools keep their existing file diagnostics on stderr.
In a JSON error read `reason` and, for source errors, the compiler's
`diagnostic`. Counterexamples preserve integer values in decimal. Use
a JSON reader with exact integers for values above 2⁵³ and below −2⁵³.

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

Each line contains one JSON array with one or more signed decimal i64
inputs followed by a signed decimal result. Use ASCII, LF or CRLF and an
optional last newline. The checker rejects missing, repeated, reordered
or extra rows. File paths must be relative to the working directory.

## Formula and limits

Use an ASCII symbol starting with a letter. Continue with letters, digits
or underscores. The prefix `gyeol_` and consecutive underscores are
reserved. Write `result` as a prefix expression without spaces. Use
positional arguments `x0`, `x1`, … with canonical decimal indices, decimal or hexadecimal integer
literals and the binary operators `add sub mul div mod min max band bor bxor`.
The checker parses nested operators with an explicit stack sized by the formula.
Every intermediate must fit signed i64. Quotients truncate toward zero.
Division and remainder require a nonzero divisor. For the smallest i64
and divisor −1 the quotient overflows and the remainder is zero.

The caller can set `--work N` and `--max-bytes N` after the file names
on either `gyeol-recheck` or `bootstrap/scalar.py recheck`. Use positive
decimal integers. The default number of units is the larger of 256 and the cost
per row. Each unit pays for 65,536 operations.
Each row costs one operation per input, one per formula term (literal,
argument or operator) and one for comparing the result. For example,
`x0` with one input costs three operations per row, so `--work 4`
allows 87,381 rows. The checker refuses a schedule that cannot fit before
reading the observations. It never checks a prefix as a substitute.

The statement defaults to 4 MiB and observations to 8 MiB.
`--max-bytes N` replaces both limits with N bytes per file. Each file is
read before its length is checked. The JSON reader allows eight nested
containers. The reference formula is a string, so expression depth does
not add JSON containers.

Success exits with code 0. Data and arithmetic errors exit with 1.
Unsupported profiles, budget refusals and usage errors exit with 2.
Reported row numbers and byte offsets start at zero. File access errors
use the normal runtime diagnostics.

Each verifier builds from a single file without the other. They share
the signed reference semantics while reading different input formats.
The [comparison test](../tests/scalar_io_interop.py) exercises both
programs and rejects mismatched inputs. A match alone establishes
neither who produced the data nor which program ran.
