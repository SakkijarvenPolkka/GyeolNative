# Priorities after preview 15

Correctness takes priority over source cost, then machine speed. A smaller
program is useful only if checking, building and running agree on the
same interfaces, evaluation order and failure behavior.

1. Keep the compiler defect replay and the 8/9-stream experiment as
   gates. Compare intrinsic optimizations with constructors and visible
   overrides. Continue recovery only where the remaining input is usable.
2. Add checked, explicitly owned dynamic storage. Start with local i64
   vectors and integer-key maps. Specify length, growth, limits, collision
   handling and lifetime. Reject escaping aliases until transfer rules
   are tested. Define f64 conversion and comparison behavior separately.
3. Add a stable machine-readable interface for resuming large projects.
   Track source and compiler identity, typed signatures and dependency
   changes. Validate incremental results against full clean builds before
   permitting affected-only checks to authorize edits.
4. Extend streams and structured file errors. Design a capability boundary
   before adding subprocesses or network clients. Current tests have
   output limits and timeouts. They do not provide OS isolation.
5. Keep package creation offline. Improve reproducible dependency formats,
   expand the checked machine contract and move platform encoders into
   Gyeol in independently verified steps. Defer a full Git replacement.
6. Compare independent model attempts on matched tasks. Freeze the model,
   budget and tool policy and withhold the test oracles during authoring.
   Include first compile and final success, retries, all reported tokens,
   elapsed time, regressions, process and computation time and peak RSS.
   Record missing measurements explicitly. A fixed-source replay cannot
   measure model productivity.

## Limits of this checkpoint

* Host and target support is x86-64 on Windows and Linux. ARM64, GPU,
  unrestricted assembly and general foreign calls are outside this version.
* Struct fields are scalar values. Result has one fixed success and
  error payload. Collections are fixed i64 arrays. There is no general
  floating-point type, network stack, OS sandbox or tracing GC.
* The query interface provides a checked symbol graph and source spans.
  Source edits operate on one file with full-project validation. Test
  coverage and behavior on unseen inputs remain unknown.
* The native compiler core can be regenerated from its Gyeol units.
  The platform prefixes and the initial assembler still require the
  bootstrap sources. Preserve the source archive and output hashes.
