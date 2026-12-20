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
  null. Use the same source order and an ordinary host build to read these
  file offsets. `reservedWords` counts aggregate work slots. It does not
  measure register spills, elapsed cycles, or resident memory.
* `query` returns the selected function, direct dependencies, direct
  callers and transitive callers including the selected function. The
  compiler uses a bounded queue over resolved edges, including cycles.
* `extract` emits the exact UTF-8 declaration, including its attributes and
  any terminating semicolon. It excludes external comments, trailing
  whitespace and the file BOM. Redirect stdout as bytes to preserve CRLF.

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
printf '%s' '= amount + -discount;' | python3 -I -B -S project.py replace examples/checkout.json --function '@prices.net' --stdin --dry-run
python3 -I -B -S project.py resume examples/checkout.json
~~~

Use trusted local inputs only. Each test runs in its own temporary working
directory with an empty PATH. The watchdog stops a timed-out process and
caps captured output. This driver provides no operating system sandbox.
Tests compare exact UTF-8 stdout with CRLF normalized to LF, empty stderr
and successful exit. Failure results include the input arguments, a bounded
output sample and the reason. Timing includes harness costs.

A dry run leaves the original source untouched. Replace takes only a block
or an equation. It preserves the surrounding bytes and checks the signature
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
