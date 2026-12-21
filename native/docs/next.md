# Easy Assembly roadmap

Preview 17 brings the freestanding object, in-place memory profile and
strict whole-function checks into one development milestone. Read the
[decision and evidence](preview17.md) and [memory contract](kernel-abi.md).
Keep ordinary application behavior and deterministic builds covered.

## Gates

1. Compare every tested output against an independent reference. A mismatch,
   out-of-range access or undetected machine contract violation blocks release.
2. Require final-byte checks for calls, stack use, vector path loss and
   invalid control flow. A rejected artifact must leave no new output.
3. Compare with an inline C++ intrinsic implementation for the same ISA and
   record raw timings. A median time ratio of 1.15 is provisional. Neither
   winning the benchmark nor AVX2 is required to ship the first kernel.
4. Review progress at proposed 32,768-token intervals within each phase when
   measured usage is available. No expenditure or authoring advantage follows
   from that planning threshold.
5. Validate transfer on a second independent kernel before generalizing.
   If both workloads need special-case matching, pause feature work and
   revisit the optimizer.

## Deferred decisions

Preview 18 should test a second workload such as 16-bit PCM, common
subexpression elimination and lifetime-aware register assignment.
Preview 19 may revisit multiple buffers, more general loop contracts
and AVX2. Preview 20 is on hold. Preserve the earlier application and
GIR paths without expanding general syntax. Keep repairing existing
defects. A seed-free bootstrap and further architectures have lower
priority. AI authoring benefits remain untested.

[Preview 16 decision](decision.md) records the earlier token-efficiency
experiment. It is not the acceptance test for the new profile.
