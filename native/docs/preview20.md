# Preview 20 · Shared x86-64 backend

The syntax and public contract fields stay stable. [A single module](../examples/byte_pipeline.gy) can run as an application and publish a verified ELF symbol. A [GIR1 caller](target-v1.md) can use that symbol too.

## What changed

* The two input formats produce [typed instructions, values](../src/ir.gy) and [blocks](../src/ir_flow.gy). Constant evaluation and integer division share [one set of rules](../src/ir_fold.gy). An ordinary expression can be emitted as it arrives. A region that needs a schedule retains its typed records. The separate expansion pass and its file `ir_expand.gy` are gone.
* [One interval scan](../src/allocator.gy) handles scheduled application values, GIR1 blocks and strict expressions. An ordinary interval can spill. A [strict placement](../src/kernel_alloc.gy) respects fixed input registers and destructive operands and rejects excess pressure. A kernel still needs its lane schedule. An explicit assembly operand already names its register.
* [Instruction selection](../src/loop_scalar.gy) and [encoding](../src/x64.gy) are shared. The platform inputs lost 1,193 pre-encoded operations. The native host and GIR programs use the same PE and ELF layout routines. A freestanding relocatable object still requires its own section and symbol writer.
* The [independent decoder](../src/contracts.gy) builds one instruction table from the final symbol. Branch targets must land on decoded boundaries. Leaf, buffer and scalar policies read those records. The [arithmetic evaluator](../src/spec_decode.gy) checks its supported operations against reference formulas without trusting the scheduler or the emitter trace. An unsupported strict contract fails before publication.

Input parsers, ABI adapters and container formats have different responsibilities. The application runtime still uses platform templates. GIR1 retains block dominance, edge arguments and checked region handles. The host assembler reads a private source format. The decoder covers the allowed instruction subset and control shapes, with no claim of arbitrary x86 program verification.

## Change in implementation size

Counts cover the compiler's `.gy` files including `platform/abi.gy`. The baseline is [6caff88](https://github.com/SakkijarvenPolkka/GyeolNative/tree/6caff888c88aebaa6f5805a8ee2b291407c5a7ea/native). Intermediate rows are development measurements. A scalar selector counts an independent choice of instructions for ordinary expressions, scheduled loops or GIR1. A scan counts a separate lifetime traversal for placement.

| Stage | Lines | Change from 19 | Scalar selectors | Allocation scans | Byte parsers |
|---|---:|---:|---:|---:|---:|
| Preview 19 | 16,372 | 0 | 3 | 3 | 3 |
| Shared decoder | 16,249 | −123 | 3 | 3 | 1 |
| Wide frames and direct encoding | 16,467 | +95 | 3 | 3 | 1 |
| Shared selector | 16,294 | −78 | 1 | 3 | 1 |
| Shared application and GIR scan | 16,181 | −191 | 1 | 2 | 1 |
| Strict intervals | 16,148 | −224 | 1 | 1 | 1 |
| Preview 20 | 15,756 | −616 | 1 | 1 | 1 |

Git counts 4,299 deleted and 3,683 added lines in that source set. The manifest has 64 units, down from 65. The larger total including bootstrap and platform files is a separate measure. Documentation, examples and tests stay outside both counts.

~~~sh
git diff --numstat 6caff88 HEAD -- 'native/src/*.gy' native/platform/abi.gy
git diff --shortstat 6caff88 HEAD -- native/src native/platform native/host native/bootstrap native/win64 native/linux64
~~~

## Capacity and observable behavior

The old eight-argument and 32-local ceilings on ordinary functions are gone. Extra bindings, staged call arguments and aggregates grow into the same 4,480-word extension from opposite ends. An overlap is `S410`. Main, register kernels and external signatures retain their ABI rules. The source, body, code and token budgets in the [catalog](language.json) still apply.

* [Scale](../tests/scale.py) uses 129 simultaneous locals as 129 arguments, checks the 100th argument's type error, nested calls, aliasing, recursive frame separation and both orders of filling the shared frame to its last word.
* [Arithmetic](../tests/ir.py) compares updates across register, stack and extended homes with signed wraparound and observable calls. [Target checks](../tests/targets.py) evaluate 10,000 expressions against independently computed answers. The calculator's four image hashes changed when two unnecessary save/restore sequences were removed. The other 36 target hashes stayed fixed.
* [Mutation tests](../tests/spec_mutations.py) distinguish wrong results from equivalent rewrites. [Scalar tests](../tests/scalar_contract.py) deliberately corrupt selection and encoding. Preserve the reference and its limits when repairing a failed body.
* [Rebuild instructions](selfhost.md) include the bridge from Preview 19 and the normal three-generation test. A clean source bootstrap and the test harness still use Python.

## Timing

[The SSE2 harness](../bench/rgba.cpp) compares one 4K frame per call. After warming up, nine blocks contain 16 paired observations each. Every consecutive pair of observations uses both execution orders. [The report](../tests/link_kernels.py) takes the geometric mean of each order's median time ratio within a block, then reports the median and inclusive quartiles over all nine blocks. The 1.15 goal is met when the upper quartile is at most 1.15, exceeded when the lower quartile is above 1.15 and inconclusive otherwise. All measurements remain in the report. Timing does not establish correctness.

See [the release evidence](https://github.com/SakkijarvenPolkka/GyeolNative/releases/download/v0.2.0-preview.20-dev/verification.json) for host-specific timings, mutation classifications, generation hashes and skipped checks.
