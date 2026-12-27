# Compiler milestones

[Preview 38](changes.md) covers full builds of large programs. Check the
published compiler and the small seed against the same input. Preserve
small outputs byte for byte and keep linked sizes separate from file
sizes and peak memory.

For Preview 39, verify dependency tracking and cache recovery against
fresh builds before enabling parallel compilation. A missing or corrupt entry must fall back
to a full build. Reuse of proof results requires identical machine code,
contracts and verifier version. Only then compare parallel builds across
worker counts and completion orders. Check Windows against the same
criteria. Each step needs independent execution evidence.

## Other work to revisit

1. Check the [layout declarations](memory.md#raw-access) against a
   consumer that passes several related buffers across a native call.
   Document who owns each allocation, what may alias and how long each
   view remains valid. Keep packed records and new calling conventions
   out of the public ABI until a cross-compiler test establishes them.
2. Measure costs outside the [verified leaf](kernel-abi.md) separately
   from its instruction counts. Repeat the [adapter experiment](../bench/coff_adapter_cost.md)
   with the same caller and several code alignments before considering
   a different save set. Require independent unwind and preservation tests
   for any change.
3. Check whether the cost of short [floating-point loops](../bench/f64_loops.md)
   follows instruction placement on more than one x64 CPU. Keep the
   arithmetic order and compare the same inputs across varied callers.
   Measure the pressure cases with spill traffic separately.
4. Repeat [the paired trial](https://github.com/SakkijarvenPolkka/GyeolNative/blob/v0.2.0-preview.31-dev/native/docs/changes.md#model-trial)
   on unseen tasks. Hold the model, acceptance tests and retry budget fixed.
   Record success, repairs, and only the token counts the service reports.

Keep [rebuilding both hosts](selfhost.md) from the published seed and
checking [direct executable dependencies](../tests/runtime_deps.py).
