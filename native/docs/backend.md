# Checked IR and x86-64 lowering

The source parser and the GIR1 reader produce typed [IR instructions](../src/ir.gy).
Each instruction carries an operation, two operand IDs, an immediate or
binding and an input type. The associated records hold its result value,
half-open source interval, block, uses, lifetime and assigned location.
Wire numbers stay stable. Internal operations represent effects, local
bindings and SIMD values. A comparison produces a boolean in Gyeol and
an integer in GIR1. Conversions retain their source and result types.

[The selector](../src/loop_scalar.gy) accepts the same typed arithmetic
from a streaming expression, a scheduled region, a scalar contract or a
GIR1 block. Blocks with explicit IDs keep their dominance checks.
[The scan](../src/allocator.gy) consumes birth-ordered intervals with
target-specific register masks. Ordinary values may spill. A strict
kernel must find a legal placement or reject the contract. Destructive
two-address instructions and the ABI's live inputs constrain the choice.

[Final-byte decoding](../src/contracts.gy) starts from the bounded symbol.
It checks instruction lengths and branch destinations before any consumer
uses the decoded operands. The arithmetic evaluator and its source formula
are independent of optimized IR. See [the scope of each check](kernel-abi.md).

[Control flow](../src/ir_flow.gy) records structured branches and
natural loops. Each block has an instruction interval, two successors,
enclosing loop and depth. Each scheduled loop has a checked header
and one backedge. The body may contain forward branches, short-circuit
conditions, joins and exits. An inner loop can have its own schedule.
Nesting, unknown effects and unsupported calls keep the containing
region on ordinary checked lowering. Independent expressions there can
still benefit from the shared selector.

[Replay](../src/loop_ir.gy) resolves control targets separately from
value IDs. An inline expansion may contribute several instructions or
simply return one of its operands. A condition consumed by the next
branch can use the comparison flags directly. A boolean observed as a
value is materialized. When the true arm terminates, the normal scalar
path falls through. Terminal code can follow the latch. A `break`
reaches the loop's writeback, a `continue` reaches the latch and a
`return` uses the function's normal cleanup and epilogue. An explicit
`while` update cannot become an implicit increment if a continue can
skip it. Bounds failures keep the original source location.

## Freestanding functions

[The device path](systems.md) consumes the typed instructions before
hosted optimization. [Function lowering](../src/bare.gy) computes the
live ranges of temporaries, keeps call arguments live through nested
calls and assigns stack slots. An incomplete IR is an error in this
path. [The image writer](../src/bare_image.gy) applies the entry ABI
and resolves branches and calls. Target instructions are selected by
the x86-64, [AArch64](../src/aarch64.gy) and [RV64](../src/riscv.gy)
encoders. Board details belong to application code. The remaining
sections describe the hosted compiler.

## Data flow and safety

* [Inlining](../src/inline.gy) accepts a checked scalar return tree of
  at most 25 instructions. The arguments can be expressions. Evaluate
  every one exactly once, including unused arguments, before expanding
  the callee. IR operand IDs bind to saved values. Effects, mutable
  state, calls and unproved divisors exclude a tree. Cycle guards stay
  on the ordinary ABI path. [Regional inlining](../src/inline.gy)
  substitutes scalar arguments by value ID after all pure leaves have
  summaries. This handles forward calls and repeated reads. Each
  rewritten region has fresh use counts and last-use positions before
  hoisting and allocation. If the expansion exceeds 512 instructions,
  discard the complete scratch copy and use normal lowering. Outside a
  schedule, constants and saved arguments can become register operands
  without an additional stack round trip.
* [Constant propagation](../src/ir_fold.gy) covers typed, immutable
  integer values and pure arithmetic. The [division emitter](../src/division.gy)
  computes a reciprocal by long division for a proved nonzero divisor.
  For d positive and not a power of two, choose p so the rounded-up
  reciprocal has excess at most 2^(p-63). With |x| at most 2^63 the
  quotient error is at most 1/d. The signed high product, arithmetic shift
  and correction for a negative dividend implement truncation toward zero.
  Powers of two, both signs of one and INT64_MIN are handled separately.
  Remainder is x minus the truncated quotient times d.
* In a straight-line integer loop, a quotient and remainder can use both
  outputs of one checked signed division. They must read the same pair of
  bindings. Between them only plain word copies that leave both operands
  intact are permitted. The first operator retains its zero check and
  R001 position. An empty loop evaluates neither operator. A divisor of
  −1 yields the wrapped negation and a zero remainder. Branches, calls,
  views, mixed arithmetic and unpaired dynamic divisors retain ordinary
  lowering. See the [two-result execution test](../tests/loop_divmod.py).
* [Text accumulation](../src/accumulator.gy) proves exclusive use of an
  outer string along all observed paths in a for loop. Every use must
  feed an intrinsic concatenation stored into that same slot. A single
  extra observer disables the rewrite. Branches and unrelated scalar work
  can remain. Copy the original immutable prefix only on the first actual
  append. No append means no new text result. A builder can reduce
  allocation volume. Its geometric capacity can also exhaust the arena.
* [Loop selection](../src/loop_ir.gy) works on checked def-use records.
  Scalar loads of invariant bindings, pure arithmetic and verified vector
  loads can move to a guarded preheader. A zero-trip loop leaves every
  original i64 untouched, including the high bits of unpacked vector lanes.
  A selected kernel must preserve non-accumulator inputs. No arbitrary
  assembly, unverified register, memory operand or call enters a leaf.
* [Loop analysis](../src/loop_ir.gy) treats a signed `while` comparison
  against a local or immutable view length as an ordered pair of bounds.
  The terminal counter update can share the `for` latch only if its
  operands prove a unit increment and no earlier write changes either
  bound. The entry and backedge use the same comparison. The counter
  retains its value on a zero trip and its final value on exit.
* The [scalar loop](../src/loop_scalar.gy) keeps byte loads and stores
  in program order. The base is a checked view binding. The index is an
  integer. Both scalar and packed access use the data pointer in the
  [view descriptor](memory.md#byte-views). The IR records the stored
  value as a third operand, including its last use.
  With a nonnegative start and an exclusive limit of `array_len(view)`,
  the original counter needs no per-iteration check for that view.
  Other scalar accesses retain their unsigned comparison. Unknown store
  values still require the 0..255 check. A subsequent load can reuse an
  already checked store to the same view and index bindings. Replay
  forgets the saved definition on any intervening store through another
  view, a scalar binding or assignment, or a control edge. This rule
  applies before scalar and packed code diverge.

## Processing iterations in groups

### Repeated vector appends

A counted range can push invariant i64, bool, f32 or f64 values into distinct
vectors. The [collection checker](../src/collections.gy) records the
resolved owner and operand after type and loan checks. The
[loop planner](../src/loop_ir.gy) requires a straight-line body made
entirely of those pushes. It evaluates the range bounds once, compares
them as signed values and uses the unsigned distance to the upper bound.

When every vector has spare capacity, the smallest remaining capacity
bounds a run of REP STOSD for f32 and REP STOSQ for the other types.
If any vector is full, one iteration runs
the original pushes in source order with their original locations.
Growth, allocation failures and capacity checks therefore stay at the
same iteration. Repeated destinations, varying operands, aggregate
elements and other effects use the ordinary path. The
[execution test](../tests/vector_fill.py) covers cleared and borrowed
vectors, different starting capacities, exact f64 bits and edits to
the pushed value.

### Byte lanes

The [byte planner](../src/loop_bytes.gy) consumes the scalar schedule
after call expansion. It tracks each definition, last use, exact byte
range and active lanes. A signed mask ID stands for a predicate or its
complement. A comparison can narrow a value on the selected arm only.
For example, `256 - x` fits in a byte when `x` is a byte and the same
definition is at least 128. A new load through a similar address cannot
inherit that fact. Conditional writes preserve the other bytes. Compatible
short-circuit edges can share a mask only when all extra reads are guarded.

* A packed group requires unit stride. Loads can use a fixed displacement
  from the induction variable. The start must cover the most negative
  displacement, and the upper end leaves the largest positive displacement
  for the scalar tail. A bound check used as a condition may disappear only
  when the prefix implies it. An unproved view length or a scalar comparison
  parameter outside 0..255 transfers control to the original checked loop.
* Stores require every access at the original index. A loop that writes
  through one of several bindings can use the packed path only if each
  descriptor points at its own inline storage. Such roots are identical
  or disjoint. A slice on this path selects scalar execution even if
  the actual ranges happen to be disjoint. This preserves the effect of
  an earlier write on a later read through an overlapping view.
* `min` and `max` evaluate their operands once in source order. The IR
  records a signed i64 selection. A scalar compare and conditional move
  handle the full domain. Exact bytes use unsigned byte extrema, or
  signed words in an already widened group. A difference of two bytes
  lies in [-255,255]. Signed word min/max preserves this bound through
  nested selections. For an additive fold, packing the positive and
  negative magnitudes separately lets PSADBW sum both halves exactly.
  Subtraction restores the signed sum before combining it with the i64
  accumulator. Unproven operands stay on the checked scalar path.
* The [SSE2 emitter](../src/loop_vector.gy) works on 16 byte lanes or
  eight widened lanes. Unsigned saturating subtraction followed by a
  zero test implements an ordered comparison. Intermediate low bits are
  sufficient only if the operations that observe them are safe. Shifts
  that could expose a discarded bit prevent packing.
* A store or recurrence cannot be rolled back. If one precedes a potential
  early exit, keep the scalar schedule. Otherwise PMOVMSKB can detect a
  group containing an exit before committing the group. The induction
  register still points at its first element. Merge only complete groups
  and re-enter the scheduled scalar body there. This preserves the first
  matching branch and any return expression, write or trap it performs.
  No completed group means the entire original i64 accumulator survives,
  even for AND with its narrower packed identity.
* Additive folds share one accumulator per binding. PSADBW forms two sums
  of unsigned bytes. PADDQ and PSUBQ combine signed contributions without
  narrowing the seed. A private sum or difference of exact byte inputs
  can contribute two terms even if the intermediate exceeds 255. Bitwise
  folds require a single update and no other observer.
* Placement tries fewer resident broadcasts when the six volatile XMM
  registers are full. If no legal placement fits, the checked scalar
  schedule still runs. Ordinary scheduling and packing do not extend
  [contract verification](kernel-abi.md) to general loops.

## Register allocation

[Allocation](../src/allocator.gy) ranks loop-carried locals by use and
preserves suitable existing homes. Cold homes yield to late hot locals.
Intermediate values use a linear scan with a bounded spill area.
[Scalar emission](../src/loop_scalar.gy) encodes selected register pairs
and immediate widths directly. [Vector lowering](../src/loop_vector.gy)
gives distinct live-through bindings distinct volatile XMM registers
in first-use order. Overlapping vector intervals beyond six registers
keep the ordinary path. SIMD wrappers and argument conversion still
cost time when a call cannot stay inside a scheduled loop.

[Strict scalar placement](../src/kernel_alloc.gy) compares legal schedules
with two tie orders. An inexpensive lower bound can skip an alternative
when no copies are needed. The cost includes any transfer to the return
register. A fitting schedule within the declared byte and instruction
limits keeps its original encoding. If a limit would be exceeded and at
least two copies remain, a pure i64 leaf can try the opposite traversal
and recompute one twice-used sum, difference or bitwise operation on
inputs. Each trial recomputes last uses. It must reduce the
total instruction count, including the repeated operation, without raising
peak register demand for that placement.

When both orders run out of registers, the allocator can recompute
pure subexpressions at later uses. It can also use all nine volatile
System V integer registers and retain words in XMM3 through XMM7 using
MOVQ. Four of these XMM registers can retain values simultaneously,
leaving one for swaps. The Windows adapter preserves XMM6 and XMM7.
The register leaf has no stack spills. If placement still fails,
S325 reports `requiredAtSite` for the failing operation in that schedule.
The search gives no global minimum.
The [placement tests](../tests/scalar_placement.py) check signed results
on the host and byte and instruction limits on both hosted targets.
Instructions are decoded only after the selected schedule is emitted.

The [GIR allocator](../src/gir_alloc.gy) retries without invariant
motion if moving definitions caused spills.
It restores the original intervals before retrying and reports the
selected schedule's counters.

### Binary32 and binary64 loops on x86-64

The [loop reader](../src/loop_ir.gy) follows scalar operations across
eligible counted loops and loop predicates. Repeated `f32` and `f64` bindings can
stay in XMM2–XMM5. XMM0 and XMM1 handle reloads and instructions that
overwrite one of their operands. A slot shared with a non-floating type keeps
a word-sized home. Live values across an eligible call have stack space.
The emitter saves and restores the pinned registers at the call and
commits modified bindings when the loop exits.

For an `i64`, `f32` or `f64` vector loop the [interval pass](../src/loop_affine.gy)
recognizes an invariant offset plus a unit or scaled counter. It collects
coefficients modulo 2^64 by immutable binding. Equal runtime values do
not merge two inputs. A dynamic stride needs a live preheader value.
For unit stride, a missing bias can be reconstructed from a literal and
unchanged input homes. Shared or unproven counter arithmetic stays on
the checked path. Only private, total address operations can be skipped.
The interval check runs after the zero-trip test. An unsigned end check and a wrap check cover
unit strides. For another stride the pass computes the first index
with ordinary wrapping arithmetic and checks the signed span and both
endpoints. A failed guard enters the original checked loop before any
iteration executes. This retains source locations and trap order.
As an x86-64 cost heuristic, a nonzero stride revisiting at most two
offsets within a 4 KiB page selects the checked loop for scalar XMM
reads above 32 iterations. Counting reads keeps short walks eligible
even when the first and last words are far apart. Integer reads keep
the checked path above a span of 64 pages at one offset. Repeated reads
of a single word still qualify for the cursor path. This choice cannot
prove safety. Every cursor still needs both range and overflow checks.

For nested counted loops, the [column pass](../src/loop_columns.gy)
can group eight independent outputs of a strided sum of products.
The checked graph must start each private accumulator at positive zero,
visit the inner range from zero, and finish with one adjacent store.
The inner count, row terms and stride must be invariant. These checks
follow local copies back to the latest definition preceding each read.
An outer binding, a constant or an already supported row expression must
explain each term. Reusing a local's storage later does not change the
old definition. Extra effects, projections or escaping values keep the
ordinary schedule.

A full strip requires eight remaining outputs, a positive inner count
and a stride of at least eight words. The preheader checks both input
ranges, the output interval, multiplication overflow and owner payload
identity. Only direct owning vectors qualify. The output allocation
must be distinct from both input allocations. No store or counter
advance precedes the last guard. Any tail or rejected prefix runs the
original loop from the first unprocessed output.

Four SSE2 pairs accumulate independent binary64 results. Each output
keeps its multiplication operands, rounding steps and addition order.
There is no horizontal reduction. Integer lanes use low-word IMUL and
ADD, saving and restoring borrowed homes around the entire prefix.
The original inner schedule also remains available in the scalar tail.
The [column tests](../tests/vec_column_loops.py) compare both targets
and exercise the generated program on the host. The independent
[matrix](../tests/columns_matrix.py) and [reduction](../tests/columns_reduction.py)
tests also check copied dimensions, padding and sequential aliasing.
[Affine differential tests](../tests/affine_differential.py) compare
output and the first failing subscript against a source interpreter.
The [invariant audit](../tests/invariant_differential.py) checks both
machine images on Linux with GNU objdump. Its Windows image hash binds
the [native replay](../tests/invariant_runtime.py) to the same inputs.

The column pass requires eight-byte elements. The interval pass also
accepts binary32 vectors and scales offsets and strides by four bytes.
Fixed binary32 arrays keep the checked four-byte path. Record fields
still occupy word-sized slots.

The [bit comparison](../tests/matrix_bits.py) examines six products and
both target formats. It checks the two original inner loops and requires
an additional eight-column prefix only in the i-j-k order. It compares
every output word under four compiler profiles. Run it from the native
directory with GNU objdump and a path to the P43 compiler. Optionally
supply the two-loop matrix compiler for a direct code comparison.

~~~sh
python3 -I -B -S tests/matrix_bits.py "$p43" --previous "$previous"
~~~

A pointwise unit-stride expression ending in a single vector store
can use four binary32 lanes or two binary64 lanes. Every memory
access must have the same width. A store feeding a later load within
the group prevents grouping. For singles, forward distances of 4, 8
and 12 bytes all require the scalar loop. Equal addresses are safe
because all reads of a group precede its store. Groups execute in
order. The checked loop handles the remaining elements. Reductions
always keep scalar order, including for contiguous inputs.

An eligible loop can keep up to three distinct contiguous addresses in
RCX, RDX and R11. A dynamic stride reserves R11, leaving two addresses.
A read or write can share a unit-stride address only with the same outer
vector binding, element type and proven invariant offset. Each access
still reads or writes memory in source order. Neither an intervening store
nor an overlapping window licenses reuse of an earlier element value.
The grouping checks still compare runtime addresses. An index with
an additive zero or a multiplicative one needs no extra address
arithmetic when the operation is private to that address.

A counted loop can evaluate a stable scalar expression once after
the nonempty-range guard. For runtime floating-point inputs the body
must be unconditional and free of calls. The compiler checks for writes
and rebinding across the entire loop, including the induction variable.
Each operand must be a literal, an unchanged outer binding or a result
already computed before the loop body. Eligible operations include
conversion to either floating-point width, construction from raw bits,
negation, addition, subtraction and multiplication. For example, in
`y[i] = x[i] * to_f32((a + b) * 3);` the conversion can move with the
integer expression. The multiplication by the loaded element stays in
the loop. Each floating-point operation retains its original rounding
and operand order. Floating-point division, square root, truncation,
memory reads and potentially failing integer division stay in place.

A single contiguous store can fill several elements from an immutable
scalar in a dedicated register. The allocator can retire a private
intermediate after its only use in the preheader. A value used in
the body remains live across all iterations, including the checked
tail. The grouped loop broadcasts a live result at the store width.
Narrowing into an XMM home clears the upper bits first.
When the input shares that home, a scratch register preserves the input
until conversion. The [vector tests](../tests/f32_stores.py) compare
checked and scheduled execution, including overlap and failing offsets.

For `x = x * gain + bias;`, preserve multiplication followed by addition
and the operand order of both. Rounding still occurs twice. Constant
operands may reside next to the instructions. The verifier for
[`@machine_contract`](kernel-abi.md) covers its own leaf range. Ordinary
loops rely on the implementation and independent numerical checks.

The [hosted binary32 tests](../tests/f32_scalar.py) compare exact
rational results at every exponent and the [mixed loop checks](../tests/f32_loops.py)
exercise spills, conversions and ordinary calls. MOVSS addresses a
four-byte payload in a fixed f32 array or vector. The high 32 bits of
a returned scalar word are zero, including after a narrowing conversion.
CVTSI2SS rounds an integer directly. CVTSD2SS narrows an f64, including
an already rounded decimal literal. CVTSS2SD widens an f32. SQRTSS,
MULSS, ADDSS, SUBSS and DIVSS each operate at binary32 precision under
the hosted default floating-point environment. No fused or reassociated
operation is selected. The standalone binary64 expression fast path
remains specific to binary64 trees. Mixed trees retain ordinary checked
lowering outside the loop scheduler.

When a checked expression ends in `trunc_i64`, the compiler can convert
its last floating-point value directly from XMM0. The result crosses
the integer boundary once. Conversion still truncates toward zero,
clamps values outside the signed 64-bit range and maps NaN to zero.
Nested integer operations and expressions with unverified call effects
stay on their usual paths. The [conversion checks](../tests/f64_scalar_codegen.py)
include both signed limits, subnormal inputs, infinities and NaNs.

To verify placement, locate the loop in `inspect FILE --symbols --json`
and disassemble the matching executable through the branch back to its
header. A scheduled loop or zero reported spills can still include
register transfers. [The code audit](../tests/fp_loop_audit.py) compares
the same loops in PE and ELF. [The liveness test](../tests/fp_call_liveness.py)
forces register pressure and crosses real foreign call boundaries.

## Inspection and bounds

Use `inspect FILE --symbols` or `query FILE --function NAME`. The
`machine` object reports extension words. `validationPeak` is the
pre-optimization requirement and `argumentStaging` records the peak
argument staging included in that requirement. Subtract the peak from
`frameLimit` to get `remainingBeforeOptimization`. For hosted programs,
`frameLimit` denotes the encodable displacement bound in words. It does
not promise a successful allocation of that size. S410 indicates that
a requested frame exceeds the representable span.
`finalReserved` and its compatibility name `reservedWords` report the
final reservation. These counts exclude the fixed native stack frame.

Read `machine.ir` for scheduling decisions. Counts are per function.
Instructions and blocks describe the checked representation. scheduledLoops
counts emitted schedules. unscheduledLoops counts analyzed loops left
outside that path. spillSlots sums the per-loop high-water marks of
temporary spill words. It excludes ordinary frame homes and fixed ABI
saves. inlinedCalls counts scalar expansions and resident kernel sites.
constantDivisions counts direct reciprocal or special-case substitutions
on instrumented paths. These are static counts, never dynamic event rates.
Flags are a bit mask.

| Bit value | Meaning |
|---|---|
| 1 | A per-function IR limit stopped analysis |
| 2 | A loop uses the proved text builder |
| 4 | A loop has resident vector values, a packed byte prefix or an independent f64 pair prefix |
| 8 | Invariant arithmetic was hoisted |

The ordinary function workspace has 4,095 usable instruction IDs and 511 block
IDs. A schedule has at most 512 body nodes. 8,191 rows are shared by
loop schedules, including headers. The site table has 8,192 slots and
16 probes. An unresolved collision cannot select another site's plan.
On overflow, omit the affected optimization. A failed speculative
expansion that exceeds the code budget is rebuilt from the checked path.

These scratch dimensions describe optional optimizations for ordinary
`.gy` functions. The [GIR1 reader](target-v1.md) extends its tables by
index. Each table has a disjoint address range. It materializes a page
on first write and returns zero on an untouched read. The host releases
extension pages between independent inputs. Spill placement reuses the
lowest available slot via a minimum heap. The checked frame includes
spill words and space for outgoing arguments.

## Reproduce

Run from native after bootstrapping. Use python on Windows.

~~~sh
python3 -I -B -S tests/ir.py
python3 -I -B -S tests/loops.py
python3 -I -B -S bench/backend.py --repeat 21
~~~

Pass --stable with a local f420e85 compiler path to include the old
implementation. Compiler variants are built offline in private temporary
directories by changing individual policy functions. Compare noLoop with
noLoopDiv to isolate the divisor substitution. Compare new with the named
single-pass controls elsewhere. Process time includes program startup.
Compilation and measured computation are separate. A timed executable runs
one silent warmup, then one measured invocation. Each round shuffles all
variants with a fixed seed. Every observed output is checked. Recompiling
an ordinary executable must reproduce its bytes. The JSON records raw
clocks, paths through the IR, generated body or loop bytes, quartiles and
the compiler hashes. The cases do not establish a general performance ratio.
