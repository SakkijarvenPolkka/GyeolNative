# Work after Preview 44.1

1. Check [matrix loop eligibility](backend.md#binary32-and-binary64-loops-on-x86-64)
   under independent bindings, equivalent index expressions and submatrix
   offsets. Compare arithmetic order and error sites as well as throughput.
   Add a width only after its tail and overlap rules have an independent test.
2. Separate call overhead from arithmetic in small record functions
   ([#25](https://github.com/SakkijarvenPolkka/GyeolNative/issues/25))
   and measure frame use ([#28](https://github.com/SakkijarvenPolkka/GyeolNative/issues/28)).
   Preserve cross-host ABI, unwind and recursion behavior.
3. Exercise [distinct integers](distinct.md) with runtime data. A checked
   narrowing interface needs a specified failure mode. Track nominal
   record layouts ([#31](https://github.com/SakkijarvenPolkka/GyeolNative/issues/31))
   separately from the binary32 vector layout.
4. Keep independent arithmetic and resource evidence for every verified
   scope. Exercise unsupported cases explicitly. Look for shared CLI and
   diagnostic code that both compiler bootstrap routes can compile.

## Continuing checks

The [packet pipeline](changes.md#preview-42--read-and-update-a-binary-packet) combines layout checks, distinct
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
