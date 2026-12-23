# Work after Preview 28

Use the [brightness program](../examples/brightness.txt) and the
[public translator](../examples/frontend.gy) as reproducible starting points.

1. Compare direct Gyeol and translated programs on the same tasks with
   the same checked functions, input domains, model, retry budget and
   acceptance tests. Report successful programs, corrections and available
   input, output and reasoning counts separately. Leave unavailable fields
   unknown. Source token counts alone cannot establish reasoning savings.
2. Measure live storage and compile time for programs with many borrowed
   owners, long identifiers, mixed control flow and calls. Track the
   first rejected input and its cause. Test ordinary Gyeol and generated
   GIR separately before changing their remaining representation limits.
3. Extend the contract profiles only when a real consumer requires it.
   For each new operation, state the domain and proof boundary, then
   require independently decoded bytes, failing mutants and original spans.

Keep the [bootstrap paths](selfhost.md#release-transition-policy) and the
[memory model](memory.md) reproducible on both targets.
