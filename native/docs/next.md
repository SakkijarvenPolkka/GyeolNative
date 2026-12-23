# Work after Preview 27

Use the [small compiler](../examples/frontend.gy) and its
[execution tests](../tests/frontend.py) to decide where the next
language or runtime change will help.

1. Measure direct Gyeol and the small frontend on equivalent translation
   tasks. Hold model, prompt, acceptance tests and retry budget constant.
   Record success rates, corrections and the available input, output and
   reasoning token counts. Leave unreported fields unknown.
2. Try real parser workloads with long identifiers, many source lines
   and many small functions. Track live storage and rejected inputs.
   Check whether bounded text, retained frame storage or the shared GIR
   limits actually block the next consumer. Keep diagnostics tied to the
   original byte ranges.
3. Extend scalar widths and borrowing only where a consumer needs them.
   Keep foreign integration in optional test tools. Require independent
   evidence before extending a verified machine range.

Keep [the seed transition](selfhost.md#release-transition-policy)
and [the proof boundary](memory.md) reproducible on both targets.
