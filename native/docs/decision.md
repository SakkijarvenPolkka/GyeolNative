# Scope and stopping rules for Preview 16

This historical decision records the token pilot. The [current direction](next.md) centers on low-level contracts and compiler independence.

The engineering budget is bounded to this one verification cycle on the
existing Windows and Linux x86-64 hosts, with no paid API jobs, no package
downloads and no new authoring runs after the six pilot submissions. A later
benchmark needs a separate explicit budget. Limit the first proposed
follow-up to three new tasks, three arms (Gyeol, Go and Python), one
independent session per task and arm, 16,384 API input plus output tokens
per session, at most one repair and 15 minutes per session. That would be
147,456 tokens over nine sessions. These are proposed caps, not approval
to spend. Count every failed attempt, including overshoot, in the ledger.

Freeze feature expansion at the end of the current release cycle.
Prioritize checked compiler state, live text and value preservation,
record collections, proven leaf constraints and measured improvements
on changed source shapes. Keep the old paths available as test controls.
No raw temporary-release API, unchecked memory access, unrestricted
assembly, general C ABI, alternate CPU target or replacement VCS is
required in this cycle. Use bounded internal representations where the
existing checker can validate them. A global compiler rewrite is deferred.

A faster process cannot compensate for a wrong result. A passing workload
does not establish general replacement of another language. Keep the
project positioned as an experimental standalone native compiler and
editing tool. On any differential mismatch, block the candidate and
retain the failing input. For speed comparisons collect matched shuffled
runs and compare quartiles separately for build, wall time and computation.
Retain the evidence when the result is inconclusive.

Before expanding beyond this scope, require matched blind trials on
new tasks under the same tool and model policy. See [pilot](agent-pilot.md).
A language that fails a task cannot win by spending fewer tokens on it.
If every arm passes, compare total provider tokens for the complete
task set as the sole primary cost metric. Report task-level results,
retries, wall time, regressions, runtime and peak memory separately.
If Gyeol does not improve that primary metric, freeze general-language
expansion and evaluate the editor workflow on an existing language.
If only kernels show a repeatable benefit, evaluate a narrow compute
interface separately. Missing usage data leave the decision open.
Three paired tasks can reject a hypothesis for this pilot. A claim
of general superiority requires independent replication on more tasks.
