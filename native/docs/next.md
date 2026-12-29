# Compiler milestones

The [packet pipeline](changes.md) combines layout checks, distinct
integer types, borrowed ranges and endian reads. Keep checking payload
preservation, malformed counts and edits across inputs.
Caching and worker count remain independent
options. Keep checking both against uncached, serial builds on both
hosts. Preserve the small image layout and the verifier's trust boundary.

1. Measure how much work is still repeated after declaration edits and
   compact frame layout changes. Reuse more only when the dependency
   graph can prove that the result and diagnostic positions survive.
2. Separate worker setup, emission, cache publication and output sync
   costs on small and large workloads. Include changing process limits,
   cache hits with a different job count and interrupted writes.
3. Compare [flat x64 images](systems.md) on additional CPU models and
   real devices. Check register preservation, overlap, zero trips and
   return values independently before drawing performance conclusions.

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
