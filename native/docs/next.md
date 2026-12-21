# Easy Assembly roadmap

Preview 18 targets expression-based in-place kernels for x86-64 SSE2.
The [current experiments](preview18.md) cover RGBA8 and signed PCM16.
See the [interface](kernel-abi.md) and [raw Windows results](windows-kernels18.json).
The [Preview 17 record](preview17.md) describes the preceding object format
and hand-authored baseline.

## Gates for the current profile

1. Emit the same code with and without a passing arithmetic annotation.
   Unknown operations, inputs outside the proof profile and missed
   contracts must stop the export before a file is written.
2. Confirm all channel and sample positions, guard pages and invalid
   lengths with separate native consumers. Keep the 589 original edits
   and 396 additional mutations. Every numerical counterexample must
   reproduce on the actual exported code.
3. Check the final instruction stream, including loop bodies, with the
   lowering trace hidden. Separately confirm the bytes still represent
   the intended instruction sequence. Reject surprises in either pass.
4. Keep a manual comparison and a second workload. Reject a proposed
   optimization if it needs function-name or workload-specific matching.
5. Measure the same ISA against a C++ reference. The proposed median time
   ratio of 1.15 is a review threshold for the measured workload.
   Report timing and arithmetic separately. Claims about AI authoring
   efficiency still need independent experiments.

## Remaining work

Run the Linux x86-64 executable and the link harness on a native Linux host.
The current Windows record covers cross-linking only for that target.
Before adding a runtime gain or more buffers, define parameter ranges,
aliasing rules and a sound plan for larger input domains. A 16-bit sample
and an unrestricted 16-bit gain already have 2^32 combinations.
Decide separately on Win64 COFF, AVX2 and additional targets.
Keep the ordinary application and GIR paths stable. The [earlier token
experiment](decision.md) remains historical.
