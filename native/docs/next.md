# Work after Preview 26

The [BMP program](../examples/bmp.gy) exercises the public byte API and
constant tables. Its [test suite](../tests/binary.py) checks the stored
file independently. Keep this example small enough to audit.

## Preview 27 experiment

Build a small compiler in public Gyeol. Its input needs variables, function
calls and `if`. Lower it to GIR, compile the result and run it. Preserve
the original UTF-8 byte ranges so a failed translation points back to the
source program. Compare results and diagnostics with a reference evaluator.
Include a failing program and check that it creates no executable.

Use the implementation to identify the first real limits. Record maximum
live bytes and call depth, then exercise GIR with more than 32 functions
and recursion. Replace a bound only when the example can explain the
needed resource and the failure mode. Keep malformed inputs bounded.
Return to scalar widths and a C ABI once the consumer needs them.

For equivalent tasks, compare direct Gyeol and the new frontend with the
same model, prompts, acceptance tests and retry limits. Record successes,
failures, corrections and measured input, output and reasoning tokens
separately. Leave unavailable usage fields unknown. Source token counts
alone cannot establish a reduction in reasoning effort.

Keep the [bootstrap checks](selfhost.md#release-transition-policy) and
[proof boundary](memory.md). Extend a contract only when a real program
requires it and a separate verifier can check the resulting bytes.
