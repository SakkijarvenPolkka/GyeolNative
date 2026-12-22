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
enclosing loop and depth. A loop that is scheduled must have a checked
header, a straight-line body, a latch with a backedge to that header,
and an exit. Byte-view operations can participate in such a schedule.
Unknown effects, unsupported calls and early exits prevent whole-body
scheduling. A scheduled bounds check keeps the original trap site.
An unsupported expression can still have safe optimizations in its
subexpressions. The remaining control flow uses the same selector as instructions arrive.
This is a bounded regional representation. It makes no whole-program
SSA, alias analysis or optimal register allocation claim.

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
  Remainder is x minus the truncated quotient times d. Dynamic and zero
  divisors retain ordinary checked division, including R001.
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
  integer and the payload starts after the private length word. The IR
  records the stored value as a third operand, including its last use.
  With a nonnegative start and an exclusive limit of `array_len(view)`,
  the original counter needs no per-iteration check for that view.
  Other scalar accesses retain their unsigned comparison. Unknown store
  values still require the 0..255 check. A subsequent load can reuse an
  already checked store to the same view and index bindings. Replay
  forgets the saved definition on any intervening store through another
  view or a new scalar binding or assignment. This rule applies before
  the scalar and packed code paths diverge.
* [Parallel iterations](../src/loop_bytes.gy) use that same schedule,
  after pure call expansion and scalar placement. A candidate must use
  the unit-step counter as every byte index, and each observable store
  or reduction input must fit in one unsigned byte. The compiler follows
  local definitions and their last uses. Intermediate lane arithmetic
  preserves low bits. A right shift can expose discarded bits, so its
  source must retain the needed bits and its effective count is at most
  eight. A carried scalar has exactly one read and one update with no
  other observer. Lanes execute the memory operations in source order.
  Whole views in the current ABI are identical or disjoint. A partial
  view would require a new overlap proof before this rule could apply.
* The guarded prefix compares a dynamic start with zero and each unproved
  bound with its view length. Failure enters the scalar loop at the
  original index. The prefix consumes complete 16-byte or 8-word groups
  using unaligned accesses of 16 or 8 bytes. For addition and subtraction
  PSADBW against zero produces two partial sums. PADDQ combines them
  without a narrow accumulator. Bitwise folds use AND, OR or XOR. Each
  fold merges with its original i64 seed once. The same scalar loop
  finishes any remainder. Register pressure can move constant broadcasts
  into the body or leave the whole loop scalar. No temporary stack area
  or ISA extension above SSE2 is required for the prefix.
* [Allocation](../src/allocator.gy) ranks loop-carried locals by use and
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
register. Instructions are decoded only after the selected schedule is
emitted. The [GIR allocator](../src/gir_alloc.gy) retries without invariant
motion if moving definitions caused spills or exhausted the spill area.
It restores the original intervals before retrying and reports the
selected schedule's counters.

## Inspection and bounds

Use `inspect FILE --symbols` or `query FILE --function NAME`. The
`machine` object reports extension words. `validationPeak` is the
pre-optimization requirement and `argumentStaging` records the peak
argument staging included in that requirement. Subtract the peak from
`frameLimit` to get `remainingBeforeOptimization`. A value of zero
means another word may cause S410 even after successful inlining.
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
| 4 | A loop has resident vector values or a packed byte prefix |
| 8 | Invariant arithmetic was hoisted |

The ordinary function workspace has 4,095 usable instruction IDs and 511 block
IDs. A schedule has at most 512 body nodes. 8,191 rows are shared by
loop schedules, including headers. The site table has 8,192 slots and
16 probes. An unresolved collision cannot select another site's plan.
On overflow, omit the affected optimization. A failed speculative
expansion that exceeds the code budget is rebuilt from the checked path.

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
