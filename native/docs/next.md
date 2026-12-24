# Work after Preview 29

Use [the six pairs](../bench/frontends.py) as reproducible examples and
keep separate held-out tasks for a model comparison.

1. Give each language the same behavior requirements, acceptance tests,
   contract domains and retry budget. Match the model and reasoning
   settings. Randomize order and keep the reference implementations out
   of the prompts. Record failures, corrections and the available input,
   output and reasoning counts per attempt. Leave missing counts unknown.
   Report [finished source size](changes.md#what-the-token-counts-measure)
   separately.
2. Compare the first errors and required workarounds. Use the original
   input positions to distinguish syntax, verifier and execution failures.
   Keep an incorrect formula, an incorrect implementation and an excessive
   domain as separate controls.
3. Change a language or backend rule only when a consumer demonstrates
   the need. Extend a contract profile together with independent decoding,
   counterexamples and byte-level tests on both targets.

Keep [the bootstrap paths](selfhost.md#release-transition-policy) and
[the proof boundary](kernel-abi.md) reproducible.
