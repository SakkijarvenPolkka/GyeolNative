# No More Hardcoding (NMH)

## Reproduce vector regressions

Build the candidate using the previous release. From `native/`, run

~~~sh
python3 -I -B -S tests/nmh_f32_access.py --require-reuse
python3 -I -B -S tests/nmh_f32_invariants.py
python3 -I -B -S tests/nmh_f32_mutations.py
~~~

Both observation tests accept `--compiler PATH`. The first compares
a repeated read with a local binding, checks shifted read/write windows
and observes stores between reads. The second covers signs, literal
and argument conversions, raw words, single-store fills and equivalent
indices. It also checks varying inputs, trapping division, narrowing
from a vector and non-unit strides. A fourth distinct address and a
loop with visible intermediate effects are explicit scalar controls.
The [backend notes](backend.md#binary32-and-binary64-loops-on-x86-64)
describe the range guards and register constraints.

An exit status of 1 can indicate a missing optimization even when every
output is correct. Inspect the missing plans and the semantic results
separately. Verify both a packed store on a reachable bulk loop and a
checked scalar tail. A scheduler count alone cannot establish either.
With GNU objdump on PATH, the second test follows reachable instruction
edges. Otherwise it examines signed backward branches inside the
reported executable body and reports that objdump was unavailable.
Neither diagnostic counts how many times the fast path ran.

The mutation test rebuilds in private temporary copies. It first disables
read address sharing, then independently lifts a changing counter.
It requires the first change to lose packed coverage with correct values,
and the second to produce a wrong result. Each copy is restored, rebuilt
and compared byte for byte before the corresponding test runs again.
These checks detect specific errors. They do not certify a program's
intent or establish generality for untested inputs.

## Review new fixture matches and fixed input rules

Use this gate on a pull request in a Git checkout with complete history.
The machine-readable report lists source changes that need an explanation.
Run the existing semantic, optimization and differential tests independently.
A clean comparison and a written explanation each leave the correctness
decision to a reviewer.

## Reproduce the comparison

Run from the repository root with Git and the project's Python interpreter.
Replace the example refs with the **target tip** and **actual PR tip**. For CI,
use the event's base and head SHAs and ensure the checkout contains both
histories. Use the head commit directly even when CI also creates a test merge.

```sh
python -I -B -S native/tests/generalization_review.py --self-test
python -I -B -S native/tests/generalization_review.py --base origin/native-next --head HEAD
```

Run the second command as a separate required step. Keep its JSON and propagate
its exit status even when saving the report. Do not run this step inside the
offline distribution suite. Source archives lack the Git objects needed for
the comparison. Self-tests exercise the same CLI in a disposable repository
without compiling the test inputs.

The report identifies the target, the unique merge base, the head and the
added or modified product files. It reads **committed blobs** at the merge base
and head. Commit your code and review records locally before checking. A
documentation-only change can have an empty `changedProductFiles` list.
Missing history, multiple merge bases, a head with no new commits, and invalid
records stop the comparison.

| Exit | Meaning |
| --- | --- |
| 0 | Every warning has a recorded reason, or there were no findings. |
| 1 | One or more groups need a reason. |
| 2 | Check the inputs, Git history or review records. |

## Respond to a warning

Inspect each reported statement, its containing function, the named fixture
and any fallback. Remove unintended specialization. For a justified bound,
document the independent requirement, its limits, what happens outside the
bound and how to reproduce relevant tests. A person must check that rationale
against **every** site in the group. An unexplained change should stay blocked.

Use the exact file named in the report's `records` field,
`.github/generalization-reviews/<merge-base-sha>.json`. Its content is a JSON
list. Each object has exactly three string fields.

| Field | Value |
| --- | --- |
| `path` | Copy the repository-relative path from the warning. |
| `id` | Copy the group's entire SHA-256 identifier. |
| `reason` | Write a concrete explanation for the listed sites. |

Group identifiers bind the merge base, path, the candidate file's complete
Git blob ID (`sourceBlob`), the rule and the reported sites, including line
numbers, normalized statements and fixture witnesses. Editing the body under
an unchanged condition invalidates prior reasons for that file. One reason
covers a single file and rule. The gate rejects stale entries for the current
merge base, wildcards, duplicate groups, repeated JSON object keys and empty
or placeholder explanations. As a basic
text check it requires at least 16 letters and six distinct case-folded
letters. This cannot judge the substance or authenticate the author.
Documented warnings stay in the output. Keep older review files in history.

## Scope and limits

* The product is native `.gy` and `.gya` code, including the standalone
  checkers and host sources. Examples, documentation, tests and benchmarks
  do not count as product code. The gate compares normalized Gyeol statements
  and assembly lines. Assembly `text`, `bytes` and `>` payloads count as single
  data literals. Embedded numbers in escaped help text are ignored. A complete
  identifier shared with a fixture remains reviewable.
* The fixture index covers tracked Python, Gyeol, GIR, C/C++, assembly, JSON
  and text inputs under `native/tests/` and `native/bench/` at **both**
  revisions. Removing a fixture from the PR leaves the base witness available.
  One location per matching value is enough to find the fixture.
* `fixture-literal` finds values new to product code that also appear in
  fixtures, including decimal, hexadecimal and binary integer magnitudes,
  decimal real values, and quoted identifier or path tokens of six or more
  characters. Generic zero and one are too common to flag alone. A named
  seed or direct nonzero size comparison or assignment can also flag an
  existing value, including a one-row workload. Parentheses around direct
  operands preserve this check. A function call can change the operand.
* `fixed-input-or-profile` looks for numbered input or slot names, fixed
  indices, arity limits, direct assignments to fixed slots or profiles,
  named profile predicates and related constants.
  These findings do not depend on a matching fixture.
* This is lexical triage. Shared constants such as element widths can produce
  legitimate matches. Computed values, aliases, encoded data, obfuscated names,
  generated workloads and behavior that depends on surrounding code can escape
  detection. Review the actual patch and run the behavioral tests as well.
