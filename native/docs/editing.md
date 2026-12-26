# Editing a checked program

## Native commands

Run from the native source tree on Linux. In PowerShell replace the compiler
path with `.\build\gyeol.exe`. Quote selectors beginning with @.

~~~sh
./build/gyeol-linux-x64 inspect examples/checkout.gy examples/prices.gy --symbols
./build/gyeol-linux-x64 query examples/checkout.gy examples/prices.gy --function '@prices.net'
./build/gyeol-linux-x64 extract examples/checkout.gy examples/prices.gy --function prices.net
~~~

The compiler checks every explicitly supplied source. An invalid project
returns its diagnostic instead of a partial symbol table. A selector is an
exact stable ID, an entry-namespace function name, or a qualified name.
S509 means no match. Renaming or moving a function preserves its ID when
its declaration retains the same attribute.

* `inspect` reports effective types, struct payload byte offsets, physical
  source intervals and resolved user call sites. The entry index is zero.
  Calls refer to function indices in this result only. An inlined source
  call remains a dependency. Intrinsics do not become user functions.
* `machine.body` covers emitted body instructions, excluding the fixed
  prologue and epilogue. `machine.leaf` is a separate kernel interval or
  null in a program. Keep the source order fixed and read each interval
  in the [selected file](#inspect-an-object-or-a-program).
  `reservedWords` counts aggregate work slots. It does not
  measure register spills, elapsed cycles, or resident memory.
* `query` returns the selected function, direct dependencies, direct
  callers and transitive callers including the selected function. The
  compiler uses a bounded queue over resolved edges, including cycles.
* `extract` emits the exact UTF-8 declaration, including its attributes and
  closing brace. It excludes external comments, trailing
  whitespace and the file BOM. Redirect stdout as bytes to preserve CRLF.

## Locate a missing return

When a path through a function reaches its closing brace without returning
a required value, `S309` identifies the function in `symbol` and its
half-open UTF-8 byte interval in `span`. Read `expected` for the declared
type. The zero-based `insertAt` points to the closing brace in the physical
input file selected by `fileIndex`. Include the original BOM and line
endings when counting bytes. An `origin` mapping can refer to another file
and uses a separate coordinate system.

Choose a value that satisfies the function's intended behavior, edit the
original bytes, then check the complete set of files again. The compiler
leaves the input unchanged. [Diagnostic tests](../tests/diagnostic_guidance.py)
apply this procedure to mapped sources with multi-byte comments and CRLF.
A `message` explains the error code. The optional `hint` gives context for
the specific use.

## Locate a contract error

Read the half-open UTF-8 byte interval in `span` on the original input.
When you request `--json --fix-suggestions`, check the entries in
`diagnostics`. Use the first failing term and its hint.

* In a result formula use named operations, for example `mod(x0,3)`.
  A shift can produce `S357` there and `S350` in the scalar body.
  Replacing `x << 1` with `x * 2` and `mul(x0,2)` is valid only when
  doubling fits the declared domain. For negative values, a right
  shift can round differently from division.
* For an overflowing literal, `S104` covers the numeric token. Check
  the sign and radix. For `S324`, read `contractFailure.reason` when
  available. A counterexample, an out-of-domain operation and a proof
  budget failure need different repairs.
* For `S330`, check whether the declaration uses `@layout`. A byte
  offset must respect the field alignment and the previous field end.
  The final padded size must fit a signed word. An ordinary value record
  instead uses eight-byte slots.

See [error locations](../tests/contract_error_sites.py) and
[layout diagnostics](../tests/layout_error_context.py).

## Inspect an object or a program

Use `inspect FILE ... [--symbols] [--json] [--target linux-x64|windows-x64]`.
Put `--target` last. The option applies to `inspect`. The `query` and
`extract` commands still take a function selector.

With `main`, inspect the executable for the selected target. The default
is the host. For example, use `inspect examples/affine.gy --json --target
linux-x64` to locate the function in a Linux executable built from the
same file. There are no COFF adapter fields in a program report.

Without `main`, inspect a relocatable object. [The PCM example](../examples/pcm_double.gy)
exports a single kernel. Run these commands from `native` on Linux
or use `.\build\gyeol.exe` with the same arguments on Windows.

~~~sh
cc=./build/gyeol-linux-x64
"$cc" inspect examples/pcm_double.gy --symbols --json
"$cc" inspect examples/pcm_double.gy --symbols --json --target windows-x64
"$cc" object examples/pcm_double.gy -o build/pcm-win64.obj --target windows-x64
"$cc" proof examples/pcm_double.gy -o build/pcm-win64.json --target windows-x64
~~~

The first report describes ELF64 on both hosts. Use the second report
with `pcm-win64.obj`. Match the top-level `format` and `abi` to the
proof. Match the source name to `exports[].symbol` and the external name
to `exports[].linkSymbol`. In the COFF file,
`machine.entryOffset` locates the public entry and `machine.adapterBytes`
gives its length. The [verified interval](memory.md#what-to-inspect)
starts at `machine.leaf.start` and ends just before `machine.leaf.end`.

The released Preview 35 CLI lacks `inspect --target`. On that release,
use `proof --target windows-x64` with the input and output arguments
shown above for COFF offsets.

## Optional project driver

`project.py` uses the Python standard library for file transactions and
test supervision. The native compiler performs all language parsing,
typing, call resolution and machine code generation. The project file
contains explicitly ordered sources, test cases, and optional objective,
constraints and pending work. See [checkout.json](../examples/checkout.json).

~~~sh
python3 -I -B -S project.py check examples/checkout.json --json
python3 -I -B -S project.py verify examples/checkout.json --record
python3 -I -B -S project.py query examples/checkout.json --function '@prices.net'
printf '%s' '{return amount + -discount;}' | python3 -I -B -S project.py replace examples/checkout.json --function '@prices.net' --stdin --dry-run
python3 -I -B -S project.py resume examples/checkout.json
~~~

Use trusted local inputs only. Each test runs in its own temporary working
directory with an empty PATH. The watchdog stops a timed-out process and
caps captured output. This driver provides no operating system sandbox.
Tests compare exact UTF-8 stdout with CRLF normalized to LF, empty stderr
and successful exit. Failure results include the input arguments, a bounded
output sample and the reason. Timing includes harness costs.

A dry run leaves the original source untouched. Replace takes a braced
function body. It preserves the surrounding bytes and checks the signature
and replacement boundaries using the new native index. For a chosen fix,
run `fix PROJECT --dry-run`, read every candidate, then pass `--choose N`
and `--expect REVISION`. An ambiguous spelling is never selected implicitly.
Repeat `--choose N` to fix distinct byte spans of the same file in one
transaction. Choices are interpreted against the original revision.
Overlapping candidates, duplicate choices and edits across files fail
before writing. An empty test suite fails test and verify with noTests.
The comparison reports changed output, exit status or stderr, newly
failing or repaired tests and byte size changes when both builds exist.
The driver builds the baseline and the candidate and runs all declared tests.
A successful test suite is evidence for those inputs only. A project with
no tests cannot authorize a write.

Edits require `--apply`. Use `--expect REVISION` to reject stale requests.
The driver rechecks the entire manifest and source revision immediately
before a one-file atomic replacement. A cooperative lock serializes
participating writers in one directory. Editors ignoring the lock can
still race the final OS rename. There is no multi-file transaction.
Rejected attempts with --apply retain failure evidence. Verification logs
require --record. Source backups and event records remain in the local
`.gyeol-state` directory, separated by manifest name. Backups contain
source text. Keep them private.

`history PROJECT` lists events. `resume PROJECT` compares the current
revision and compiler identity with recorded evidence and distinguishes
interruption before or after installation. It does not re-execute an
interrupted task. `rollback PROJECT --dry-run` checks the preceding
snapshot. `rollback PROJECT --apply` installs it only after a successful
rebuild and tests. A broken original from a spelling fix remains in the
content-addressed backup even when it cannot pass rollback validation.

No incremental compilation or partial test selection is claimed here.
The native graph narrows the source that must be read or edited. The
driver deliberately validates the complete project for each edit.
